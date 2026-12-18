#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FormRelay を公開フォルダ（public_html）の外に置くための CGI 入口

使い方（Xserver の例）:
  1. アプリ本体を /home/ユーザー名/formrelay/ に置く（public_html の外）
  2. このファイルと deploy/cgi/.htaccess を、公開したい場所
     （例: /home/ユーザー名/example.com/public_html/formrelay/）にコピーする
  3. 下の APP_DIR をアプリ本体の場所に書き換える
  4. 1行目の python3 のパスをサーバーに合わせ、パーミッションを 755 にする

こうすると DB・ログ・添付ファイルが URL から直接見られることがありません。
"""
import os
import sys

APP_DIR = '/home/USER/formrelay'  # ← アプリ本体の場所に書き換える

sys.path.insert(0, APP_DIR)
os.chdir(APP_DIR)

from main import run_cgi  # noqa: E402

run_cgi()
