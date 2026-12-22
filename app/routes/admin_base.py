"""
管理画面の共通処理: テンプレート、ログイン確認、CSRF、セキュリティヘッダー、画面上のお知らせ（フラッシュ）
"""
import datetime
import json
import os
import urllib.parse

from bottle import request, response, redirect, HTTPResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

import config
from .. import __version__
from ..models.schema import User
from ..utils.auth import verify_session_token, password_fingerprint, csrf_token_for, check_csrf
from ..utils.icons import icon

template_path = os.path.join(config.BASE_DIR, 'app', 'templates')

# autoescape を必ず有効にする（送信データを管理画面に表示するため。XSS対策）
_env = Environment(
    loader=FileSystemLoader(template_path),
    autoescape=select_autoescape(['html', 'htm', 'xml'], default_for_string=True, default=True),
    trim_blocks=True,
    lstrip_blocks=True,
)

STATUS_LABELS = {
    'new': '未対応',
    'in_progress': '対応中',
    'completed': '完了',
    'spam': 'スパム',
}
ROLE_LABELS = {'admin': '管理者', 'user': '一般'}

# 送信内容の要約に使う項目名（よく使われる名前を優先順に）
NAME_KEYS = ('name', 'Name', 'お名前', '氏名', '名前', 'your-name', 'fullname', 'full_name',
             'company', 'company_name', '会社名')
EMAIL_KEYS = ('email', 'Email', 'mail', 'e-mail', 'メールアドレス', 'your-email')
MESSAGE_KEYS = ('message', 'Message', 'お問い合わせ内容', '内容', '本文', 'メッセージ', 'body', 'content',
                'inquiry', 'your-message', 'comment', 'comments', 'subject', '件名')


# --- テンプレート用の関数・フィルター --------------------------------------
def _from_json(value):
    try:
        data = json.loads(value)
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def _first(data, keys):
    for k in keys:
        v = data.get(k)
        if v and str(v).strip():
            return k, str(v).strip()
    return None, ''


def summarize(data):
    """一覧表示用に、送信内容から「誰から」「どのアドレス」「どんな内容」を取り出す"""
    if not isinstance(data, dict):
        data = _from_json(data)
    name_key, name = _first(data, NAME_KEYS)
    email_key, email = _first(data, EMAIL_KEYS)
    msg_key, message = _first(data, MESSAGE_KEYS)
    if not message:
        # 名前・メール以外で一番長い値を本文とみなす
        rest = [str(v) for k, v in data.items() if k not in (name_key, email_key) and v]
        message = max(rest, key=len) if rest else ''
    message = ' '.join(message.split())
    if len(message) > 140:
        message = message[:140] + '…'
    return {'name': name, 'email': email, 'message': message, 'title': name or email or '(名前なし)'}


def format_dt(value, style='short'):
    """日時の表示。short: 今日なら「今日 15:30」、今年なら「12/22 15:30」"""
    if not value:
        return ''
    if style == 'full':
        return value.strftime('%Y/%m/%d %H:%M:%S')
    today = datetime.date.today()
    d = value.date()
    if d == today:
        return '今日 ' + value.strftime('%H:%M')
    if d == today - datetime.timedelta(days=1):
        return '昨日 ' + value.strftime('%H:%M')
    if d.year == today.year:
        return value.strftime('%m/%d %H:%M').lstrip('0')
    return value.strftime('%Y/%m/%d')


def format_size(size):
    size = int(size or 0)
    if size < 1024:
        return f'{size} B'
    if size < 1024 * 1024:
        return f'{size / 1024:.1f} KB'
    return f'{size / 1024 / 1024:.1f} MB'


def qs(**params):
    """今のクエリ文字列の一部を差し替えたものを返す（ページ送り・タブ用）。None の値は消す"""
    current = dict(request.query.decode().items()) if request else {}
    current.update(params)
    clean = {k: v for k, v in current.items() if v not in (None, '')}
    return urllib.parse.urlencode(clean)


_env.filters['from_json'] = _from_json
_env.filters['summarize'] = summarize
_env.filters['dt'] = format_dt
_env.filters['filesize'] = format_size
_env.globals['STATUS_LABELS'] = STATUS_LABELS
_env.globals['ROLE_LABELS'] = ROLE_LABELS
_env.globals['icon'] = icon
_env.globals['version'] = __version__


# --- お知らせ（フラッシュメッセージ） --------------------------------------
FLASH_COOKIE = 'formrelay_flash'


def flash(message, kind='success'):
    """次に表示する画面にお知らせを出す（Cookie で1回だけ渡す。URL には残さない）"""
    value = urllib.parse.quote(f'{kind}|{message}', safe='')
    response.set_cookie(FLASH_COOKIE, value, path='/', httponly=True, samesite='Lax',
                        secure=config.cookie_secure(), max_age=120)


def pop_flash():
    raw = request.get_cookie(FLASH_COOKIE)
    if not raw:
        return None
    response.delete_cookie(FLASH_COOKIE, path='/')
    kind, _, message = urllib.parse.unquote(raw).partition('|')
    if kind not in ('success', 'error', 'info') or not message:
        return None
    return {'kind': kind, 'message': message[:300]}


# --- 設置場所（サブフォルダ対応） ------------------------------------------
def url_root():
    """
    アプリを置いた場所のパス（ドメイン直下なら ''、/forms に置いたなら '/forms'）。
    URL_PREFIX が 'auto' なら、サーバーが渡す SCRIPT_NAME から判定する。
    CGI で .htaccess により /forms/login → /forms/index.py/login と書き換えられた場合は '/forms'、
    /forms/index.py/login のように直接アクセスされた場合は '/forms/index.py' になる。
    """
    prefix = getattr(config, 'URL_PREFIX', 'auto')
    if prefix != 'auto':
        return '/' + (prefix or '').strip('/') if (prefix or '').strip('/') else ''
    script = (request.environ.get('SCRIPT_NAME') or '').rstrip('/')
    uri = request.environ.get('REQUEST_URI')
    if script and uri is not None and not uri.startswith(script):
        script = script.rsplit('/', 1)[0]
    return script


def redirect_to(path):
    """アプリ内のパス（/login など）へリダイレクトする。設置場所のパスを自動で付ける"""
    return redirect(url_root() + path)


# --- テンプレート描画 -------------------------------------------------------
def current_session_token():
    return request.get_cookie(config.SESSION_NAME)


def csrf_input():
    """フォームに埋め込む CSRF トークンの hidden input"""
    token = csrf_token_for(current_session_token())
    return Markup(f'<input type="hidden" name="csrf_token" value="{token}">')


def _nav_counts():
    from ..models.schema import Submission
    try:
        return {'new': Submission.select().where((Submission.status == 'new')
                                                 & (Submission.is_deleted == False)).count()}  # noqa: E712
    except Exception:
        return {'new': 0}


def render_template(template_name, **kwargs):
    template = _env.get_template(template_name)
    user = getattr(request, 'user', None)
    kwargs.setdefault('request', request)
    kwargs.setdefault('config', config)
    kwargs.setdefault('user', user)
    kwargs.setdefault('csrf_input', csrf_input)
    kwargs.setdefault('qs', qs)
    kwargs.setdefault('root', url_root())
    kwargs.setdefault('flash', pop_flash() if user is not None or template_name == 'login.html' else None)
    if user is not None:
        kwargs.setdefault('nav_counts', _nav_counts())
    return template.render(**kwargs)


# 管理画面は外部のファイルを一切読み込まないので、厳しい CSP をかける
CONTENT_SECURITY_POLICY = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
                           "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def set_security_headers():
    """管理画面用のセキュリティヘッダー"""
    response.set_header('X-Frame-Options', 'DENY')
    response.set_header('X-Content-Type-Options', 'nosniff')
    response.set_header('Referrer-Policy', 'same-origin')
    response.set_header('Cache-Control', 'no-store')
    response.set_header('Content-Security-Policy', CONTENT_SECURITY_POLICY)


# --- ログイン確認 -----------------------------------------------------------
def _load_user():
    token = current_session_token()
    if not token:
        return None
    data = verify_session_token(token)
    if not data:
        return None
    try:
        user = User.get_by_id(data['uid'])
    except (User.DoesNotExist, ValueError, TypeError):
        return None
    if not user.is_active:
        return None
    # パスワード変更後は古いセッションを無効にする
    if data.get('pv') != password_fingerprint(user.password):
        return None
    return user


def login_required(callback):
    def wrapper(*args, **kwargs):
        set_security_headers()
        user = _load_user()
        if user is None:
            return redirect_to('/login')
        request.user = user

        # 状態を変える操作は CSRF トークンを確認する
        if request.method == 'POST':
            submitted = request.forms.get('csrf_token') or request.get_header('X-CSRF-Token')
            if not check_csrf(current_session_token(), submitted):
                return HTTPResponse(status=403, body='Forbidden: invalid CSRF token. '
                                                     'Please reload the page and try again. '
                                                     '（画面を再読み込みしてからもう一度操作してください）')

        # 初期パスワードのままなら変更を求める
        if user.must_change_password and request.path not in ('/change_password', '/logout'):
            return redirect_to('/change_password')

        return callback(*args, **kwargs)
    wrapper.__name__ = getattr(callback, '__name__', 'wrapper')
    return wrapper


def admin_required(callback):
    def inner(*args, **kwargs):
        if request.user.role != 'admin':
            return HTTPResponse(status=403, body=render_template(
                'error.html', code=403, title='権限がありません',
                message='この操作は管理者だけが行えます。'))
        return callback(*args, **kwargs)
    inner.__name__ = getattr(callback, '__name__', 'inner')
    return login_required(inner)
