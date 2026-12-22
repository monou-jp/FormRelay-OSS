"""セキュリティまわりの回帰テスト"""
import json
import unittest
from unittest.mock import patch

from bottle import Bottle
from webtest import TestApp

import config
from app.models.base import db
from app.models.schema import ALL_MODELS, User, FormConfig, Submission, LoginThrottle
from app.routes.admin import setup_admin_routes
from app.routes.api import setup_api_routes
from app.utils import auth
from app.utils.auth import (hash_password, check_password, needs_rehash,
                            generate_session_token, verify_session_token, csrf_token_for)
from app.utils.email import build_message
from app.utils.notify import render_subject, render_body
from app.utils.security import (host_matches, validate_origin, safe_redirect_url,
                                get_client_ip, safe_filename)


class _Cfg(object):
    def __init__(self, allowed_domains='', success_url='', name='Test',
                 subject_template='', body_template=''):
        self.allowed_domains = allowed_domains
        self.success_url = success_url
        self.name = name
        self.subject_template = subject_template
        self.body_template = body_template


class TestPasswordHashing(unittest.TestCase):
    def test_pbkdf2_roundtrip(self):
        h = hash_password('correct horse')
        self.assertTrue(h.startswith('pbkdf2_sha256$'))
        self.assertTrue(check_password('correct horse', h))
        self.assertFalse(check_password('wrong', h))
        self.assertNotEqual(h, hash_password('correct horse'))  # ソルト付き

    def test_legacy_sha256_still_works_and_needs_rehash(self):
        import hashlib
        legacy = hashlib.sha256(b'oldpass').hexdigest()
        self.assertTrue(check_password('oldpass', legacy))
        self.assertTrue(needs_rehash(legacy))
        self.assertFalse(needs_rehash(hash_password('x')))


class TestSessionToken(unittest.TestCase):
    def test_token_invalid_after_password_change(self):
        old_hash = hash_password('a-password')
        token = generate_session_token(1, old_hash)
        payload = verify_session_token(token)
        self.assertEqual(payload['uid'], 1)
        self.assertEqual(payload['pv'], auth.password_fingerprint(old_hash))
        self.assertNotEqual(payload['pv'], auth.password_fingerprint(hash_password('new-password')))

    def test_tampered_token(self):
        self.assertIsNone(verify_session_token('garbage.token.value'))


class TestOriginAndRedirect(unittest.TestCase):
    def test_host_matches(self):
        self.assertTrue(host_matches('example.com', 'example.com'))
        self.assertTrue(host_matches('example.com', 'https://example.com'))
        self.assertTrue(host_matches('www.example.com', '*.example.com'))
        self.assertFalse(host_matches('evil-example.com', '*.example.com'))
        self.assertFalse(host_matches('example.com.evil.net', 'example.com'))

    def test_validate_origin_uses_host(self):
        self.assertTrue(validate_origin('https://example.com', 'example.com'))
        self.assertFalse(validate_origin('https://evil.net', 'example.com'))
        self.assertTrue(validate_origin(None, 'example.com', referer='https://example.com/contact'))
        self.assertTrue(validate_origin('https://anything.net', '*'))

    def test_open_redirect_blocked(self):
        cfg = _Cfg(allowed_domains='example.com')
        self.assertIsNone(safe_redirect_url('https://evil.net/phish', cfg))
        self.assertIsNone(safe_redirect_url('//evil.net/', cfg))
        self.assertIsNone(safe_redirect_url('javascript:alert(1)', cfg))
        self.assertEqual(safe_redirect_url('https://example.com/thanks', cfg), 'https://example.com/thanks')
        self.assertEqual(safe_redirect_url('/thanks', cfg, origin='https://example.com'),
                         'https://example.com/thanks')

    def test_forwarded_for_ignored_by_default(self):
        class Req(object):
            remote_addr = '10.0.0.1'
            environ = {'HTTP_X_FORWARDED_FOR': '1.2.3.4', 'REMOTE_ADDR': '10.0.0.1'}

            def get_header(self, name, default=None):
                return {'X-Forwarded-For': '1.2.3.4'}.get(name, default)
        with patch.object(config, 'TRUST_PROXY_HEADERS', False):
            self.assertEqual(get_client_ip(Req()), '10.0.0.1')

    def test_forwarded_for_uses_rightmost_trusted_hop(self):
        """クライアントが X-Forwarded-For の先頭を偽装しても、プロキシが付けた値を使う"""
        class Req(object):
            environ = {'HTTP_X_FORWARDED_FOR': '6.6.6.6, 203.0.113.9', 'REMOTE_ADDR': '127.0.0.1'}
        with patch.object(config, 'TRUST_PROXY_HEADERS', True), patch.object(config, 'PROXY_COUNT', 1):
            self.assertEqual(get_client_ip(Req()), '203.0.113.9')
        with patch.object(config, 'TRUST_PROXY_HEADERS', True), patch.object(config, 'PROXY_COUNT', 2):
            self.assertEqual(get_client_ip(Req()), '6.6.6.6')

    def test_safe_filename(self):
        name = safe_filename('../../etc/passwd')
        self.assertNotIn('/', name)
        self.assertNotIn('..', name)


class TestMailSafety(unittest.TestCase):
    def test_subject_header_injection(self):
        cfg = _Cfg(subject_template='Inquiry from {name}')
        subject = render_subject(cfg, {'name': 'Bob\r\nBcc: victim@example.com'})
        self.assertNotIn('\n', subject)
        self.assertNotIn('\r', subject)

    def test_template_attribute_access_blocked(self):
        cfg = _Cfg(subject_template='{name.__class__}')
        subject = render_subject(cfg, {'name': 'x'})
        self.assertNotIn('class', subject)

    def test_form_name_field_does_not_crash(self):
        cfg = _Cfg(subject_template='{form_name}: {name}')
        self.assertIn('Test', render_subject(cfg, {'form_name': 'spoof', 'name': 'a'}))

    def test_body_escapes_html(self):
        body = render_body(_Cfg(), {'message': '<script>alert(1)</script>'})
        self.assertNotIn('<script>', body)
        self.assertIn('&lt;script&gt;', body)

    def test_japanese_subject_is_encoded(self):
        msg = build_message('to@example.com', 'お問い合わせ', '<p>本文</p>')
        raw = msg.as_string()
        self.assertNotIn('unknown-8bit', raw)
        self.assertIn('Date:', raw)
        self.assertIn('Message-ID:', raw)


class _DBCase(unittest.TestCase):
    def setUp(self):
        db.init(':memory:')
        db.connect(reuse_if_open=True)
        db.create_tables(ALL_MODELS)

    def tearDown(self):
        db.close()


class TestAdminSecurity(_DBCase):
    def setUp(self):
        super(TestAdminSecurity, self).setUp()
        self.admin = User.create(username='admin', password=hash_password('password123'),
                                 role='admin', is_active=True)
        app = Bottle()
        setup_admin_routes(app)
        self.app = TestApp(app)
        self.token = generate_session_token(self.admin.id, self.admin.password)
        self.app.set_cookie(config.SESSION_NAME, self.token)

    def test_post_without_csrf_is_rejected(self):
        res = self.app.post('/forms/save', params={'form_id': 'x', 'name': 'x',
                                                   'notify_email': 'a@example.com'}, expect_errors=True)
        self.assertEqual(res.status_int, 403)

    def test_stored_xss_is_escaped(self):
        form = FormConfig.create(form_id='f', name='F', notify_email='a@example.com')
        sub = Submission.create(form=form, data=json.dumps({'name': '<script>alert(1)</script>'}),
                                ip_address='1.1.1.1', user_agent='ua')
        res = self.app.get('/submissions/%d' % sub.id)
        body = res.body.decode('utf-8')
        self.assertNotIn('<script>alert(1)</script>', body)
        self.assertIn('&lt;script&gt;', body)

    def test_security_headers(self):
        res = self.app.get('/')
        self.assertEqual(res.headers.get('X-Frame-Options'), 'DENY')

    def test_login_lockout(self):
        anon = TestApp(self.app.app)
        for _ in range(config.LOGIN_MAX_ATTEMPTS):
            anon.post('/login', params={'username': 'admin', 'password': 'nope'})
        res = anon.post('/login', params={'username': 'admin', 'password': 'password123'})
        self.assertEqual(res.status_int, 200)  # 正しいパスワードでもロック中は入れない
        self.assertEqual(LoginThrottle.select().count(), 1)

    def test_must_change_password_redirect(self):
        self.admin.must_change_password = True
        self.admin.save()
        res = self.app.get('/')
        self.assertEqual(res.status_int, 302)
        self.assertIn('/change_password', res.headers['Location'])


class TestApiSecurity(_DBCase):
    def setUp(self):
        super(TestApiSecurity, self).setUp()
        self.cfg = FormConfig.create(form_id='t', name='T', notify_email='a@example.com',
                                     allowed_domains='example.com', is_active=True)
        app = Bottle()
        setup_api_routes(app)
        self.app = TestApp(app)

    @patch('app.routes.api.send_email', return_value=(True, None))
    def test_disallowed_origin(self, _mail):
        res = self.app.post('/api/form', params={'form_id': 't', 'name': 'a'},
                            headers={'Origin': 'https://evil.net'}, expect_errors=True)
        self.assertEqual(res.status_int, 403)

    @patch('app.routes.api.send_email', return_value=(True, None))
    def test_next_to_foreign_host_ignored(self, _mail):
        res = self.app.post('/api/form', params={'form_id': 't', 'name': 'a',
                                                 '_next': 'https://evil.net/'},
                            headers={'Origin': 'https://example.com', 'Accept': 'text/html'})
        self.assertNotIn('evil.net', res.headers.get('Location', ''))

    @patch('app.routes.api.send_email', return_value=(True, None))
    def test_json_body_and_multi_values(self, _mail):
        res = self.app.post('/api/form', params=[('form_id', 't'), ('topics[]', 'A'), ('topics[]', 'B')],
                            headers={'Origin': 'https://example.com', 'Accept': 'application/json'})
        self.assertEqual(res.json['status'], 'success')
        data = json.loads(Submission.select().order_by(Submission.id.desc()).get().data)
        self.assertEqual(data['topics'], 'A, B')

        res = self.app.post_json('/api/form', {'form_id': 't', 'name': 'json'},
                                 headers={'Origin': 'https://example.com'})
        self.assertEqual(res.json['status'], 'success')

    def test_cors_not_on_admin_paths(self):
        res = self.app.options('/api/form', headers={'Origin': 'https://example.com'})
        self.assertEqual(res.headers.get('Access-Control-Allow-Origin'), 'https://example.com')


if __name__ == '__main__':
    unittest.main()
