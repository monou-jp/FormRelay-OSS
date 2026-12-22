# 設定リファレンス

FormRelay の設定は `config.py` に既定値があり、次のどちらかの方法で上書きします。
`config.py` 自体は編集しないでください（アップデート時に上書きされるため）。

| 方法 | 向いている環境 | 書き方 |
| --- | --- | --- |
| `config_local.py` | 共用サーバー（CGI）・VPS | `config_local.example.py` をコピーして、変えたい値だけ Python の形式で書く |
| 環境変数 `FORMRELAY_<設定名>` | Docker・systemd・PaaS | `FORMRELAY_SMTP_SERVER=smtp.example.com` |

両方に書いた場合は **`config_local.py` が優先**されます。

```bash
cp config_local.example.py config_local.py
```

環境変数での型の扱い:

- 真偽値: `1` / `true` / `yes` / `on` が True、それ以外は False
- 数値: 整数として読む（読めない場合は既定値）
- リスト: カンマ区切り（例: `FORMRELAY_IP_BLACKLIST=203.0.113.1,203.0.113.2`）

## 必ず確認する設定

| 設定名 | 既定値 | 説明 |
| --- | --- | --- |
| `BASE_URL` | `http://localhost:8080` | 管理画面の URL。通知メール内のリンクに使う。`https://` で始めると Cookie に Secure 属性が付く |
| `FROM_EMAIL` | `noreply@example.com` | 通知・自動返信メールの差出人。SMTP サーバーが送信を許可しているアドレスにする |
| `FROM_NAME` | `FormRelay` | 差出人の表示名 |
| `SMTP_SERVER` | `localhost` | SMTP サーバー |
| `SMTP_PORT` | `1025` | ポート（587: STARTTLS / 465: SSL / 25: 平文） |
| `SMTP_USER` / `SMTP_PASSWORD` | 空 | SMTP 認証。空なら認証しない |
| `SMTP_USE_TLS` | `False` | STARTTLS を使う（ポート 587 など） |
| `SMTP_USE_SSL` | `False` | SMTP over SSL を使う（ポート 465 など）。`SMTP_USE_TLS` とは同時に使わない |

設定したら `python manage.py test-mail 自分のアドレス` で送信できるか確認してください。

### よく使うメールサービスの例

```python
# Xserver
SMTP_SERVER = 'sv12345.xserver.jp'
SMTP_PORT = 465
SMTP_USE_SSL = True
SMTP_USER = 'noreply@example.com'
SMTP_PASSWORD = '...'

# Gmail / Google Workspace（アプリパスワードが必要）
SMTP_SERVER = 'smtp.gmail.com'
SMTP_PORT = 587
SMTP_USE_TLS = True
SMTP_USER = 'you@gmail.com'
SMTP_PASSWORD = 'アプリパスワード'

# Amazon SES
SMTP_SERVER = 'email-smtp.ap-northeast-1.amazonaws.com'
SMTP_PORT = 587
SMTP_USE_TLS = True
SMTP_USER = 'SMTPユーザー名'
SMTP_PASSWORD = 'SMTPパスワード'
```

## セキュリティ・ログイン

| 設定名 | 既定値 | 説明 |
| --- | --- | --- |
| `SECRET_KEY` | 空（自動生成） | セッション署名用の鍵。空なら `data/secret.key` に自動生成して使う。変更すると全員ログアウトされる |
| `SESSION_MAX_AGE` | `43200`（12 時間） | ログインの有効期間（秒） |
| `SESSION_COOKIE_SECURE` | `None` | Cookie の Secure 属性。`None` なら `BASE_URL` が https のとき自動で付ける |
| `LOGIN_MAX_ATTEMPTS` | `5` | 同じ IP からこの回数ログインに失敗すると… |
| `LOGIN_LOCK_MINUTES` | `15` | …この時間（分）ログインを受け付けない |
| `INITIAL_ADMIN_PASSWORD` | 空 | ユーザーが 1 人もいないときに作る `admin` のパスワード。空ならランダム生成して `data/initial_admin_password.txt` に保存 |
| `TRUST_PROXY_HEADERS` | `False` | `X-Forwarded-For` から送信元 IP を取る。nginx などのリバースプロキシの後ろで動かすときだけ `True` |
| `PROXY_COUNT` | `1` | 前段のプロキシの段数。`X-Forwarded-For` の右から何番目を送信元 IP とするか |

> **注意:** `TRUST_PROXY_HEADERS = True` はプロキシの後ろでだけ使ってください。
> プロキシを通さずに直接アクセスできる状態で有効にすると、送信元 IP を偽装されてレート制限やログインのロックをすり抜けられます。

## スパム対策・アクセス制限

| 設定名 | 既定値 | 説明 |
| --- | --- | --- |
| `RATE_LIMIT_SECONDS` | `60` | 同じ IP からの送信を数える時間（秒） |
| `RATE_LIMIT_COUNT` | `5` | その時間内に受け付ける回数。超えると `429 Too many requests` |
| `IP_BLACKLIST` | `[]` | 拒否する IP アドレスのリスト |
| `UA_CHECK_ENABLED` | `False` | User-Agent が空、または `bot`・`curl` などを含む送信を拒否する |
| `RECAPTCHA_ENABLED` | `False` | reCAPTCHA v2 の検証を行う（**全フォーム共通**） |
| `RECAPTCHA_SITE_KEY` | 空 | reCAPTCHA のサイトキー（フォーム側の HTML で使う） |
| `RECAPTCHA_SECRET_KEY` | 空 | reCAPTCHA のシークレットキー |
| `SPAM_CHECK_MIN_JP_CHARS` | `3` | 「日本語を含まない送信をスパムとして扱う」を有効にしたフォームで、日本語（ひらがな・カタカナ・漢字）がこの文字数未満ならスパム扱い |
| `SPAM_CHECK_MAX_URLS` | `3` | 送信内容に含まれる URL がこの数を超えたらスパム扱い |
| `SPAM_CHECK_NG_WORDS` | `['casino', 'viagra', …]` | これらの語を含む送信をスパム扱い（大文字小文字は区別しない） |

スパムと判定された送信は、送信者には成功したように見せたうえで「spam」として保存されます（通知メール・自動返信は送りません）。
設定を変えた後は `python manage.py cleanup-spam --all` で既存データを再判定できます。

## 添付ファイル

| 設定名 | 既定値 | 説明 |
| --- | --- | --- |
| `UPLOAD_DIR` | `<FormRelay>/uploads` | 添付ファイルの保存先 |
| `MAX_UPLOAD_SIZE` | `10485760`（10MB） | 1 ファイルの上限（バイト）。超えたファイルは保存しない |
| `MAX_REQUEST_SIZE` | `26214400`（25MB） | 1 回の送信全体の上限（バイト）。超えると `413` |
| `MAX_FILES_PER_SUBMISSION` | `5` | 1 回の送信で保存するファイル数の上限 |
| `ALLOWED_EXTENSIONS` | `.pdf .jpg .jpeg .png .gif .zip .txt .doc .docx .xls .xlsx .csv` | 保存を許可する拡張子（ドット付き。環境変数ではカンマ区切り） |

添付ファイルはランダムな名前で保存され、管理画面にログインした人だけがダウンロードできます。

## データ・ログ・バックアップ

| 設定名 | 既定値 | 説明 |
| --- | --- | --- |
| `DATA_DIR` | `<FormRelay>/data` | DB・ログ・秘密鍵・バックアップの保存先。**公開フォルダの外に置くことを推奨** |
| `DATABASE_PATH` | `DATA_DIR/formrelay.db` | SQLite のファイル |
| `SQLITE_JOURNAL_MODE` | `wal` | SQLite のジャーナルモード。NFS などのネットワークドライブ上では `delete` にする |
| `LOG_FILE` | `DATA_DIR/app.log` | ログファイル。空文字にするとファイルに出さない（標準エラーのみ） |
| `LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `BACKUP_INTERVAL_HOURS` | `24` | 起動時（CGI ではリクエスト時）に、前回からこの時間が経っていれば DB をバックアップする |
| `BACKUP_KEEP` | `5` | 残すバックアップの数（`DATA_DIR/backups/`） |
| `TRASH_RETENTION_DAYS` | `30` | ゴミ箱に入れてからこの日数で自動的に完全削除（`0` で削除しない） |
| `SPAM_RETENTION_DAYS` | `90` | スパムを受信からこの日数で自動的に完全削除（`0` で削除しない） |
| `RETENTION_DAYS` | `0` | すべての送信を受信からこの日数で自動的に完全削除（`0` は無期限） |

`DATA_DIR` だけを変えれば、DB・ログも一緒にそのフォルダへ移ります。

## 画面・その他

| 設定名 | 既定値 | 説明 |
| --- | --- | --- |
| `PER_PAGE` | `20` | 送信一覧の 1 ページの件数（画面で 20 / 50 / 100 に変更可） |
| `URL_PREFIX` | `auto` | 管理画面のリンクの先頭に付けるパス。サブフォルダに置いて自動判定がうまくいかない場合に `'/forms'` のように指定 |
| `CSV_EXPORT_LIMIT` | `10000` | CSV 出力の最大件数（新しいものから） |
| `DEBUG` | `False` | Bottle のデバッグモード。**本番では必ず False**（エラー画面に内部情報が出るため） |
| `MAIL_BACKEND` | `smtp` | 現在は `smtp` のみ |

## 起動時の環境変数（`python main.py` のみ）

| 変数 | 既定値 | 説明 |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | 待ち受けるアドレス。他の PC からアクセスさせる場合は `0.0.0.0` |
| `PORT` | `8080` | ポート番号 |
