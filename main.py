"""
FormRelay アプリケーション本体

開発用サーバーで起動:   python main.py      （http://localhost:8080）
WSGI サーバーで起動:    gunicorn wsgi:application
CGI で動かす場合:       index.cgi（または index.py）を使う
"""
import logging
import os
import secrets

from bottle import Bottle, static_file

import config
from app.models.base import db
from app.models.schema import ALL_MODELS, User
from app.routes.api import setup_api_routes
from app.routes.admin import setup_admin_routes
from app.utils.logger import setup_logging
from app.utils.storage import ensure_private_dir

__version__ = '0.5.0'

setup_logging()
logger = logging.getLogger(__name__)

app = Bottle()


def _create_initial_admin():
    """ユーザーが1人もいなければ管理者 admin を作る"""
    from app.utils.auth import hash_password
    if User.select().count() > 0:
        return None

    password = config.INITIAL_ADMIN_PASSWORD or secrets.token_urlsafe(12)
    User.create(username='admin', password=hash_password(password), role='admin',
                must_change_password=True)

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


def init_db():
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

    _create_initial_admin()


@app.hook('before_request')
def _db_connect():
    if db.is_closed():
        db.connect(reuse_if_open=True)


# 静的ファイル（app/static）
@app.route('/static/<filename:path>')
def send_static(filename):
    return static_file(filename, root=os.path.join(config.BASE_DIR, 'app', 'static'))


setup_api_routes(app)
setup_admin_routes(app)


def run_cgi():
    """CGI として1リクエストを処理する（index.py・deploy/cgi/index.cgi から呼ぶ）"""
    from bottle import run
    from app.utils.backup import backup_db, run_maintenance
    init_db()
    backup_db()        # 前回から BACKUP_INTERVAL_HOURS 経っているときだけ実行される
    run_maintenance()  # 保存期間を過ぎたデータの削除（1日1回）
    run(app, server='cgi')


if __name__ == '__main__':
    from app.utils.backup import backup_db
    from bottle import run
    init_db()
    backup_db()
    host = os.getenv('HOST', '127.0.0.1')
    port = int(os.getenv('PORT', 8080))
    print(f"FormRelay {__version__} running on http://{host}:{port}/")
    run(app, host=host, port=port, debug=config.DEBUG, reloader=config.DEBUG)
