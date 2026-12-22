"""
ブラウザ（Chrome ヘッドレス）を使った E2E テスト

必要なもの: pip install selenium と Chrome。どちらかが無い場合はスキップします。
本番のデータを汚さないよう、一時フォルダの DB を使います。
"""
import os
import random
import string
import tempfile
import threading
import time
import unittest

try:
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.common.by import By
except ImportError:  # selenium が無い環境ではテストごとスキップ
    webdriver = None

import config
from app.models.base import db
from app.models.schema import FormConfig, User, MailLog
from app.utils.auth import hash_password

ADMIN_USER = 'e2e-admin'
ADMIN_PASSWORD = 'E2e-Test-Passw0rd!'
PORT = 8081


@unittest.skipIf(webdriver is None, 'selenium is not installed')
class SeleniumTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 一時DBを使う（ユーザーを先に作るので、初期管理者ファイルも作られない）
        cls.tmpdir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        db.close()
        db.init(os.path.join(cls.tmpdir.name, 'e2e.db'))
        from main import app as bottle_app, init_db
        from app.models.schema import ALL_MODELS
        db.connect(reuse_if_open=True)
        db.create_tables(ALL_MODELS, safe=True)
        User.create(username=ADMIN_USER, password=hash_password(ADMIN_PASSWORD), role='admin')
        init_db()

        # メール送信をモック化（api モジュールが import した send_email を差し替える）
        import app.routes.api as api_module
        cls.api_module = api_module
        cls.original_send_email = api_module.send_email
        cls.last_sent_email = None

        def mock_send_email(to_list, subject, body, attachments=None, is_html=True, submission=None,
                            reply_to=None):
            cls.last_sent_email = {'to': to_list, 'subject': subject, 'body': body}
            MailLog.create(submission=submission, recipient=str(to_list), subject=subject, body=body,
                           status='success')
            return True, None

        api_module.send_email = mock_send_email

        FormConfig.create(form_id='test-form-id', name='Test Form', notify_email='test@example.com',
                          allowed_domains='*', is_active=True, subject_template='Test Submission: {name}',
                          success_url=f'http://localhost:{PORT}/static/success.html')

        config.BASE_URL = f'http://localhost:{PORT}'
        from bottle import run
        cls.server_thread = threading.Thread(
            target=run, kwargs={'app': bottle_app, 'host': 'localhost', 'port': PORT, 'quiet': True})
        cls.server_thread.daemon = True
        cls.server_thread.start()
        time.sleep(1)

        chrome_options = Options()
        chrome_options.add_argument("--headless=new")
        chrome_options.add_argument("--no-sandbox")
        chrome_options.add_argument("--disable-dev-shm-usage")
        try:
            cls.driver = webdriver.Chrome(options=chrome_options)
        except Exception as e:
            print(f"Skipping Selenium tests because ChromeDriver is not available: {e}")
            cls.driver = None

    @classmethod
    def tearDownClass(cls):
        if cls.driver:
            cls.driver.quit()
        cls.api_module.send_email = cls.original_send_email
        db.close()
        cls.tmpdir.cleanup()

    def setUp(self):
        if not self.driver:
            self.skipTest("Selenium driver not available")
        
        # レート制限をリセット
        from app.models.schema import RateLimit
        RateLimit.delete().execute()

        # テストフォームファイルのパス
        self.form_path = "file:///" + os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                   "test_form.html").replace(os.sep, "/").lstrip("/")

    def test_normal_submission(self):
        driver = self.driver
        driver.get(self.form_path)
        
        # フォームのactionをテストサーバーに向ける (ローカルファイルから送信するため)
        driver.execute_script(f"document.forms[0].action = 'http://localhost:{PORT}/api/form';")

        driver.find_element(By.ID, "name").send_keys("Test User")
        driver.find_element(By.ID, "email").send_keys("test@example.com")
        driver.find_element(By.ID, "message").send_keys("Hello World")
        
        driver.find_element(By.ID, "submit-btn").click()
        
        # 送信後の確認 (リダイレクト先や成功メッセージ)
        time.sleep(1)
        self.assertEqual(driver.current_url, f'http://localhost:{PORT}/static/success.html')
        
        # メールの送信内容も検証
        self.assertIsNotNone(self.__class__.last_sent_email)
        self.assertEqual(self.__class__.last_sent_email['to'], 'test@example.com')
        self.assertIn("Test User", self.__class__.last_sent_email['subject'])

    def test_boundary_values(self):
        """境界値テスト: 非常に長い文字列の入力"""
        driver = self.driver
        driver.get(self.form_path)
        driver.execute_script(f"document.forms[0].action = 'http://localhost:{PORT}/api/form';")

        long_name = "A" * 1000
        long_message = "M" * 10000
        
        driver.find_element(By.ID, "name").send_keys(long_name)
        driver.find_element(By.ID, "email").send_keys("long@example.com")
        driver.find_element(By.ID, "message").send_keys(long_message)
        
        driver.find_element(By.ID, "submit-btn").click()
        time.sleep(1)
        self.assertTrue("success" in driver.current_url.lower() or "Thank you" in driver.page_source)

    def test_random_strings(self):
        """ランダム文字列テスト"""
        driver = self.driver
        for _ in range(3):
            driver.get(self.form_path)
            driver.execute_script(f"document.forms[0].action = 'http://localhost:{PORT}/api/form';")
            
            # 制御文字や改行などはinput要素には適さない場合があるため、少しクリーンにする
            random_name = ''.join(random.choices(string.ascii_letters + string.digits + " !@#$%^&*()", k=50))
            random_email = ''.join(random.choices(string.ascii_letters, k=10)) + "@example.com"
            
            driver.find_element(By.ID, "name").clear()
            driver.find_element(By.ID, "name").send_keys(random_name)
            driver.find_element(By.ID, "email").clear()
            driver.find_element(By.ID, "email").send_keys(random_email)
            
            driver.find_element(By.ID, "submit-btn").click()
            time.sleep(2) # 送信完了を待機
            self.assertTrue("success" in driver.current_url.lower() or "Thank you" in driver.page_source)

    def test_error_logging(self):
        """エラー時のログ出力テスト (不正なform_id)"""
        driver = self.driver
        driver.get(self.form_path)
        driver.execute_script(f"document.forms[0].action = 'http://localhost:{PORT}/api/form';")
        
        # form_idを書き換えてエラーを誘発
        driver.execute_script("document.getElementsByName('form_id')[0].value = 'invalid-id';")
        
        driver.find_element(By.ID, "name").send_keys("Error User")
        driver.find_element(By.ID, "email").send_keys("error@example.com")
        
        driver.find_element(By.ID, "submit-btn").click()
        time.sleep(1)
        
        # ログファイルに送信内容が含まれているか確認
        # 入力値そのものはログに残さない（個人情報保護）。form_id と項目名だけが残る
        log_file = config.LOG_FILE
        if log_file and os.path.exists(log_file):
            with open(log_file, "r", encoding="utf-8") as f:
                logs = f.read()
                self.assertIn("invalid-id", logs)
                self.assertNotIn("Error User", logs)

    def test_admin_flow(self):
        """管理画面のログインからフォーム作成までのフロー"""
        driver = self.driver
        base_url = f"http://localhost:{PORT}"
        
        # 1. ログイン
        driver.get(f"{base_url}/login")
        driver.find_element(By.NAME, "username").send_keys(ADMIN_USER)
        driver.find_element(By.NAME, "password").send_keys(ADMIN_PASSWORD)
        driver.find_element(By.TAG_NAME, "button").click()
        
        time.sleep(1)
        self.assertIn("ダッシュボード", driver.page_source)
        
        # 2. フォーム新規作成
        driver.get(f"{base_url}/forms/new")
        driver.find_element(By.NAME, "form_id").send_keys("sel-test-form")
        driver.find_element(By.NAME, "name").send_keys("Selenium Test Form")
        driver.find_element(By.NAME, "notify_email").send_keys("sel@example.com")
        
        # Saveボタンまでスクロールしてからクリック
        save_btn = driver.find_element(By.CSS_SELECTOR, 'form[action="/forms/save"] button[type="submit"]')
        driver.execute_script("arguments[0].scrollIntoView();", save_btn)
        time.sleep(1)
        save_btn.click()
        
        time.sleep(1)
        self.assertIn("Selenium Test Form", driver.page_source)
        
        # 3. 作成したフォームで送信テスト
        driver.get(self.form_path)
        # form_idを今作ったものに書き換え
        driver.execute_script("document.getElementsByName('form_id')[0].value = 'sel-test-form';")
        driver.execute_script(f"document.forms[0].action = 'http://localhost:{PORT}/api/form';")
        
        driver.find_element(By.ID, "name").send_keys("Selenium User")
        driver.find_element(By.ID, "email").send_keys("sel-user@example.com")
        driver.find_element(By.ID, "submit-btn").click()
        
        time.sleep(1)
        self.assertTrue("success" in driver.current_url.lower() or "Thank you" in driver.page_source)
        
        # 4. 送信内容が管理画面に反映されているか確認
        driver.get(f"{base_url}/submissions")
        self.assertIn("Selenium User", driver.page_source)

    def test_rate_limiting(self):
        """レート制限のテスト"""
        driver = self.driver
        # 制限を厳しく設定 (一時的に)
        import config
        original_limit = config.RATE_LIMIT_COUNT
        config.RATE_LIMIT_COUNT = 1
        
        try:
            # 1回目: 成功
            driver.get(self.form_path)
            driver.execute_script(f"document.forms[0].action = 'http://localhost:{PORT}/api/form';")
            driver.find_element(By.ID, "name").send_keys("Rate User 1")
            driver.find_element(By.ID, "email").send_keys("rate1@example.com")
            driver.find_element(By.ID, "submit-btn").click()
            time.sleep(1)
            self.assertEqual(driver.current_url, f'http://localhost:{PORT}/static/success.html')
            
            # 2回目: 失敗 (429 Too Many Requests)
            driver.get(self.form_path)
            driver.execute_script(f"document.forms[0].action = 'http://localhost:{PORT}/api/form';")
            driver.find_element(By.ID, "name").send_keys("Rate User 2")
            driver.find_element(By.ID, "email").send_keys("rate2@example.com")
            driver.find_element(By.ID, "submit-btn").click()
            time.sleep(1)
            # エラーレスポンスがJSONで返るため、ブラウザにそのまま表示されるか、
            # サーバーエラーページが表示される
            self.assertIn("too many requests", driver.page_source.lower())
        finally:
            config.RATE_LIMIT_COUNT = original_limit

if __name__ == "__main__":
    unittest.main()
