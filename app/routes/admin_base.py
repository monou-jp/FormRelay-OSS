import json
import os

from bottle import request, response, redirect, HTTPResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

import config
from ..models.schema import User
from ..utils.auth import verify_session_token, password_fingerprint, csrf_token_for, check_csrf

template_path = os.path.join(config.BASE_DIR, 'app', 'templates')

# autoescape を必ず有効にする（送信データを管理画面に表示するため。XSS対策）
_env = Environment(
    loader=FileSystemLoader(template_path),
    autoescape=select_autoescape(['html', 'htm', 'xml'], default_for_string=True, default=True),
)


def _from_json(value):
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return {}


_env.filters['from_json'] = _from_json

STATUS_LABELS = {
    'new': '未対応',
    'in_progress': '対応中',
    'completed': '完了',
    'spam': 'スパム',
}
_env.globals['STATUS_LABELS'] = STATUS_LABELS


def current_session_token():
    return request.get_cookie(config.SESSION_NAME)


def csrf_input():
    """フォームに埋め込む CSRF トークンの hidden input"""
    token = csrf_token_for(current_session_token())
    return Markup(f'<input type="hidden" name="csrf_token" value="{token}">')


def url_root():
    """
    アプリを置いた場所のパス（ドメイン直下なら ''、/formrelay に置いたなら '/formrelay'）。
    /formrelay/index.py/login のように直接アクセスされた場合は '/formrelay/index.py' を返し、
    .htaccess の書き換えで /formrelay/login と呼ばれた場合は '/formrelay' を返す。
    """
    prefix = getattr(config, 'URL_PREFIX', 'auto')
    if prefix != 'auto':
        return (prefix or '').rstrip('/')
    script = (request.environ.get('SCRIPT_NAME') or '').rstrip('/')
    uri = request.environ.get('REQUEST_URI')
    if script and uri is not None and not uri.startswith(script):
        script = script.rsplit('/', 1)[0]
    return script


def url(path):
    """アプリ内のパスを、置いた場所を含む URL パスにする"""
    return url_root() + path


def render_template(template_name, **kwargs):
    template = _env.get_template(template_name)
    kwargs['request'] = request
    kwargs['config'] = config
    kwargs['user'] = getattr(request, 'user', None)
    kwargs['csrf_input'] = csrf_input
    kwargs['root'] = url_root()
    return template.render(**kwargs)


def set_security_headers():
    """管理画面用のセキュリティヘッダー"""
    response.set_header('X-Frame-Options', 'DENY')
    response.set_header('X-Content-Type-Options', 'nosniff')
    response.set_header('Referrer-Policy', 'same-origin')
    response.set_header('Cache-Control', 'no-store')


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
            return redirect(url('/login'))
        request.user = user

        # 状態を変える操作は CSRF トークンを確認する
        if request.method == 'POST':
            submitted = request.forms.get('csrf_token') or request.get_header('X-CSRF-Token')
            if not check_csrf(current_session_token(), submitted):
                return HTTPResponse(status=403, body='Forbidden: invalid CSRF token. '
                                                     'Please reload the page and try again.')

        # 初期パスワードのままなら変更を求める
        if user.must_change_password and request.path not in ('/change_password', '/logout'):
            return redirect(url('/change_password'))

        return callback(*args, **kwargs)
    wrapper.__name__ = getattr(callback, '__name__', 'wrapper')
    return wrapper


def admin_required(callback):
    def inner(*args, **kwargs):
        if request.user.role != 'admin':
            return HTTPResponse(status=403, body='Forbidden: Admin access required')
        return callback(*args, **kwargs)
    inner.__name__ = getattr(callback, '__name__', 'inner')
    return login_required(inner)
