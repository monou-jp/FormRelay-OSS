"""
認証まわり: パスワードハッシュ、セッショントークン、CSRFトークン
"""
import base64
import hashlib
import hmac
import secrets

from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

import config

# --- パスワードハッシュ ---------------------------------------------------
# 標準ライブラリの PBKDF2-HMAC-SHA256 を使う（追加パッケージ不要）
PBKDF2_ITERATIONS = 240000
_PREFIX = 'pbkdf2_sha256'


def _b64(raw):
    return base64.b64encode(raw).decode('ascii').rstrip('=')


def hash_password(password, iterations=PBKDF2_ITERATIONS, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('ascii'), iterations)
    return f'{_PREFIX}${iterations}${salt}${_b64(digest)}'


def _is_legacy_hash(hashed):
    """v0.4 以前の salt なし SHA-256（16進64桁）"""
    return len(hashed or '') == 64 and all(c in '0123456789abcdef' for c in hashed)


def check_password(password, hashed):
    if password is None or not hashed:
        return False
    if _is_legacy_hash(hashed):
        legacy = hashlib.sha256(password.encode('utf-8')).hexdigest()
        return hmac.compare_digest(legacy, hashed)
    try:
        prefix, iterations, salt, _ = hashed.split('$', 3)
        if prefix != _PREFIX:
            return False
        candidate = hash_password(password, int(iterations), salt)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(candidate, hashed)


def needs_rehash(hashed):
    """古い形式・弱い設定のハッシュなら True（ログイン成功時に作り直す）"""
    if _is_legacy_hash(hashed):
        return True
    try:
        prefix, iterations, _, _ = hashed.split('$', 3)
        return prefix != _PREFIX or int(iterations) < PBKDF2_ITERATIONS
    except (ValueError, TypeError, AttributeError):
        return True


# よく使われる初期パスワード。これでログインした場合はパスワード変更を強制する
WEAK_PASSWORDS = {'admin123', 'password', 'password123', 'admin', '12345678'}


# --- セッション -----------------------------------------------------------
def _serializer():
    # SECRET_KEY はテストなどで差し替えられるため毎回作る
    return URLSafeTimedSerializer(config.SECRET_KEY, salt=config.SALT)


def password_fingerprint(hashed):
    """パスワードを変えたら古いセッションが無効になるよう、ハッシュの指紋をトークンに入れる"""
    return hashlib.sha256((hashed or '').encode('utf-8')).hexdigest()[:16]


def generate_session_token(user_id, password_hash=None):
    if password_hash is None:
        from ..models.schema import User
        try:
            password_hash = User.get_by_id(user_id).password
        except User.DoesNotExist:
            password_hash = ''
    return _serializer().dumps({'uid': user_id, 'pv': password_fingerprint(password_hash)})


def verify_session_token(token, max_age=None):
    """有効なら {'uid': ..., 'pv': ...} を返す。無効なら None"""
    max_age = max_age or config.SESSION_MAX_AGE
    try:
        data = _serializer().loads(token, max_age=max_age)
    except (BadSignature, SignatureExpired, ValueError, TypeError):
        return None
    if not isinstance(data, dict) or 'uid' not in data:
        return None
    return data


# --- CSRF -----------------------------------------------------------------
def csrf_token_for(session_token):
    """セッショントークンから CSRF トークンを作る（ログイン中だけ有効）"""
    key = (config.SECRET_KEY + ':csrf').encode('utf-8')
    return hmac.new(key, (session_token or '').encode('utf-8'), hashlib.sha256).hexdigest()


def check_csrf(session_token, submitted):
    if not session_token or not submitted:
        return False
    return hmac.compare_digest(csrf_token_for(session_token), submitted)
