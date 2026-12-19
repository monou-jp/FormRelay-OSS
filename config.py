"""
FormRelay の設定

このファイルは直接編集せず、次のどちらかで上書きしてください。
  1. 同じフォルダに config_local.py を作り、変えたい値だけ書く（CGI・共用サーバー向け）
     例: SMTP_SERVER = 'sv1234.xserver.jp'
  2. 環境変数 FORMRELAY_<設定名> で指定する（例: FORMRELAY_SMTP_SERVER）

config_local.py は .gitignore 済みです。パスワードなどの秘密情報はそちらに書いてください。
設定例は config_local.example.py を参照してください。
"""
import os
import secrets

# ベースディレクトリ
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# データ保存先（DB・ログ・秘密鍵・バックアップ）
DATA_DIR = os.path.join(BASE_DIR, 'data')


def _env(name, default):
    """環境変数 FORMRELAY_<name> があれば型を合わせて返す"""
    raw = os.getenv('FORMRELAY_' + name)
    if raw is None:
        return default
    if isinstance(default, bool) or default is None:
        if default is None and raw.strip() == '':
            return None
        return raw.strip().lower() in ('1', 'true', 'yes', 'on')
    if isinstance(default, int):
        try:
            return int(raw)
        except ValueError:
            return default
    if isinstance(default, (list, tuple, set)):
        return [v.strip() for v in raw.split(',') if v.strip()]
    return raw


# --- セキュリティ ---------------------------------------------------------
SECRET_KEY = os.getenv('FORMRELAY_SECRET_KEY') or os.getenv('SECRET_KEY') or ''
SESSION_NAME = 'formrelay_session'
SALT = 'formrelay_salt_for_it_sd'
SESSION_MAX_AGE = 60 * 60 * 12          # ログインの有効期間（秒）
# Cookie に Secure 属性を付けるか。None なら BASE_URL が https のとき自動で付ける
SESSION_COOKIE_SECURE = None

# リバースプロキシ配下で X-Forwarded-For を信用するか。
# 信用すると送信元IPを偽装できるため、前段にプロキシがある場合だけ True にしてください。
TRUST_PROXY_HEADERS = False

# ログイン試行の制限（同じIPから LOGIN_MAX_ATTEMPTS 回失敗すると LOGIN_LOCK_MINUTES 分ロック）
LOGIN_MAX_ATTEMPTS = 5
LOGIN_LOCK_MINUTES = 15

# 初回起動時に作る管理者のパスワード。空ならランダム生成して data/initial_admin_password.txt に保存
INITIAL_ADMIN_PASSWORD = ''

# --- データベース ---------------------------------------------------------
DATABASE_PATH = os.path.join(DATA_DIR, 'formrelay.db')

# --- アップロード ---------------------------------------------------------
UPLOAD_DIR = os.path.join(BASE_DIR, 'uploads')
MAX_UPLOAD_SIZE = 10 * 1024 * 1024      # 1ファイルあたりの上限（バイト）
MAX_REQUEST_SIZE = 25 * 1024 * 1024     # 1回の送信全体の上限（バイト）
MAX_FILES_PER_SUBMISSION = 5
ALLOWED_EXTENSIONS = {'.pdf', '.jpg', '.jpeg', '.png', '.gif', '.zip', '.txt', '.doc', '.docx',
                      '.xls', '.xlsx', '.csv'}

# --- メール ---------------------------------------------------------------
MAIL_BACKEND = 'smtp'                   # 現在は 'smtp' のみ対応
SMTP_SERVER = 'localhost'
SMTP_PORT = 1025
SMTP_USER = ''
SMTP_PASSWORD = ''
SMTP_USE_TLS = False                    # STARTTLS（ポート587など）
SMTP_USE_SSL = False                    # SMTP over SSL（ポート465など）
SMTP_TIMEOUT = 20                       # 秒
FROM_EMAIL = 'noreply@example.com'
FROM_NAME = 'FormRelay'

# --- スパム対策・アクセス制限 --------------------------------------------
RATE_LIMIT_SECONDS = 60                 # 同じIPからの送信を数える時間（秒）
RATE_LIMIT_COUNT = 5                    # その時間内に許可する回数
IP_BLACKLIST = []                       # 拒否するIPアドレスのリスト
UA_CHECK_ENABLED = False                # User-Agent が空・ボットっぽい送信を拒否する

RECAPTCHA_ENABLED = False
RECAPTCHA_SITE_KEY = ''
RECAPTCHA_SECRET_KEY = ''

SPAM_CHECK_MIN_JP_CHARS = 3             # 「日本語必須」のフォームで必要な最低文字数
SPAM_CHECK_MAX_URLS = 3                 # 本文に許可する最大URL数
SPAM_CHECK_NG_WORDS = [                 # NGワード
    'casino', 'viagra', 'poker', 'porn', 'lottery', 'inheritance', 'bank account'
]

# --- 画面・サーバー -------------------------------------------------------
PER_PAGE = 20
BASE_URL = 'http://localhost:8080'      # 通知メール内のリンクに使う管理画面のURL
URL_PREFIX = 'auto'                     # 管理画面のリンクの先頭に付けるパス。'auto' は自動判定（例: '/formrelay'）
DEBUG = False

# --- ログ・バックアップ ---------------------------------------------------
LOG_LEVEL = 'INFO'
LOG_FILE = os.path.join(DATA_DIR, 'app.log')
BACKUP_INTERVAL_HOURS = 24              # 自動バックアップの間隔（時間）
BACKUP_KEEP = 5                         # 残すバックアップの数

# --- データの保存期間（個人情報を持ちすぎないために） ---------------------
TRASH_RETENTION_DAYS = 30               # ごみ箱に入れたデータを完全削除するまでの日数（0 で自動削除しない）
RETENTION_DAYS = 0                      # 受信から何日で全データを完全削除するか（0 で無期限）
SPAM_RETENTION_DAYS = 90                # スパム判定されたデータを完全削除するまでの日数（0 で自動削除しない）
CSV_EXPORT_LIMIT = 10000                # CSV 出力の最大件数


# DATA_DIR だけ変えたときに、その下のファイルも一緒に移すための記録
_DATA_DIR_DEFAULT = DATA_DIR
_DERIVED_DEFAULTS = {'DATABASE_PATH': DATABASE_PATH, 'LOG_FILE': LOG_FILE}

# --- 環境変数による上書き -------------------------------------------------
for _name, _value in list(globals().items()):
    if _name.isupper() and not _name.startswith('_') and _name not in ('BASE_DIR', 'SECRET_KEY'):
        globals()[_name] = _env(_name, _value)

# --- config_local.py による上書き ----------------------------------------
try:
    from config_local import *  # noqa: F401,F403
except ImportError:
    pass

if DATA_DIR != _DATA_DIR_DEFAULT:
    for _name, _default in _DERIVED_DEFAULTS.items():
        if globals()[_name] == _default:
            globals()[_name] = os.path.join(DATA_DIR, os.path.basename(_default))


def _load_or_create_secret_key():
    """SECRET_KEY が未設定なら data/secret.key から読む。無ければ生成して保存する"""
    key_file = os.path.join(DATA_DIR, 'secret.key')
    if os.path.exists(key_file):
        with open(key_file, 'r') as f:
            key = f.read().strip()
            if key:
                return key
    new_key = secrets.token_hex(32)
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(new_key)
    except OSError:
        # 書き込めない場合はメモリ上のみ（再起動でログインが切れる）
        pass
    return new_key


if not SECRET_KEY:
    SECRET_KEY = _load_or_create_secret_key()


def cookie_secure():
    """セッションCookieに Secure 属性を付けるか"""
    if SESSION_COOKIE_SECURE is None:
        return str(BASE_URL).lower().startswith('https://')
    return bool(SESSION_COOKIE_SECURE)
