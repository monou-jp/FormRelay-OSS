"""ごみ箱・CSV出力・自動返信・定期削除・管理コマンドのテスト"""
import datetime
import json
import unittest
from unittest.mock import patch

from bottle import Bottle
from webtest import TestApp

import config
from app.models.base import db
from app.models.schema import ALL_MODELS, User, FormConfig, Submission
from app.routes.admin import setup_admin_routes
from app.routes.api import setup_api_routes
from app.utils.auth import hash_password, generate_session_token, csrf_token_for
from app.utils.backup import cleanup_old_submissions
from app.utils.notify import render_auto_reply


class _Base(unittest.TestCase):
    def setUp(self):
        db.init(':memory:')
        db.connect(reuse_if_open=True)
        db.create_tables(ALL_MODELS)
        self.form = FormConfig.create(form_id='f', name='お問い合わせ', notify_email='owner@example.com',
                                      allowed_domains='*')

    def tearDown(self):
        db.close()

    def make_sub(self, data, **kw):
        return Submission.create(form=self.form, data=json.dumps(data, ensure_ascii=False),
                                 ip_address='1.1.1.1', user_agent='ua', **kw)


class TestAdminFeatures(_Base):
    def setUp(self):
        super(TestAdminFeatures, self).setUp()
        self.admin = User.create(username='admin', password=hash_password('password123'), role='admin')
        app = Bottle()
        setup_admin_routes(app)
        self.app = TestApp(app)
        token = generate_session_token(self.admin.id, self.admin.password)
        self.app.set_cookie(config.SESSION_NAME, token)
        self.csrf = csrf_token_for(token)

    def bulk(self, action, ids):
        return self.app.post('/submissions/bulk-update',
                             params=[('action', action), ('csrf_token', self.csrf)] +
                                    [('submission_ids', str(i)) for i in ids])

    def test_trash_restore_purge(self):
        sub = self.make_sub({'name': 'a'})
        self.bulk('delete', [sub.id])
        sub = Submission.get_by_id(sub.id)
        self.assertTrue(sub.is_deleted)
        self.assertIsNotNone(sub.deleted_at)
        self.assertIn('Trash', self.app.get('/submissions?trash=1').body.decode('utf-8'))

        self.bulk('restore', [sub.id])
        self.assertFalse(Submission.get_by_id(sub.id).is_deleted)

        # ごみ箱に無いものは完全削除されない
        self.bulk('purge', [sub.id])
        self.assertEqual(Submission.select().count(), 1)
        self.bulk('delete', [sub.id])
        self.bulk('purge', [sub.id])
        self.assertEqual(Submission.select().count(), 0)

    def test_csv_export(self):
        self.make_sub({'name': '山田', 'message': '=HYPERLINK("http://evil")'})
        self.make_sub({'name': 'spam'}, status='spam')
        res = self.app.get('/submissions/export.csv')
        self.assertIn('text/csv', res.headers['Content-Type'])
        text = res.body.decode('utf-8')
        self.assertTrue(text.startswith('\ufeff'))
        self.assertIn('山田', text)
        self.assertIn("'=HYPERLINK", text)  # 数式として実行されない
        self.assertNotIn('spam', text.split('\n', 1)[1])  # 既定でスパムは除外

    def test_auto_reply_template_validation(self):
        res = self.app.post('/forms/save', params={
            'csrf_token': self.csrf, 'form_id': 'g', 'name': 'G', 'notify_email': 'a@example.com',
            'enable_email_notification': 'on', 'auto_reply_enabled': 'on',
            'auto_reply_body': 'Hello {name}'})
        self.assertIn('only use {form_name}', res.body.decode('utf-8'))
        self.assertIsNone(FormConfig.get_or_none(FormConfig.form_id == 'g'))


class TestAutoReply(_Base):
    def setUp(self):
        super(TestAutoReply, self).setUp()
        app = Bottle()
        setup_api_routes(app)
        self.app = TestApp(app)

    def test_render_has_no_submitted_values(self):
        self.form.auto_reply_body = 'Thanks for contacting {form_name}. {email}'
        subject, body = render_auto_reply(self.form)
        self.assertIn('お問い合わせ', subject)
        self.assertIn('Thanks for contacting お問い合わせ.', body)

    @patch('app.routes.api.send_email', return_value=(True, None))
    def test_auto_reply_sent_only_when_enabled(self, mail):
        self.app.post('/api/form', params={'form_id': 'f', 'email': 'visitor@example.com'},
                      headers={'Accept': 'application/json'})
        self.assertEqual(mail.call_count, 1)  # 通知だけ

        self.form.auto_reply_enabled = True
        self.form.save()
        mail.reset_mock()
        self.app.post('/api/form', params={'form_id': 'f', 'email': 'visitor@example.com'},
                      headers={'Accept': 'application/json'})
        self.assertEqual(mail.call_count, 2)
        to_list = mail.call_args_list[1][1]['to_list']
        self.assertEqual(to_list, 'visitor@example.com')
        self.assertFalse(mail.call_args_list[1][1]['is_html'])

    @patch('app.routes.api.send_email', return_value=(True, None))
    def test_no_auto_reply_for_spam(self, mail):
        self.form.auto_reply_enabled = True
        self.form.save()
        self.app.post('/api/form', params={'form_id': 'f', 'email': 'visitor@example.com',
                                           '_honeypot': 'bot'}, headers={'Accept': 'application/json'})
        self.assertEqual(mail.call_count, 0)


class TestRetention(_Base):
    def test_cleanup_modes(self):
        old = datetime.datetime.now() - datetime.timedelta(days=40)
        trashed = self.make_sub({'a': 1}, is_deleted=True, deleted_at=old)
        recent_trash = self.make_sub({'a': 2}, is_deleted=True, deleted_at=datetime.datetime.now())
        spam = self.make_sub({'a': 3}, status='spam', created_at=old)
        keep = self.make_sub({'a': 4}, created_at=old)

        self.assertEqual(cleanup_old_submissions(30, only_deleted=True), 1)
        self.assertIsNone(Submission.get_or_none(Submission.id == trashed.id))
        self.assertIsNotNone(Submission.get_or_none(Submission.id == recent_trash.id))

        self.assertEqual(cleanup_old_submissions(30, only_spam=True), 1)
        self.assertIsNone(Submission.get_or_none(Submission.id == spam.id))
        self.assertIsNotNone(Submission.get_or_none(Submission.id == keep.id))

        self.assertEqual(cleanup_old_submissions(0), 0)  # 0 は無期限


if __name__ == '__main__':
    unittest.main()


class TestSubdirectoryDeploy(_Base):
    """/formrelay のようなサブフォルダに置いたときに、リンクとリダイレクトがそのフォルダを含むこと"""
    def setUp(self):
        super(TestSubdirectoryDeploy, self).setUp()
        admin = User.create(username='admin', password=hash_password('password123'), role='admin')
        app = Bottle()
        setup_admin_routes(app)
        self.app = TestApp(app, extra_environ={'SCRIPT_NAME': '/formrelay/index.cgi',
                                               'REQUEST_URI': '/formrelay/'})
        self.token = generate_session_token(admin.id, admin.password)

    def test_redirect_and_links(self):
        res = self.app.get('/')
        self.assertIn('/formrelay/login', res.headers['Location'])
        self.app.set_cookie(config.SESSION_NAME, self.token)
        body = self.app.get('/').body.decode('utf-8')
        self.assertIn('href="/formrelay/submissions"', body)
