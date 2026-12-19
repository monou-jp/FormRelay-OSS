# 共用サーバー（CGI）に設置する

Xserver・ロリポップなど、SSH と Python 3.7 以上が使え、CGI が動く共用サーバー向けの手順です。例は Xserver で書いています。

おすすめは **アプリ本体を公開フォルダ（public_html）の外に置き、入口の CGI ファイルだけを公開フォルダに置く** 方法です。DB・ログ・添付ファイルが URL から見られる心配がなくなります。

```
/home/ユーザー名/
├── formrelay/                         ← アプリ本体（公開フォルダの外）
│   ├── app/ main.py config_local.py ...
│   └── data/                          ← DB・ログ（自動で作られる）
└── example.com/public_html/
    └── formrelay/                     ← 公開する場所（URL: https://example.com/formrelay/）
        ├── index.cgi                  ← deploy/cgi/index.cgi をコピー
        └── .htaccess                  ← deploy/cgi/.htaccess をコピー
```

## 1. Python のバージョンを確かめる

SSH でログインし、使える Python を確認します。

```bash
ls /usr/bin/python3* /usr/local/bin/python3* 2>/dev/null
python3.7 --version   # 例。3.7 以上ならどれでも構いません
```

以下、見つかった Python を `python3.7` と書きます。パス（例: `/usr/bin/python3.7`）も控えておきます。

## 2. アプリを置いてライブラリを入れる

```bash
cd ~
git clone https://github.com/monou-jp/FormRelay-OSS.git formrelay
#（git が使えない場合は ZIP をダウンロードして ~/formrelay に展開）
cd ~/formrelay
python3.7 -m pip install --user -r requirements.txt
```

## 3. 設定ファイルを作る

```bash
cp config_local.example.py config_local.py
chmod 600 config_local.py
```

`config_local.py` の主な項目:

```python
BASE_URL = 'https://example.com/formrelay'   # 管理画面の URL（通知メールのリンクに使う）

SMTP_SERVER = 'sv12345.xserver.jp'           # サーバーパネルの「メールアカウント設定」で確認
SMTP_PORT = 465
SMTP_USE_SSL = True
SMTP_USER = 'noreply@example.com'
SMTP_PASSWORD = 'メールアカウントのパスワード'
FROM_EMAIL = 'noreply@example.com'
FROM_NAME = 'お問い合わせフォーム'
```

送信元（`FROM_EMAIL`）は、そのサーバーで作ったメールアドレスにしてください。別ドメインのアドレスにすると迷惑メール扱いされやすくなります。

続けて DB を作り、メール送信を確認します。

```bash
python3.7 manage.py init
python3.7 manage.py test-mail あなたのアドレス@example.com
cat data/initial_admin_password.txt   # 初期パスワード（ログイン後に削除）
```

## 4. 入口の CGI を公開フォルダに置く

```bash
mkdir -p ~/example.com/public_html/formrelay
cp ~/formrelay/deploy/cgi/index.cgi ~/formrelay/deploy/cgi/.htaccess ~/example.com/public_html/formrelay/
chmod 755 ~/example.com/public_html/formrelay/index.cgi
```

`index.cgi` を開いて2か所を書き換えます。

```python
#!/usr/bin/python3.7                 ← 1行目: 手順1で確認した Python のパス
APP_DIR = '/home/ユーザー名/formrelay'  ← アプリ本体の場所
```

> Windows で編集した場合は、改行コードを LF にしてください（CRLF のままだと 500 エラーになります）。

## 5. ブラウザで確認する

1. `https://example.com/formrelay/` を開くとログイン画面が出ます
2. `admin` と初期パスワードでログインし、新しいパスワードを設定します
3. `rm ~/formrelay/data/initial_admin_password.txt`
4. 「Forms」でフォームを作り、Allowed Domains にフォームを置くサイトのドメインを入れます
5. サイトのフォームの `action` を `https://example.com/formrelay/api/form` にして送信してみます

## うまく動かないとき

| 症状 | 確認すること |
|---|---|
| 500 Internal Server Error | `index.cgi` のパーミッションが 755 か、1行目の Python のパスが正しいか、改行コードが LF か |
| `ModuleNotFoundError` | `python3.7 -m pip install --user -r requirements.txt` を、CGI と同じ Python で実行したか |
| ログイン後にトップへ戻されない・リンク切れ | `.htaccess` が置かれているか（mod_rewrite が使えるか）。使えない場合は `https://example.com/formrelay/index.cgi/` のように開いても動きます |
| メールが届かない | `python3.7 manage.py test-mail` の結果と `data/app.log` を確認。迷惑メールフォルダも確認 |
| フォーム送信で "Domain not allowed" | フォーム設定の Allowed Domains に送信元サイトのドメインが入っているか |

エラーの詳細は `~/formrelay/data/app.log` に出ます。

## アプリ本体を公開フォルダに置く場合

公開フォルダの外に置けないサーバーでは、本体ごと公開フォルダに置き、`deploy/htaccess-public.example` を `.htaccess` という名前でアプリのフォルダにコピーしてください。`index.py` を入口に使い、`data/`・`app/` などへの直接アクセスを拒否します。

```bash
cp deploy/htaccess-public.example .htaccess
chmod 755 index.py
```

この場合も `data/` と `uploads/` には自動で `.htaccess`（アクセス拒否）が作られますが、外に置く方法の方が安全です。

## 更新するとき

[運用ガイドの「更新」](operations.md#更新) を見てください。
