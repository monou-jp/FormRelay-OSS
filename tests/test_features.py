"""v0.6 で追加した機能のテスト: 自動返信・CSV出力・権限変更・ログアウト・データ削除・設定"""
import csv
import datetime
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from bottle import Bottle
from webtest import TestApp

import config
from app.maintenance import purge_submissions
from app.models.base import db
from app.models.schema import ALL_MODELS, User, FormConfig, Submission, StatusHistory, RateLimit
from app.routes.admin import setup_admin_routes, _page_window, _csv_safe
from app.routes.api import setup_api_routes
from app.utils.auth import hash_password, generate_session_token, csrf_token_for
from app.utils.notify import render_autoreply

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _DbTestCase(unittest.TestCase):
    def setUp(self):
        db.init(':memory:')
        db.connect(reuse_if_open=True)
        db.create_tables(ALL_MODELS)
        RateLimit.delete().execute()

    def tearDown(self):
        db.close()


class TestAutoReply(_DbTestCase):
    def setUp(self):
        super().setUp()
        self.cfg = FormConfig.create(
            form_id='contact', name='Contact', notify_email='owner@example.com', allowed_domains='*',
            autoreply_enabled=True, autoreply_email_field='email',
            autoreply_subject='Thanks {name} ({form_name})',
            autoreply_body='Hello {name}\n\n{all_fields}\nID: {submission_id}')
        app = Bottle()
        app.catchall = False
        setup_api_routes(app)
        self.app = TestApp(app)

    @patch('app.routes.api.send_email', return_value=(True, None))
    def test_autoreply_sent_to_submitter(self, mock_send):
        self.app.post('/api/form', {'form_id': 'contact', 'name': 'Taro', 'email': 'taro@example.com',
                                    'message': 'hi'}, headers={'Accept': 'application/json'})
        self.assertEqual(mock_send.call_count, 2)
        reply = mock_send.call_args_list[1][1]  # Python 3.7 では .kwargs が使えない
        self.assertEqual(reply['to_list'], ['taro@example.com'])
        self.assertEqual(reply['subject'], 'Thanks Taro (Contact)')
        self.assertFalse(reply['is_html'])
        self.assertIn('message: hi', reply['body'])
        self.assertIn('ID: 1', reply['body'])

    @patch('app.routes.api.send_email', return_value=(True, None))
    def test_autoreply_skipped_for_invalid_address(self, mock_send):
        # カンマで複数宛先を指定するような値は拒否される
        self.app.post('/api/form', {'form_id': 'contact', 'name': 'x',
                                    'email': 'a@example.com, victim@example.com'},
                      headers={'Accept': 'application/json'})
        self.assertEqual(mock_send.call_count, 1)  # 通知メールだけ

    @patch('app.routes.api.send_email', return_value=(True, None))
    def test_autoreply_not_sent_for_spam(self, mock_send):
        self.app.post('/api/form', {'form_id': 'contact', 'email': 'a@example.com', '_honeypot': 'bot'},
                      headers={'Accept': 'application/json'})
        mock_send.assert_not_called()

    def test_subject_has_no_newlines(self):
        subject, body = render_autoreply(self.cfg, {'name': 'A\r\nBcc: x@example.com', 'email': 'a@example.com'})
        self.assertNotIn('\n', subject)
        self.assertNotIn('\r', subject)

    def test_broken_template_falls_back(self):
        self.cfg.autoreply_body = 'Hello {name.__class__}'
        subject, body = render_autoreply(self.cfg, {'name': 'A'})
        self.assertIn('name: A', body)


class TestBrowserResultPages(_DbTestCase):
    """リダイレクト先が無いときのブラウザ向け完了・エラーページ"""
    HTML = {'Accept': 'text/html,application/xhtml+xml,*/*;q=0.8'}

    def setUp(self):
        super().setUp()
        FormConfig.create(form_id='plain', name='Plain', notify_email='a@example.com',
                          enable_email_notification=False,
                          validation_rules=json.dumps({'required': ['name']}))
        app = Bottle()
        app.catchall = False
        setup_api_routes(app)
        self.app = TestApp(app)

    def test_success_page_for_browser(self):
        res = self.app.post('/api/form', {'form_id': 'plain', 'name': 'A'},
                            headers=dict(self.HTML, Referer='https://site.example/contact'))
        self.assertEqual(res.status_int, 200)
        self.assertIn('text/html', res.headers['Content-Type'])
        self.assertIn('Thank you', res.text)
        self.assertIn('https://site.example/contact', res.text)

    def test_error_page_for_browser(self):
        res = self.app.post('/api/form', {'form_id': 'plain'}, headers=self.HTML, expect_errors=True)
        self.assertEqual(res.status_int, 400)
        self.assertIn('text/html', res.headers['Content-Type'])
        self.assertIn('is required', res.text)

    def test_unknown_form_page_for_browser(self):
        res = self.app.post('/api/form', {'form_id': 'nope'}, headers=self.HTML, expect_errors=True)
        self.assertEqual(res.status_int, 404)
        self.assertIn('text/html', res.headers['Content-Type'])

    def test_javascript_referer_not_linked(self):
        res = self.app.post('/api/form', {'form_id': 'plain', 'name': 'A'},
                            headers=dict(self.HTML, Referer='javascript:alert(1)'))
        self.assertNotIn('javascript:', res.text)

    def test_json_for_api_clients(self):
        res = self.app.post('/api/form', {'form_id': 'plain', 'name': 'A'},
                            headers={'Accept': 'application/json'})
        self.assertEqual(res.json['status'], 'success')


class TestAdminFeatures(_DbTestCase):
    def setUp(self):
        super().setUp()
        self.admin = User.create(username='boss', password=hash_password('Sup3rSecret!'), role='admin')
        self.other = User.create(username='staff', password=hash_password('Sup3rSecret!'), role='user')
        self.form = FormConfig.create(form_id='f1', name='Form 1', notify_email='a@example.com')
        app = Bottle()
        setup_admin_routes(app)
        self.app = TestApp(app)
        self.token = generate_session_token(self.admin.id)
        self.csrf = csrf_token_for(self.token)
        self.app.set_cookie(config.SESSION_NAME, self.token)

    def test_csv_export(self):
        Submission.create(form=self.form, data=json.dumps({'name': '山田', 'note': '=HYPERLINK("x")'},
                                                          ensure_ascii=False), ip_address='1.1.1.1', user_agent='')
        Submission.create(form=self.form, data=json.dumps({'name': 'spam'}), ip_address='2.2.2.2',
                          user_agent='', status='spam')
        res = self.app.get('/submissions/export.csv')
        self.assertIn('text/csv', res.headers['Content-Type'])
        text = res.body.decode('utf-8-sig')
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(rows[0][:6], ['id', 'created_at', 'form_id', 'form_name', 'status', 'ip_address'])
        self.assertEqual(len(rows), 2)  # 既定ではスパムを除く
        self.assertIn('山田', rows[1])
        self.assertIn('\'=HYPERLINK("x")', rows[1])

        res = self.app.get('/submissions/export.csv?status=spam')
        self.assertEqual(len(list(csv.reader(io.StringIO(res.body.decode('utf-8-sig'))))), 2)

    def test_csv_requires_login(self):
        app = TestApp(self.app.app)
        res = app.get('/submissions/export.csv')
        self.assertEqual(res.status_int, 302)

    def test_csv_safe(self):
        self.assertEqual(_csv_safe('=1+1'), "'=1+1")
        self.assertEqual(_csv_safe('@SUM(A1)'), "'@SUM(A1)")
        self.assertEqual(_csv_safe('hello'), 'hello')
        self.assertEqual(_csv_safe(None), '')

    def test_change_role(self):
        res = self.app.post('/users/%d/role' % self.other.id, {'role': 'admin', 'csrf_token': self.csrf})
        self.assertEqual(res.status_int, 302)
        self.assertEqual(User.get_by_id(self.other.id).role, 'admin')

    def test_cannot_change_own_role(self):
        self.app.post('/users/%d/role' % self.admin.id, {'role': 'user', 'csrf_token': self.csrf})
        self.assertEqual(User.get_by_id(self.admin.id).role, 'admin')

    def test_change_role_requires_csrf(self):
        res = self.app.post('/users/%d/role' % self.other.id, {'role': 'admin'}, expect_errors=True)
        self.assertEqual(res.status_int, 403)
        self.assertEqual(User.get_by_id(self.other.id).role, 'user')

    def test_logout_requires_post_with_csrf(self):
        res = self.app.get('/logout')
        self.assertNotIn(config.SESSION_NAME + '=;', res.headers.get('Set-Cookie', ''))
        res = self.app.post('/logout', {}, expect_errors=True)
        self.assertEqual(res.status_int, 403)
        res = self.app.post('/logout', {'csrf_token': self.csrf})
        self.assertEqual(res.status_int, 302)
        self.assertIn('/login', res.headers['Location'])

    def test_save_form_with_autoreply(self):
        res = self.app.post('/forms/save', {
            'csrf_token': self.csrf, 'form_id': 'f2', 'name': 'Form 2', 'notify_email': 'a@example.com',
            'allowed_domains': '*', 'subject_template': 'S', 'enable_email_notification': 'on',
            'is_active': 'on', 'autoreply_enabled': 'on', 'autoreply_email_field': 'mail',
            'autoreply_subject': 'Thanks', 'autoreply_body': 'Body {all_fields}'})
        self.assertEqual(res.status_int, 302)
        cfg = FormConfig.get(FormConfig.form_id == 'f2')
        self.assertTrue(cfg.autoreply_enabled)
        self.assertEqual(cfg.autoreply_email_field, 'mail')

    def test_autoreply_body_required(self):
        res = self.app.post('/forms/save', {
            'csrf_token': self.csrf, 'form_id': 'f3', 'name': 'Form 3', 'notify_email': 'a@example.com',
            'enable_email_notification': 'on', 'autoreply_enabled': 'on', 'autoreply_body': '  '})
        self.assertEqual(res.status_int, 200)
        self.assertIn('自動返信の本文を入力してください', res.text)

    def test_page_window(self):
        self.assertEqual(_page_window(1, 3), [1, 2, 3])
        self.assertEqual(_page_window(10, 50), [1, None, 7, 8, 9, 10, 11, 12, 13, None, 50])


class TestPurge(_DbTestCase):
    def setUp(self):
        super().setUp()
        form = FormConfig.create(form_id='f', name='F', notify_email='a@example.com')
        old = datetime.datetime.now() - datetime.timedelta(days=400)
        self.keep = Submission.create(form=form, data='{}', ip_address='', user_agent='')
        self.deleted = Submission.create(form=form, data='{}', ip_address='', user_agent='', is_deleted=True)
        self.spam = Submission.create(form=form, data='{}', ip_address='', user_agent='', status='spam')
        self.old = Submission.create(form=form, data='{}', ip_address='', user_agent='', created_at=old)
        StatusHistory.create(submission=self.deleted, old_status='new', new_status='new')

    def test_nothing_without_conditions(self):
        self.assertEqual(purge_submissions(), 0)
        self.assertEqual(Submission.select().count(), 4)

    def test_dry_run(self):
        self.assertEqual(purge_submissions(deleted=True, dry_run=True), 1)
        self.assertEqual(Submission.select().count(), 4)

    def test_purge_conditions(self):
        self.assertEqual(purge_submissions(deleted=True, spam=True, older_than_days=365), 3)
        self.assertEqual([s.id for s in Submission.select()], [self.keep.id])
        self.assertEqual(StatusHistory.select().count(), 0)


class TestConfigPaths(unittest.TestCase):
    def _run(self, env):
        code = 'import config; print(config.DATABASE_PATH); print(config.LOG_FILE)'
        full_env = dict(os.environ, **env)
        out = subprocess.run([sys.executable, '-c', code], cwd=ROOT, env=full_env,
                             capture_output=True, text=True, check=True).stdout.split('\n')
        return out[0], out[1]

    def test_data_dir_moves_db_and_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path, log_file = self._run({'FORMRELAY_DATA_DIR': tmp})
            self.assertEqual(db_path, os.path.join(tmp, 'formrelay.db'))
            self.assertEqual(log_file, os.path.join(tmp, 'app.log'))

    def test_explicit_database_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, 'x.db')
            db_path, _ = self._run({'FORMRELAY_DATA_DIR': tmp, 'FORMRELAY_DATABASE_PATH': target})
            self.assertEqual(db_path, target)


class TestHealthz(unittest.TestCase):
    def test_healthz(self):
        import main
        res = TestApp(main.app).get('/healthz')
        self.assertEqual(res.json, {'status': 'ok'})


if __name__ == '__main__':
    unittest.main()
