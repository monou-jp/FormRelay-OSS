"""
FormRelay のローカル設定の例

このファイルを config_local.py という名前でコピーし、必要な値だけ書き換えてください。
    cp config_local.example.py config_local.py

config_local.py は .gitignore 済みなので、パスワードなどの秘密情報はここに書きます。
書かなかった項目は config.py の既定値が使われます。設定項目の一覧は docs/configuration.md を参照してください。
"""

# --- 必ず確認する項目 -------------------------------------------------------

# 管理画面の URL（通知メール内のリンクに使う）。https にすると Cookie に Secure 属性が付きます
BASE_URL = 'https://forms.example.com'

# 通知メールの差出人
FROM_EMAIL = 'noreply@example.com'
FROM_NAME = 'FormRelay'

# SMTP サーバー
SMTP_SERVER = 'smtp.example.com'
SMTP_PORT = 587
SMTP_USER = 'noreply@example.com'
SMTP_PASSWORD = 'change-me'
SMTP_USE_TLS = True      # ポート 587（STARTTLS）なら True
SMTP_USE_SSL = False     # ポート 465（SMTPS）なら True（SMTP_USE_TLS は False に）

# --- 必要に応じて -----------------------------------------------------------

# セッション用の秘密鍵。空なら data/secret.key に自動生成されます（通常はそのままで OK）
# SECRET_KEY = ''

# 初回起動時に作る管理者 admin のパスワード。空ならランダム生成して
# data/initial_admin_password.txt に保存されます（manage.py create-user で自分で作ることもできます）
# INITIAL_ADMIN_PASSWORD = ''

# nginx などのリバースプロキシの後ろで動かす場合
# TRUST_PROXY_HEADERS = True
# PROXY_COUNT = 1

# データの保存先（DB・ログ・バックアップ・秘密鍵）。公開フォルダの外を推奨
# DATA_DIR = '/home/USER/formrelay-data'
# UPLOAD_DIR = '/home/USER/formrelay-data/uploads'

# reCAPTCHA v2
# RECAPTCHA_ENABLED = True
# RECAPTCHA_SITE_KEY = ''
# RECAPTCHA_SECRET_KEY = ''

# サブフォルダ（https://example.com/forms/）に置く場合。BASE_URL もサブフォルダまで含める
# URL_PREFIX = '/forms'

# データの保存期間（日数。0 で自動削除しない）
# TRASH_RETENTION_DAYS = 30
# SPAM_RETENTION_DAYS = 90
# RETENTION_DAYS = 365

# スパム対策
# RATE_LIMIT_SECONDS = 60
# RATE_LIMIT_COUNT = 5
# IP_BLACKLIST = ['203.0.113.10']
# SPAM_CHECK_MAX_URLS = 3
# SPAM_CHECK_NG_WORDS = ['casino', 'viagra']
