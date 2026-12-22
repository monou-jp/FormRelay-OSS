"""管理画面（v0.7 の UI 刷新）のテスト"""
import json
import re
import unittest

from bottle import Bottle
from webtest import TestApp

import config
from app.models.base import db
from app.models.schema import ALL_MODELS, User, FormConfig, Submission, Attachment, StatusHistory
from app.routes.admin import setup_admin_routes
from app.routes.admin_base import summarize, FLASH_COOKIE
from app.utils.auth import hash_password, generate_session_token, csrf_token_for


class _AdminCase(unittest.TestCase):
    role = 'admin'

    def setUp(self):
        db.init(':memory:')
        db.connect(reuse_if_open=True)
        db.create_tables(ALL_MODELS)
        self.user = User.create(username='taro', password=hash_password('Sup3rSecret!'), role=self.role)
        self.form = FormConfig.create(form_id='contact', name='お問い合わせ', notify_email='a@example.com')
        app = Bottle()
        setup_admin_routes(app)
        self.app = TestApp(app)
        self.token = generate_session_token(self.user.id)
        self.csrf = csrf_token_for(self.token)
        self.app.set_cookie(config.SESSION_NAME, self.token)

    def tearDown(self):
        db.close()

    def make_sub(self, **kw):
        data = kw.pop('data', {'name': '山田', 'email': 'y@example.com', 'message': 'こんにちは'})
        return Submission.create(form=self.form, data=json.dumps(data, ensure_ascii=False),
                                 ip_address='1.1.1.1', user_agent='ua', **kw)

    def post(self, url, **params):
        params['csrf_token'] = self.csrf
        return self.app.post(url, params, expect_errors=True)


class TestFlashAndHeaders(_AdminCase):
    def test_flash_is_cookie_not_query(self):
        sub = self.make_sub()
        res = self.post('/submissions/%d/status' % sub.id, status='completed')
        self.assertEqual(res.status_int, 302)
        self.assertNotIn('success=', res.headers['Location'])
        self.assertIn(FLASH_COOKIE, res.headers.get('Set-Cookie', ''))
        page = res.follow()
        self.assertIn('保存しました', page.text)
        # 2回目は出ない
        self.assertNotIn('保存しました', self.app.get('/submissions/%d' % sub.id).text)

    def test_query_string_message_is_not_rendered(self):
        res = self.app.get('/?success=<b>fake</b>&error=fake-error')
        self.assertNotIn('fake-error', res.text)

    def test_csp_header(self):
        res = self.app.get('/')
        csp = res.headers.get('Content-Security-Policy', '')
        self.assertIn("default-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)

    def test_no_inline_scripts_or_styles(self):
        """CSP で inline を禁止しているので、テンプレートに inline の script / style を書かない"""
        sub = self.make_sub()
        for path in ('/', '/submissions', '/submissions/%d' % sub.id, '/forms', '/forms/new',
                     '/forms/%d/edit' % self.form.id, '/users', '/change_password'):
            # <pre> の中はサンプルコード（文字列）なので除く
            html = re.sub(r'<pre.*?</pre>', '', self.app.get(path).text, flags=re.S)
            self.assertNotIn('<script>', html, path)
            self.assertNotIn('<style', html, path)
            self.assertNotIn(' style="', html, path)
            self.assertNotIn('onclick=', html, path)


class TestListAndTrash(_AdminCase):
    def test_tabs_and_counts(self):
        self.make_sub(status='new')
        self.make_sub(status='completed')
        self.make_sub(status='spam')
        self.make_sub(is_deleted=True)
        html = self.app.get('/submissions').text
        self.assertIn('未対応 <span class="num">1</span>', html.replace('\n', '').replace('  ', ''))
        trash = self.app.get('/submissions?status=trash')
        self.assertIn('完全に削除', trash.text)

    def test_delete_and_restore(self):
        sub = self.make_sub()
        self.post('/submissions/%d/delete' % sub.id)
        self.assertTrue(Submission.get_by_id(sub.id).is_deleted)
        self.post('/submissions/%d/restore' % sub.id)
        self.assertFalse(Submission.get_by_id(sub.id).is_deleted)

    def test_bulk_restore_and_purge(self):
        a = self.make_sub(is_deleted=True)
        b = self.make_sub(is_deleted=True)
        live = self.make_sub()
        self.post('/submissions/bulk-update', action='restore', submission_ids=str(a.id))
        self.assertFalse(Submission.get_by_id(a.id).is_deleted)
        # ゴミ箱にないものは完全削除されない
        self.app.post('/submissions/bulk-update', [('csrf_token', self.csrf), ('action', 'purge'),
                                                   ('submission_ids', str(b.id)), ('submission_ids', str(live.id))])
        self.assertIsNone(Submission.get_or_none(Submission.id == b.id))
        self.assertIsNotNone(Submission.get_or_none(Submission.id == live.id))

    def test_return_to_stays_on_site(self):
        sub = self.make_sub()
        res = self.post('/submissions/bulk-update', action='status:completed', submission_ids=str(sub.id),
                        return_to='//evil.example/x')
        self.assertNotIn('evil.example', res.headers['Location'])
        res = self.post('/submissions/bulk-update', action='status:new', submission_ids=str(sub.id),
                        return_to='/submissions?status=completed')
        self.assertTrue(res.headers['Location'].endswith('/submissions?status=completed'))

    def test_detail_navigation_and_reply(self):
        a = self.make_sub()
        b = self.make_sub()
        html = self.app.get('/submissions/%d' % a.id).text
        self.assertIn('/submissions/%d' % b.id, html)
        self.assertIn('mailto:y@example.com', html)

    def test_attachment_count_in_list(self):
        sub = self.make_sub()
        Attachment.create(submission=sub, filename='x.pdf', original_name='x.pdf', mime_type='application/pdf', size=1)
        self.assertIn('paperclip', self.app.get('/submissions').text.replace('M21.44', 'paperclip'))


class TestUserRoleCannotPurge(_AdminCase):
    role = 'user'

    def test_purge_forbidden_for_user(self):
        sub = self.make_sub(is_deleted=True)
        self.post('/submissions/bulk-update', action='purge', submission_ids=str(sub.id))
        self.assertIsNotNone(Submission.get_or_none(Submission.id == sub.id))

    def test_forms_page_forbidden(self):
        res = self.app.get('/forms', expect_errors=True)
        self.assertEqual(res.status_int, 403)
        self.assertIn('権限がありません', res.text)


class TestFormSettings(_AdminCase):
    def _save(self, **extra):
        params = {'form_id': 'contact', 'name': 'お問い合わせ', 'notify_email': 'a@example.com',
                  'enable_email_notification': 'on', 'is_active': 'on', 'id': str(self.form.id),
                  'rule_required': '', 'rule_email': '', 'rule_max_length': ''}
        params.update(extra)
        return self.post('/forms/save', **params)

    def test_rules_from_inputs(self):
        res = self._save(rule_required='name, email', rule_email='email', rule_max_length='message=2000\nname：50')
        self.assertEqual(res.status_int, 302)
        rules = json.loads(FormConfig.get_by_id(self.form.id).validation_rules)
        self.assertEqual(rules, {'required': ['name', 'email'], 'email': ['email'],
                                 'max_length': {'message': 2000, 'name': 50}})
        html = self.app.get('/forms/%d/edit' % self.form.id).text
        self.assertIn('message=2000', html)

    def test_empty_rules_clear(self):
        self.form.validation_rules = json.dumps({'required': ['x']})
        self.form.save()
        self._save()
        self.assertIsNone(FormConfig.get_by_id(self.form.id).validation_rules)

    def test_bad_max_length_line(self):
        res = self._save(rule_max_length='message two thousand')
        self.assertEqual(res.status_int, 200)
        self.assertIn('項目名=文字数', res.text)

    def test_create_redirects_to_edit_with_embed_code(self):
        res = self.post('/forms/save', form_id='new-one', name='New', notify_email='a@example.com',
                        enable_email_notification='on', is_active='on')
        self.assertIn('/forms/', res.headers['Location'])
        page = res.follow()
        self.assertIn('/f/new-one', page.text)
        self.assertIn('埋め込みコード', page.text)

    def test_toggle_form(self):
        self.post('/forms/%d/toggle' % self.form.id)
        self.assertFalse(FormConfig.get_by_id(self.form.id).is_active)

    def test_new_user_must_change_password(self):
        self.post('/users/add', username='hanako', password='Temp-Passw0rd', role='user')
        self.assertTrue(User.get(User.username == 'hanako').must_change_password)


class TestSummarize(unittest.TestCase):
    def test_picks_name_email_message(self):
        s = summarize({'お名前': '山田', 'メールアドレス': 'y@example.com', 'お問い合わせ内容': 'a\n b'})
        self.assertEqual(s['title'], '山田')
        self.assertEqual(s['email'], 'y@example.com')
        self.assertEqual(s['message'], 'a b')

    def test_fallbacks(self):
        self.assertEqual(summarize({})['title'], '(名前なし)')
        self.assertEqual(summarize({'email': 'x@example.com'})['title'], 'x@example.com')
        self.assertTrue(summarize({'note': 'z' * 500})['message'].endswith('…'))


class TestErrorPages(unittest.TestCase):
    def test_404_html_and_api_json(self):
        import main
        app = TestApp(main.app)
        res = app.get('/no-such-page', expect_errors=True)
        self.assertEqual(res.status_int, 404)
        self.assertIn('ページが見つかりません', res.text)
        res = app.get('/api/nothing', expect_errors=True)
        self.assertEqual(res.status_int, 404)
        self.assertEqual(res.content_type, 'application/json')

    def test_static_files(self):
        import main
        app = TestApp(main.app)
        res = app.get('/static/css/app.css')
        self.assertIn('max-age', res.headers['Cache-Control'])
        app.get('/static/js/app.js')
        app.get('/static/favicon.svg')


if __name__ == '__main__':
    unittest.main()
