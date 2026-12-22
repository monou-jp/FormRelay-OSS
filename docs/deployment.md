# 本番環境への設置

FormRelay は次の 3 通りで設置できます。

- [A. 共用レンタルサーバー（CGI）](#a-共用レンタルサーバーcgi) — Xserver・ロリポップ・さくらのレンタルサーバなど
- [B. VPS（gunicorn + nginx）](#b-vpsgunicorn--nginx)
- [C. Docker](#c-docker)

どの方法でも、設置後に [公開前のチェックリスト](#公開前のチェックリスト) を確認してください。

> **設置場所について:** `https://forms.example.com/` のようなサブドメインのほか、
> `https://example.com/forms/` のようなサブフォルダにも設置できます（[サブフォルダに設置する場合](#サブフォルダに設置する場合)）。
> Cookie を既存のサイトと分けられるので、サブドメインのほうがおすすめです。

---

## A. 共用レンタルサーバー（CGI）

Python 3.7 以上が使えるレンタルサーバーで、CGI として動かす方法です（サーバーで選べる場合は新しいバージョンを使ってください）。

### 1. サブドメインを作る

サーバーの管理画面で `forms.example.com` などのサブドメインを作り、SSL（無料 SSL など）を有効にします。
ドキュメントルートは例として `~/example.com/public_html/forms/` とします。

### 2. ライブラリをインストールする

SSH でログインし、ユーザー領域にライブラリを入れます。

```bash
python3 --version          # 3.7 以上か確認
python3 -m pip install --user -r requirements.txt
```

> pip が無い場合は `python3 -m ensurepip --user` を先に実行してください。

### 3. ファイルを置く

ドキュメントルートにリポジトリの中身を置きます。

```bash
cd ~/example.com/public_html/forms
git clone https://github.com/monou-jp/FormRelay-OSS.git .
cp deploy/apache-cgi.htaccess .htaccess
chmod 755 index.py
```

`index.py` の 1 行目（`#!/usr/bin/env python3`）は、`which python3` の結果に合わせて書き換えてください。

> `.htaccess` の `Options -Indexes` や `AddHandler` が許可されていないサーバーでは 500 エラーになります。
> その場合は該当行を削除してください。

> 拡張子が `.cgi` のファイルしか CGI として動かせないサーバーでは、`cp index.py index.cgi && chmod 755 index.cgi` とし、
> `.htaccess` の `index.py` を 3 か所とも `index.cgi` に書き換えてください。

### 4. データの置き場所を公開フォルダの外にする（推奨）

DB や添付ファイルは個人情報を含むため、Web から見えない場所に置きます。

```bash
mkdir -p ~/formrelay-data
cp config_local.example.py config_local.py
```

`config_local.py` を編集します。

```python
DATA_DIR = '/home/ユーザー名/formrelay-data'
UPLOAD_DIR = '/home/ユーザー名/formrelay-data/uploads'
BASE_URL = 'https://forms.example.com'
# SMTP の設定（docs/configuration.md 参照）
```

> 公開フォルダ内に置いたままでも、FormRelay は `data/`・`uploads/` に `.htaccess`（アクセス拒否）を自動で置き、
> 同梱の `.htaccess` もこれらへのアクセスを拒否します。ただし Apache 以外では効かないため、外に置くのが確実です。

### 5. 管理者を作って動作確認

```bash
python3 manage.py create-user admin --role admin
python3 manage.py test-mail you@example.com
```

ブラウザで `https://forms.example.com/` を開き、ログインできれば完了です。

### サブフォルダに設置する場合

`~/example.com/public_html/forms/` に置いて `https://example.com/forms/` で使う場合も、手順は同じです。

- `config_local.py` の `BASE_URL` はサブフォルダまで含めて `https://example.com/forms` にします（通知メールのリンクと埋め込みコードに使われます）。
- 管理画面のリンクは、設置場所を自動で判定して `/forms/...` になります。うまくいかない場合は `URL_PREFIX = '/forms'` を指定してください。
- gunicorn などをリバースプロキシのサブパスで動かす場合も、`URL_PREFIX` を指定してください。

### CGI での注意

- CGI はリクエストのたびにプログラムを起動するため、1 件あたり 0.5〜1 秒程度かかります。問い合わせフォーム程度の量なら問題ありません。
- `index.py` と同じフォルダに `dev.flag` を置くと、CGI ではなく開発用サーバーとして起動します（通常は置かないでください）。
- エラーで画面が出ない場合は、サーバーのエラーログと `DATA_DIR/app.log` を確認してください。

---

## B. VPS（gunicorn + nginx）

Ubuntu の例です。

```bash
sudo useradd --system --home /opt/formrelay formrelay
sudo git clone https://github.com/monou-jp/FormRelay-OSS.git /opt/formrelay
cd /opt/formrelay
sudo python3 -m venv .venv
sudo .venv/bin/pip install -r requirements.txt gunicorn

sudo mkdir -p /var/lib/formrelay
sudo chown formrelay: /var/lib/formrelay
sudo cp config_local.example.py config_local.py   # 編集して BASE_URL・SMTP などを設定
sudo chown root:formrelay config_local.py && sudo chmod 640 config_local.py
```

`config_local.py` には次も追加します。

```python
TRUST_PROXY_HEADERS = True   # nginx の後ろで動かすため
PROXY_COUNT = 1
```

管理者を作成し、systemd に登録します。

```bash
sudo -u formrelay FORMRELAY_DATA_DIR=/var/lib/formrelay .venv/bin/python manage.py create-user admin --role admin
sudo cp deploy/formrelay.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now formrelay
```

nginx の設定例は [`deploy/nginx.conf`](../deploy/nginx.conf) にあります。

```bash
sudo cp deploy/nginx.conf /etc/nginx/sites-available/formrelay   # server_name と証明書のパスを編集
sudo ln -s /etc/nginx/sites-available/formrelay /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

> gunicorn は必ず `--preload` を付けて起動してください（起動時の DB 初期化を 1 回だけ行うため）。

---

## C. Docker

```bash
docker build -t formrelay .
docker run -d --name formrelay -p 8080:8080 \
  -v formrelay-data:/data \
  -e FORMRELAY_BASE_URL=https://forms.example.com \
  -e FORMRELAY_SMTP_SERVER=smtp.example.com \
  -e FORMRELAY_SMTP_PORT=587 \
  -e FORMRELAY_SMTP_USE_TLS=true \
  -e FORMRELAY_SMTP_USER=noreply@example.com \
  -e FORMRELAY_SMTP_PASSWORD=... \
  -e FORMRELAY_FROM_EMAIL=noreply@example.com \
  formrelay

docker exec -it formrelay python manage.py create-user admin --role admin
```

- DB・添付ファイル・ログはすべて `/data` ボリュームに保存されます。
- HTTPS はコンテナの前段のリバースプロキシ（nginx・Caddy・Traefik など）で終端し、
  `FORMRELAY_TRUST_PROXY_HEADERS=true` を設定してください。
- `docker-compose.yml` はお試し用（Mailpit 付き）です。

---

## 公開前のチェックリスト

- [ ] HTTPS で公開し、`BASE_URL` を `https://` で設定した
- [ ] 初期パスワードを変更し、`data/initial_admin_password.txt` を削除した
- [ ] `DEBUG = False` のまま
- [ ] `DATA_DIR`・`UPLOAD_DIR` が Web から見えない（ブラウザで `https://forms.example.com/data/app.log` などが開けないことを確認）
- [ ] 各フォームの「送信を許可するサイト」を `*` ではなく自分のドメインにした
- [ ] `python manage.py test-mail` でメールが届いた
- [ ] リバースプロキシの後ろなら `TRUST_PROXY_HEADERS = True`、直接公開なら `False`
- [ ] 自動返信を使う場合は reCAPTCHA を有効にした
- [ ] バックアップ（`DATA_DIR/backups/`）を別の場所にもコピーする仕組みを用意した

---

## 運用

### データの保存期間（自動削除）

次のデータは、1 日 1 回自動で完全に削除されます（添付ファイル・履歴を含む）。cron は不要で、リクエストのついでに実行されます。

| 設定 | 既定値 | 対象 |
| --- | --- | --- |
| `TRASH_RETENTION_DAYS` | `30` | ゴミ箱に入れてから 30 日たった送信 |
| `SPAM_RETENTION_DAYS` | `90` | 受信から 90 日たったスパム |
| `RETENTION_DAYS` | `0`（無期限） | 受信から指定日数たったすべての送信 |

`0` にするとその自動削除は行いません。すぐに実行したい場合は `python manage.py retention` を実行します。

### 定期メンテナンス（cron）

自動削除とは別に、条件を指定してまとめて完全削除する例です（削除前に自動でバックアップを取ります）。

```cron
# 毎日 4:00 に、削除済み・スパム・1年以上前の送信を完全削除
0 4 * * * cd /opt/formrelay && .venv/bin/python manage.py purge --deleted --spam --older-than 365 --yes >> /var/lib/formrelay/purge.log 2>&1
```

`--deleted`・`--spam`・`--older-than` は「どれかに当てはまれば削除」です。まず `--dry-run` で件数を確認してください。

### バックアップと復元

- DB は起動時（CGI ではリクエスト時）に `BACKUP_INTERVAL_HOURS` ごとに `DATA_DIR/backups/` へ自動でバックアップされます。
- 手動でバックアップする場合: `python manage.py backup`
- 復元する場合は、FormRelay を停止して `formrelay.db` をバックアップファイルで置き換えます。

```bash
sudo systemctl stop formrelay
cp /var/lib/formrelay/backups/formrelay_20260101_040000_000000.db.bak /var/lib/formrelay/formrelay.db
sudo systemctl start formrelay
```

添付ファイル（`UPLOAD_DIR`）は自動バックアップの対象外です。必要に応じて別途コピーしてください。

### アップデート

```bash
cd /opt/formrelay
python manage.py backup
git pull
.venv/bin/pip install -r requirements.txt
python manage.py migrate      # 起動時にも自動で実行されます
sudo systemctl restart formrelay
```

変更内容は [CHANGELOG.md](../CHANGELOG.md) を確認してください。

### 管理コマンド一覧

| コマンド | 内容 |
| --- | --- |
| `python manage.py init` | DB の作成・更新 |
| `python manage.py create-user NAME [--role admin]` | ユーザー作成 |
| `python manage.py reset-password NAME` | パスワード再設定（アカウントの有効化・ログインロック解除も行う） |
| `python manage.py list-users` | ユーザー一覧 |
| `python manage.py test-mail TO` | テストメール送信 |
| `python manage.py backup` | 今すぐバックアップ |
| `python manage.py migrate` | DB のマイグレーション |
| `python manage.py cleanup-spam [--all]` | 既存データのスパム再判定 |
| `python manage.py purge [--deleted] [--spam] [--older-than DAYS] [--dry-run] [--yes]` | 完全削除 |
| `python manage.py retention` | 保存期間を過ぎたデータを今すぐ削除 |
| `python manage.py seed-demo` | デモデータ投入（本番では使わない） |

パスワードをスクリプトから渡す場合は `--password-stdin` を付けて標準入力から渡せます。
