"""
FormRelay アプリケーション本体

開発用サーバーで起動:   python main.py      （http://localhost:8080）
WSGI サーバーで起動:    gunicorn wsgi:application
CGI で動かす場合:       index.py を使う（docs/deployment.md 参照）
管理コマンド:           python manage.py --help
"""
import logging
import os
import secrets

from bottle import Bottle, static_file
from peewee import IntegrityError

import config
from app.models.base import db
from app.models.schema import ALL_MODELS, User
from app.routes.api import setup_api_routes
from app.routes.admin import setup_admin_routes
from app.utils.logger import setup_logging
from app.utils.storage import ensure_private_dir

from app import __version__  # noqa: E402,F401

setup_logging()
logger = logging.getLogger(__name__)

app = Bottle()


def _create_initial_admin():
    """ユーザーが1人もいなければ管理者 admin を作る"""
    from app.utils.auth import hash_password
    if User.select().count() > 0:
        return None

    password = config.INITIAL_ADMIN_PASSWORD or secrets.token_urlsafe(12)
    try:
        User.create(username='admin', password=hash_password(password), role='admin',
                    must_change_password=True)
    except IntegrityError:
        # 複数プロセスが同時に起動して、別のプロセスが先に作った場合
        return None

    if not config.INITIAL_ADMIN_PASSWORD:
        # ランダムに作ったパスワードはファイルにだけ書く（ログには出さない）
        path = os.path.join(config.DATA_DIR, 'initial_admin_password.txt')
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write("FormRelay initial admin account\n"
                        f"username: admin\npassword: {password}\n\n"
                        "Log in, change the password, then delete this file.\n")
            logger.warning("Initial admin user 'admin' created. Password saved to %s "
                           "(delete the file after logging in).", path)
        except OSError as e:
            logger.error("Could not write initial admin password file: %s", e)
    else:
        logger.warning("Initial admin user 'admin' created with INITIAL_ADMIN_PASSWORD.")
    return password


def init_db(create_admin=True):
    """テーブル作成・マイグレーション・初期管理者の作成（何度呼んでも安全）"""
    ensure_private_dir(config.DATA_DIR)
    if db.is_closed():
        db.connect(reuse_if_open=True)
    db.create_tables(ALL_MODELS, safe=True)

    try:
        from app.migrations import run_migrations
        run_migrations()
    except Exception as e:
        logger.error("Migration failed: %s", e)

    if create_admin:
        _create_initial_admin()


@app.hook('before_request')
def _db_connect():
    if db.is_closed():
        db.connect(reuse_if_open=True)
    # 保存期間を過ぎたデータの自動削除（1日1回。cron の無い共用サーバーでも動くように）
    from app.maintenance import run_scheduled_maintenance
    run_scheduled_maintenance()


@app.get('/healthz')
def healthz():
    """死活監視用（Docker の HEALTHCHECK・ロードバランサー向け）。DB に問い合わせられれば ok"""
    from bottle import HTTPResponse
    try:
        db.execute_sql('SELECT 1')
    except Exception as e:  # pragma: no cover
        logger.error("Health check failed: %s", e)
        return HTTPResponse(status=503, body='{"status": "error"}', content_type='application/json')
    return {'status': 'ok'}


# 静的ファイル（app/static）。URL に ?v=バージョン を付けているので長くキャッシュさせる
@app.route('/static/<filename:path>')
def send_static(filename):
    res = static_file(filename, root=os.path.join(config.BASE_DIR, 'app', 'static'))
    res.set_header('Cache-Control', 'public, max-age=604800')
    res.set_header('X-Content-Type-Options', 'nosniff')
    return res


def _error_page(code, title, message):
    from bottle import request, HTTPResponse
    from app.routes.api import API_PREFIXES
    if request.path.startswith(API_PREFIXES):
        import json
        return HTTPResponse(status=code, body=json.dumps({'error': title}),
                            content_type='application/json')
    from app.routes.admin_base import render_template, set_security_headers
    set_security_headers()
    return render_template('error.html', code=code, title=title, message=message)


@app.error(404)
def error_404(err):
    return _error_page(404, 'ページが見つかりません', 'URL が間違っているか、ページが削除された可能性があります。')


@app.error(405)
def error_405(err):
    return _error_page(405, 'この操作はできません', '画面を再読み込みしてからもう一度お試しください。')


@app.error(500)
def error_500(err):
    logger.error("Internal error: %s", getattr(err, 'exception', err))
    return _error_page(500, 'エラーが発生しました', '時間をおいてもう一度お試しください。'
                       '解決しない場合は管理者に連絡してください（詳細はログに記録されています）。')


setup_api_routes(app)
setup_admin_routes(app)


if __name__ == '__main__':
    from app.utils.backup import backup_db
    from bottle import run
    init_db()
    backup_db()
    host = os.getenv('HOST', '127.0.0.1')
    port = int(os.getenv('PORT', 8080))
    print(f"FormRelay {__version__} running on http://{host}:{port}/")
    run(app, host=host, port=port, debug=config.DEBUG, reloader=config.DEBUG)
