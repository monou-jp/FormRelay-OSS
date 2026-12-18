#!/usr/bin/env python3
"""
CGI エントリーポイント（Xserver・ロリポップなどの共用サーバー向け）

・1行目の python3 のパスはサーバーに合わせて書き換えてください。
・パーミッションは 755（または 705）にしてください。
・このファイルと同じフォルダに dev.flag を置くと、開発用サーバーとして起動します。

注意: CGI では標準出力がそのまま応答になるため、print を使わないでください。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from bottle import run  # noqa: E402
from main import app, init_db  # noqa: E402
from app.utils.backup import backup_db, run_maintenance  # noqa: E402
import config  # noqa: E402

init_db()
backup_db()  # 前回から BACKUP_INTERVAL_HOURS 経っているときだけ実行される
run_maintenance()  # 保存期間を過ぎたデータの削除（1日1回）

if os.path.exists(os.path.join(config.BASE_DIR, 'dev.flag')):
    run(app, host='localhost', port=int(os.getenv('PORT', 8080)), debug=config.DEBUG, reloader=False)
else:
    run(app, server='cgi')
