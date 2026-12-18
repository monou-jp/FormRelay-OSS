#!/usr/bin/env python3
"""
CGI エントリーポイント（Xserver・ロリポップなどの共用サーバー向け）

・1行目の python3 のパスはサーバーに合わせて書き換えてください
  （Xserver の例: #!/usr/bin/python3.7 や #!/usr/local/bin/python3.7。`which python3.7` で確認できます）
・パーミッションは 755（または 705）にしてください。
・このファイルと同じフォルダに dev.flag を置くと、CGI ではなく開発用サーバーとして起動します。
・アプリ本体を公開フォルダの外に置く場合は deploy/cgi/index.cgi を使ってください。

注意: CGI では標準出力がそのまま応答になるため、print を使わないでください。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config  # noqa: E402

if os.path.exists(os.path.join(config.BASE_DIR, 'dev.flag')):
    from bottle import run  # noqa: E402
    from main import app, init_db  # noqa: E402
    init_db()
    run(app, host='localhost', port=int(os.getenv('PORT', 8080)), debug=config.DEBUG, reloader=False)
else:
    from main import run_cgi  # noqa: E402
    run_cgi()
