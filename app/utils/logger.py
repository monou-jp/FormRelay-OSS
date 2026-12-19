import logging
import os
import sys

import config

_HANDLER_TAG = '_formrelay_handler'


def setup_logging():
    """
    アプリケーションのロギング設定を初期化します。
    ファイルと標準エラーの両方に出力します（CGIでは標準出力に書くと応答が壊れるため stderr を使う）。
    何度呼んでもハンドラは重複しません。
    """
    level = getattr(logging, str(config.LOG_LEVEL).upper(), logging.INFO)
    formatter = logging.Formatter('[%(asctime)s] %(levelname)s in %(module)s: %(message)s')

    root = logging.getLogger()
    root.setLevel(level)

    # 以前にこの関数で付けたハンドラを外す
    for h in list(root.handlers):
        if getattr(h, _HANDLER_TAG, False):
            root.removeHandler(h)
            h.close()

    console_handler = logging.StreamHandler(sys.stderr)
    console_handler.setFormatter(formatter)
    setattr(console_handler, _HANDLER_TAG, True)
    root.addHandler(console_handler)

    if config.LOG_FILE:
        log_dir = os.path.dirname(config.LOG_FILE)
        if log_dir:
            from .storage import ensure_private_dir
            ensure_private_dir(log_dir)
        try:
            file_handler = logging.FileHandler(config.LOG_FILE, encoding='utf-8')
            file_handler.setFormatter(formatter)
            setattr(file_handler, _HANDLER_TAG, True)
            root.addHandler(file_handler)
        except OSError as e:
            root.warning("Cannot open log file %s: %s", config.LOG_FILE, e)

    return root


logger = logging.getLogger('formrelay')
