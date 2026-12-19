"""
FormRelay のローカル設定例

このファイルを config_local.py という名前でコピーし、必要な行だけ残して書き換えてください。
config_local.py は .gitignore 済みなので、パスワードを書いても Git には入りません。

    cp config_local.example.py config_local.py

書かなかった項目は config.py の既定値が使われます。
"""

# --- 管理画面の URL（通知メールのリンクと、HTTPS 判定に使います） ---
BASE_URL = 'https://example.com/formrelay/index.py'

# --- メール送信（例: Xserver） ---
SMTP_SERVER = 'sv12345.xserver.jp'
SMTP_PORT = 465
SMTP_USE_SSL = True           # 465 番なら SSL、587 番なら SMTP_USE_TLS = True
SMTP_USE_TLS = False
SMTP_USER = 'noreply@example.com'
SMTP_PASSWORD = 'change-me'
FROM_EMAIL = 'noreply@example.com'
FROM_NAME = 'お問い合わせフォーム'

# --- 初期管理者のパスワード（空なら自動生成して data/initial_admin_password.txt に保存） ---
# INITIAL_ADMIN_PASSWORD = ''

# --- データの保存先（公開フォルダの外を推奨） ---
# DATA_DIR = '/home/USER/formrelay-data'
# UPLOAD_DIR = '/home/USER/formrelay-data/uploads'

# --- リバースプロキシ（nginx など）の後ろで動かす場合だけ True ---
# TRUST_PROXY_HEADERS = False

# --- スパム対策 ---
# RATE_LIMIT_SECONDS = 60
# RATE_LIMIT_COUNT = 5
# IP_BLACKLIST = ['203.0.113.10']
# UA_CHECK_ENABLED = True
# RECAPTCHA_ENABLED = True
# RECAPTCHA_SITE_KEY = ''
# RECAPTCHA_SECRET_KEY = ''

# --- データの保存期間（日） ---
# TRASH_RETENTION_DAYS = 30
# SPAM_RETENTION_DAYS = 90
# RETENTION_DAYS = 365        # 0 は無期限
