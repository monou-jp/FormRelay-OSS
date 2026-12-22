# クイックスタート

FormRelay を手元の PC で動かし、サンプルフォームから送信して管理画面で確認するまでの手順です。
所要時間は 10 分ほどです。本番サーバーへの設置は [deployment.md](deployment.md) を参照してください。

- [方法 A: Python で動かす](#方法-a-python-で動かす)
- [方法 B: Docker で動かす](#方法-b-docker-で動かす)
- [最初のフォームを作って送信する](#最初のフォームを作って送信する)
- [うまくいかないとき](#うまくいかないとき)

---

## 方法 A: Python で動かす

### 1. 必要なもの

- Python 3.10 以上（`python --version` で確認）
- Git（ZIP でダウンロードする場合は不要）

### 2. ダウンロードとインストール

```bash
git clone https://github.com/monou-jp/FormRelay-OSS.git
cd FormRelay-OSS

# 仮想環境を作る（推奨）
python -m venv .venv
# macOS / Linux
source .venv/bin/activate
# Windows (PowerShell)
.venv\Scripts\Activate.ps1

pip install -r requirements.txt
```

### 3. 管理者ユーザーを作る

```bash
python manage.py create-user admin --role admin
```

パスワードを 2 回入力します（8 文字以上）。

> `create-user` を使わずに起動した場合は、管理者 `admin` がランダムなパスワードで自動作成され、
> パスワードは `data/initial_admin_password.txt` に保存されます。
> ログイン後にパスワード変更を求められるので、変更したらこのファイルは削除してください。

### 4. 通知メールの受け口を用意する（任意）

既定の設定では、通知メールを `localhost:1025` の SMTP サーバーに送ります。
手元で届いたメールを確認したい場合は、テスト用 SMTP サーバーの [Mailpit](https://mailpit.axllent.org/) を使うと便利です。

```bash
# Docker がある場合
docker run -d --name mailpit -p 1025:1025 -p 8025:8025 axllent/mailpit
# → http://localhost:8025 で届いたメールを見られます
```

メールサーバーが無くてもフォームの受信と管理画面は動きます（メール送信は失敗としてログに残り、あとから再送できます）。

### 5. 起動

```bash
python main.py
```

ブラウザで <http://localhost:8080> を開き、作成したユーザーでログインします。

デモ用のフォームと送信データを入れて画面を確認したい場合は、次のコマンドを実行してください。

```bash
python manage.py seed-demo
```

---

## 方法 B: Docker で動かす

Docker と Docker Compose が入っていれば、次のコマンドだけで FormRelay とテスト用メールサーバー（Mailpit）が起動します。

```bash
git clone https://github.com/monou-jp/FormRelay-OSS.git
cd FormRelay-OSS
docker compose up --build
```

| URL | 内容 |
| --- | --- |
| <http://localhost:8080> | FormRelay 管理画面（ユーザー名 `admin` / パスワード `change-me-please`） |
| <http://localhost:8025> | Mailpit（FormRelay が送ったメールを確認できる） |

初回ログイン時にパスワードの変更を求められます。
デモデータを入れる場合は `docker compose exec formrelay python manage.py seed-demo` を実行してください。

> `docker-compose.yml` はお試し用です。本番で使う場合は `FORMRELAY_INITIAL_ADMIN_PASSWORD` を削除し、
> SMTP 設定を実際のメールサーバーに変更してください。

---

## 最初のフォームを作って送信する

### 1. 管理画面でフォームを登録する

1. 左メニューの **Form Settings** → **Add New Form**
2. 次のように入力して **Save Configuration**

| 項目 | 入力例 | 説明 |
| --- | --- | --- |
| Form ID | `contact-form` | 送信時に指定する ID（英数字・`-`・`_`） |
| Display Name | `お問い合わせ` | 管理画面での表示名 |
| Notification Emails | `you@example.com` | 通知メールの宛先（カンマ区切りで複数可） |
| Allowed Domains | `*` | 送信を許可するサイト。本番では自分のドメインを指定 |

`python manage.py seed-demo` を実行済みなら `contact-form` は作成済みです。

### 2. サンプルフォームから送信する

`examples/contact_form.html` をブラウザで直接開き（ファイルをダブルクリック）、入力して送信します。

- 送信後に「送信が完了しました」と表示されれば成功です。
- 管理画面の **Submissions** に送信内容が表示されます。
- Mailpit を起動していれば、<http://localhost:8025> に通知メールが届いています。

ページ遷移せずに JavaScript で送信する例は `examples/ajax_form.html` にあります。

### 3. 自分のサイトに組み込む

既存のフォームの `action` を FormRelay に向け、`form_id` を追加するだけです。

```html
<form action="https://forms.example.com/f/contact-form" method="POST">
  <input type="text" name="_honeypot" style="display:none" tabindex="-1" autocomplete="off">
  <input type="hidden" name="_next" value="https://www.example.com/thanks.html">

  <input type="text" name="name" required>
  <input type="email" name="email" required>
  <textarea name="message"></textarea>
  <button type="submit">送信</button>
</form>
```

項目名（`name` 属性）は自由です。日本語の項目名も使えます。詳しくは [api.md](api.md) を参照してください。

---

## うまくいかないとき

| 症状 | 確認すること |
| --- | --- |
| `Form configuration not found or inactive` | Form ID が一致しているか、フォームが Active になっているか |
| `Domain not allowed` | フォーム設定の Allowed Domains に送信元サイトのドメインが入っているか。`file://` から開いたページで試す場合は `*` にする |
| `Too many requests` | 同じ IP から短時間に送りすぎ。`RATE_LIMIT_SECONDS` / `RATE_LIMIT_COUNT` で調整できる |
| 送信は成功するが管理画面に出ない | 一覧の絞り込みが「Exclude Spam」になっている。スパム判定された送信は「Spam Only」で確認できる |
| 通知メールが届かない | 送信詳細画面の Email Logs にエラーが出ていないか。`python manage.py test-mail you@example.com` で SMTP 設定を確認 |
| ログインできない・パスワードを忘れた | `python manage.py reset-password ユーザー名` で再設定（ログインのロックも解除される） |

ログは `data/app.log` に出力されます。
