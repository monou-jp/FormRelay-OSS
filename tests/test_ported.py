"""旧ブランチから取り込んだ機能のテスト: サブフォルダ設置・保存期間による自動削除・CSV 上限"""
import datetime
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from bottle import Bottle
from webtest import TestApp

import config
from app import maintenance
from app.models.base import db
from app.models.schema import ALL_MODELS, User, FormConfig, Submission, StatusHistory
from app.routes.admin import setup_admin_routes
from app.utils.auth import hash_password, generate_session_token, csrf_token_for


class _Base(unittest.TestCase):
    def setUp(self):
        db.init(':memory:')
        db.connect(reuse_if_open=True)
        db.create_tables(ALL_MODELS)
        self.user = User.create(username='boss', password=hash_password('Sup3rSecret!'), role='admin')
        self.form = FormConfig.create(form_id='f', name='F', notify_email='a@example.com')
        app = Bottle()
        setup_admin_routes(app)
        self.token = generate_session_token(self.user.id)
        self.csrf = csrf_token_for(self.token)
        self.app = TestApp(app)
        self.app.set_cookie(config.SESSION_NAME, self.token)

    def tearDown(self):
        db.close()

    def sub(self, **kw):
        return Submission.create(form=self.form, data=json.dumps({'name': 'x'}), ip_address='', user_agent='', **kw)


class TestUrlPrefix(_Base):
    def test_cgi_rewrite_detects_subfolder(self):
        env = {'SCRIPT_NAME': '/forms/index.py', 'REQUEST_URI': '/forms/submissions'}
        html = self.app.get('/submissions', extra_environ=env).text
        self.assertIn('href="/forms/static/css/app.css', html)
        self.assertIn('href="/forms/submissions/export.csv', html)
        self.assertIn('action="/forms/logout"', html)
        self.assertNotIn('href="/submissions"', html)

    def test_redirect_keeps_prefix(self):
        anon = TestApp(self.app.app)
        res = anon.get('/', extra_environ={'SCRIPT_NAME': '/forms/index.py', 'REQUEST_URI': '/forms/'})
        self.assertTrue(res.headers['Location'].endswith('/forms/login'))
        s = self.sub()
        res = self.app.post('/submissions/%d/delete' % s.id, {'csrf_token': self.csrf},
                            extra_environ={'SCRIPT_NAME': '/forms/index.py', 'REQUEST_URI': '/forms/x'})
        self.assertTrue(res.headers['Location'].endswith('/forms/submissions'))

    def test_manual_prefix_and_root(self):
        with patch.object(config, 'URL_PREFIX', '/app/'):
            self.assertIn('href="/app/submissions"', self.app.get('/').text)
        with patch.object(config, 'URL_PREFIX', ''):
            self.assertIn('href="/submissions"', self.app.get('/').text)
        self.assertIn('href="/submissions"', self.app.get('/').text)


class TestRetention(_Base):
    def test_trash_and_spam_retention(self):
        now = datetime.datetime.now()
        old = now - datetime.timedelta(days=40)
        old_trash = self.sub(is_deleted=True, deleted_at=old)
        new_trash = self.sub(is_deleted=True, deleted_at=now)
        legacy_trash = self.sub(is_deleted=True, created_at=old)  # deleted_at が無い古いデータ
        old_spam = self.sub(status='spam', created_at=now - datetime.timedelta(days=100))
        keep = self.sub(created_at=old)
        StatusHistory.create(submission=old_trash, old_status='new', new_status='new')
        with patch.object(config, 'TRASH_RETENTION_DAYS', 30), patch.object(config, 'SPAM_RETENTION_DAYS', 90), \
                patch.object(config, 'RETENTION_DAYS', 0):
            result = maintenance.apply_retention()
        self.assertEqual(result, {'trash': 2, 'spam': 1, 'all': 0})
        left = {s.id for s in Submission.select()}
        self.assertEqual(left, {new_trash.id, keep.id})
        self.assertNotIn(legacy_trash.id, left)
        self.assertNotIn(old_spam.id, left)

    def test_zero_disables(self):
        self.sub(is_deleted=True, deleted_at=datetime.datetime(2000, 1, 1))
        with patch.object(config, 'TRASH_RETENTION_DAYS', 0), patch.object(config, 'SPAM_RETENTION_DAYS', 0):
            self.assertEqual(maintenance.apply_retention()['trash'], 0)
        self.assertEqual(Submission.select().count(), 1)

    def test_scheduled_runs_once_a_day(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, 'DATA_DIR', tmp):
            maintenance._last_check = 0
            self.assertIsNotNone(maintenance.run_scheduled_maintenance())
            self.assertTrue(os.path.exists(os.path.join(tmp, '.last_maintenance')))
            maintenance._last_check = 0
            self.assertIsNone(maintenance.run_scheduled_maintenance())  # 24時間以内は実行しない

    def test_delete_sets_deleted_at(self):
        s = self.sub()
        self.app.post('/submissions/bulk-update', {'csrf_token': self.csrf, 'action': 'delete',
                                                   'submission_ids': str(s.id)})
        self.assertIsNotNone(Submission.get_by_id(s.id).deleted_at)
        self.app.post('/submissions/%d/restore' % s.id, {'csrf_token': self.csrf})
        self.assertIsNone(Submission.get_by_id(s.id).deleted_at)


class TestCsvLimit(_Base):
    def test_limit(self):
        for _ in range(5):
            self.sub()
        with patch.object(config, 'CSV_EXPORT_LIMIT', 3):
            body = self.app.get('/submissions/export.csv').body.decode('utf-8-sig')
        self.assertEqual(len(body.strip().splitlines()), 4)  # 見出し + 3 行


if __name__ == '__main__':
    unittest.main()
