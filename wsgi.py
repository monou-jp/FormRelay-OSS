"""WSGI エントリーポイント（gunicorn / uWSGI / mod_wsgi / Passenger 用）

例: gunicorn -b 127.0.0.1:8080 wsgi:application
"""
from main import app, init_db
from app.utils.backup import backup_db, run_maintenance

init_db()
backup_db()
run_maintenance()

application = app
