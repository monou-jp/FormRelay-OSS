"""WSGI エントリーポイント（gunicorn / uWSGI / mod_wsgi / Passenger 用）

例: gunicorn --preload -b 127.0.0.1:8080 wsgi:application
"""
from main import app, init_db
from app.models.base import db
from app.utils.backup import backup_db

init_db()
backup_db()
# gunicorn --preload などでプロセスが fork される前に接続を閉じる
# （各ワーカーはリクエスト時に自分の接続を開く）
db.close()

application = app
