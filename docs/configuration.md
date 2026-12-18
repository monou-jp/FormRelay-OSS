# 設定項目

設定の既定値は `config.py` にあります。`config.py` は直接編集せず、次のどちらかで上書きしてください（更新時に上書きされずに済みます）。

1. **`config_local.py`**（おすすめ）: `config_local.example.py` をコピーし、変えたい項目だけ書きます。Git には入りません
2. **環境変数**: `FORMRELAY_設定名` で指定します（例: `FORMRELAY_SMTP_SERVER=smtp.example.com`）。真偽値は `true` / `false`、リストはカンマ区切り

両方ある場合は `config_local.py` が優先されます。

## 基本

| 項目 | 既定値 | 説明 |
|---|---|---|
| `BASE_URL` | `http://localhost:8080` | 管理画面の URL。通知メールの「管理画面で開く」リンクと、Cookie の Secure 判定に使います |
| `URL_PREFIX` | `'auto'` | 管理画面のリンクの先頭に付けるパス。通常は自動判定で構いません。うまくいかない場合は `'/formrelay'` のように指定 |
| `DATA_DIR` | `data/` | DB・ログ・秘密鍵・バックアップの保存先。変えると `DATABASE_PATH` と `LOG_FILE` も一緒に移ります |
| `UPLOAD_DIR` | `uploads/` | 添付ファイルの保存先 |
| `DEBUG` | `False` | 開発用サーバーで自動リロードとエラー表示を有効にする。本番では False |
| `PER_PAGE` | `20` | 一覧の1ページの件数 |

## セキュリティ

| 項目 | 既定値 | 説明 |
|---|---|---|
| `SECRET_KEY` | （自動生成） | セッションと CSRF トークンの署名鍵。空なら `data/secret.key` に自動で作って使います。変えると全員ログアウトされます |
| `SESSION_MAX_AGE` | 12時間 | ログインの有効期間（秒） |
| `SESSION_COOKIE_SECURE` | `None` | Cookie に Secure を付けるか。None なら `BASE_URL` が https のとき自動で付けます |
| `TRUST_PROXY_HEADERS` | `False` | `X-Forwarded-For` から送信元 IP を取るか。nginx などの後ろで動かす場合だけ True。共用サーバーでは False のまま |
| `LOGIN_MAX_ATTEMPTS` / `LOGIN_LOCK_MINUTES` | `5` / `15` | 同じ IP から5回失敗すると15分ログインできなくなります。`python manage.py unlock` で解除 |
| `INITIAL_ADMIN_PASSWORD` | `''` | 初回起動時の管理者パスワード。空ならランダム生成して `data/initial_admin_password.txt` に保存 |

## メール

| 項目 | 既定値 | 説明 |
|---|---|---|
| `SMTP_SERVER` / `SMTP_PORT` | `localhost` / `1025` | SMTP サーバー |
| `SMTP_USE_SSL` | `False` | SMTP over SSL（465番など） |
| `SMTP_USE_TLS` | `False` | STARTTLS（587番など） |
| `SMTP_USER` / `SMTP_PASSWORD` | `''` | SMTP 認証。空なら認証しません |
| `SMTP_TIMEOUT` | `20` | 接続のタイムアウト（秒） |
| `FROM_EMAIL` / `FROM_NAME` | `noreply@example.com` / `FormRelay` | 送信元。SMTP サーバーと同じドメインのアドレスにしてください |

設定したら `python manage.py test-mail you@example.com` で送信を確認できます。

## 添付ファイル

| 項目 | 既定値 | 説明 |
|---|---|---|
| `MAX_UPLOAD_SIZE` | 10MB | 1ファイルの上限（バイト）。超えたファイルは保存しません |
| `MAX_REQUEST_SIZE` | 25MB | 1回の送信全体の上限（バイト）。超えると 413 を返します |
| `MAX_FILES_PER_SUBMISSION` | `5` | 1回の送信で保存するファイル数の上限 |
| `ALLOWED_EXTENSIONS` | pdf, jpg, png, zip, docx, xlsx など | 受け付ける拡張子 |

## スパム対策

| 項目 | 既定値 | 説明 |
|---|---|---|
| `RATE_LIMIT_SECONDS` / `RATE_LIMIT_COUNT` | `60` / `5` | 同じ IP から60秒に5回まで送信できます |
| `IP_BLACKLIST` | `[]` | 拒否する IP アドレス |
| `UA_CHECK_ENABLED` | `False` | User-Agent が空、またはボットらしい送信を拒否する |
| `SPAM_CHECK_MIN_JP_CHARS` | `3` | 「日本語必須」をオンにしたフォームで必要な日本語の文字数 |
| `SPAM_CHECK_MAX_URLS` | `3` | 本文に含められる URL の数 |
| `SPAM_CHECK_NG_WORDS` | casino など | NG ワード |
| `RECAPTCHA_ENABLED` / `RECAPTCHA_SITE_KEY` / `RECAPTCHA_SECRET_KEY` | 無効 | reCAPTCHA v2。有効にした場合、フォームに reCAPTCHA のウィジェットを置いてください |

スパムと判定された送信は、送信者には成功したように見せて、管理画面の「Spam」として保存します（通知メールは送りません）。

## ログ・バックアップ・保存期間

| 項目 | 既定値 | 説明 |
|---|---|---|
| `LOG_LEVEL` / `LOG_FILE` | `INFO` / `data/app.log` | ログ。送信内容（個人情報）は記録せず、項目名だけ記録します |
| `BACKUP_INTERVAL_HOURS` / `BACKUP_KEEP` | `24` / `5` | DB の自動バックアップの間隔と、残す数（`data/backups/`） |
| `TRASH_RETENTION_DAYS` | `30` | ごみ箱に入れてから完全削除するまでの日数（0 で自動削除しない） |
| `SPAM_RETENTION_DAYS` | `90` | スパムを完全削除するまでの日数（0 で自動削除しない） |
| `RETENTION_DAYS` | `0` | すべての送信データを完全削除するまでの日数（0 は無期限） |
| `CSV_EXPORT_LIMIT` | `10000` | CSV 出力の最大件数 |

保存期間を過ぎたデータの削除は、アクセスのついでに1日1回自動で行います。個人情報を必要以上に持ち続けないよう、運用に合わせて `RETENTION_DAYS` の設定もご検討ください。

## フォームごとの設定（管理画面）

管理画面の「Forms」で、フォームごとに次を設定します。

| 項目 | 説明 |
|---|---|
| Form ID | フォームの識別子（英数字・`-`・`_`、64文字まで）。HTML の `form_id` に書きます |
| Notification Emails | 通知先。カンマ区切りで複数可 |
| Allowed Domains | 送信を受け付けるサイト。`example.com`、`https://www.example.com`、`*.example.com`、`*`（すべて） |
| Email Subject / Body Template | 通知メールの件名・本文。`{form_name}` と `{項目名}` が使えます（本文は HTML、値は自動でエスケープ） |
| Success / Cancel Redirect URL | 送信後・エラー時に移動するページ |
| Validation Rules | 入力チェック（JSON）。例: `{"required": ["name", "email"], "email": ["email"], "max_length": {"message": 2000}}` |
| Auto-reply | 送信者（`email` 項目）への自動返信。使える差し込みは `{form_name}` だけです |
| Require Japanese | 日本語が含まれない送信をスパム扱いにする |
