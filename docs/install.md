# インストール

FormRelay は Python 3.7 以上で動きます。使うライブラリは Bottle・Peewee・Jinja2・itsdangerous の4つだけで、DB は SQLite（ファイル1つ）です。

- [ローカルで試す](#ローカルで試す)
- [VPS など（WSGI）で動かす](#vps-など-wsgi-で動かす)
- 共用サーバー（CGI）は [deploy-shared-hosting.md](deploy-shared-hosting.md) を見てください

## ローカルで試す

```bash
git clone https://github.com/monou-jp/FormRelay-OSS.git
cd FormRelay-OSS
python3 -m venv venv
source venv/bin/activate        # Windows (PowerShell): venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

`http://127.0.0.1:8080` で管理画面が開きます。待ち受けるアドレスとポートは環境変数 `HOST` / `PORT` で変えられます。

### 初回ログイン

初回起動時に管理者 `admin` が作られ、ランダムなパスワードが `data/initial_admin_password.txt` に保存されます。

1. そのパスワードで `admin` としてログインします
2. パスワード変更画面が出るので、新しいパスワード（8文字以上）を設定します
3. `data/initial_admin_password.txt` を削除します

パスワードを自分で決めたい場合は、初回起動の前に `config_local.py` に `INITIAL_ADMIN_PASSWORD = '...'` を書いておきます（この場合も初回ログイン時に変更を求められます）。

### 動作確認

1. 管理画面の「Forms」→「New Form」で、Form ID `contact-form`、通知先メールを入れて保存します
   （`python scripts/seed_demo_data.py` を実行すると、デモ用のフォームと送信データがまとめて入ります）
2. `examples/contact_form.html` をブラウザで開き、送信します
3. 管理画面の「Submissions」に届いていれば成功です

メール送信も確かめたい場合は、開発用の SMTP サーバーを立てて `python manage.py test-mail you@example.com` を実行します。

```bash
pip install aiosmtpd
python -m aiosmtpd -n -l localhost:1025   # 届いたメールがこのターミナルに表示される
```

## VPS など（WSGI）で動かす

`wsgi.py` が WSGI アプリ（`application`）を公開しています。ここでは gunicorn と nginx の例を示します。

```bash
sudo mkdir -p /opt/formrelay && sudo chown $USER /opt/formrelay
git clone https://github.com/monou-jp/FormRelay-OSS.git /opt/formrelay
cd /opt/formrelay
python3 -m venv venv
venv/bin/pip install -r requirements.txt gunicorn
cp config_local.example.py config_local.py   # BASE_URL・SMTP_* などを書き換える
venv/bin/python manage.py init               # DB 作成と初期管理者の作成
```

`config_local.py` には少なくとも次を書きます。nginx の後ろで動かすので `TRUST_PROXY_HEADERS = True` にします。

```python
BASE_URL = 'https://forms.example.com'
TRUST_PROXY_HEADERS = True
SMTP_SERVER = 'smtp.example.com'
SMTP_PORT = 587
SMTP_USE_TLS = True
SMTP_USER = 'noreply@example.com'
SMTP_PASSWORD = '...'
FROM_EMAIL = 'noreply@example.com'
```

### systemd

`/etc/systemd/system/formrelay.service`:

```ini
[Unit]
Description=FormRelay
After=network.target

[Service]
User=www-data
WorkingDirectory=/opt/formrelay
ExecStart=/opt/formrelay/venv/bin/gunicorn -w 2 -b 127.0.0.1:8080 wsgi:application
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```bash
sudo chown -R www-data /opt/formrelay/data   # data/ を作ったユーザーと揃える
sudo systemctl enable --now formrelay
```

SQLite を使うため、ワーカー数（`-w`）は 2〜4 程度にしてください。

### nginx

```nginx
server {
    listen 443 ssl;
    server_name forms.example.com;
    # ssl_certificate ... （Let's Encrypt など）

    client_max_body_size 25m;   # config.MAX_REQUEST_SIZE と合わせる

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

`data/` と `uploads/` は nginx から直接配信しないでください（上の設定ならすべてアプリを通ります）。

## 次に読むもの

- [設定項目](configuration.md)
- [フォームの組み込み方](form-integration.md)
- [運用（バックアップ・更新）](operations.md)
