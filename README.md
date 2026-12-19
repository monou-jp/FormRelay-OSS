# FormRelay

複数のWebサイトのお問い合わせフォームを、1つの受付窓口でまとめて受け取り、メール通知と管理画面で対応状況を管理できるシステムです。
Python（Bottle + Peewee + SQLite）だけで動き、Xserver などの共用サーバー（CGI）でも、VPS（WSGI）でも使えます。

A lightweight, self-hosted form backend for static sites: receive submissions from multiple domains, get email notifications, and track them in a small admin panel.

- 製品ページ: https://monou-jp.github.io/FormRelay-OSS/
- ライセンス: [GNU AGPL v3](LICENSE)

<!-- スクリーンショット（準備中）: docs/images/dashboard.png, docs/images/submissions.png -->

## できること

- **フォームの受付**: HTML の `<form>` をそのまま送るだけ。fetch/Ajax（JSON で結果を返す）や JSON ボディにも対応
- **複数サイト・複数フォーム**: フォームごとに通知先、許可するドメイン、件名・本文テンプレート、完了ページを設定
- **メール通知**: SMTP（SSL/STARTTLS）で HTML メール。添付ファイル付き、返信先は送信者のアドレス
- **送信者への自動返信**（任意）
- **管理画面**: ダッシュボード、検索・絞り込み、ステータス管理（未対応 / 対応中 / 完了）、対応履歴、メール再送、CSV 出力、ごみ箱
- **スパム対策**: ハニーポット、日本語必須チェック、URL 数・NG ワード、IP ごとの送信回数制限、IP ブラックリスト、reCAPTCHA v2
- **セキュリティ**: CSRF 対策、自動エスケープ、PBKDF2 によるパスワード保存、ログイン試行制限、データフォルダの保護
- **運用**: DB の自動バックアップ、自動マイグレーション、保存期間を過ぎたデータの自動削除、管理コマンド `manage.py`

## すぐに試す（ローカル）

Python 3.7 以上が必要です。

```bash
git clone https://github.com/monou-jp/FormRelay-OSS.git
cd FormRelay-OSS
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt

python scripts/seed_demo_data.py  # 任意: デモ用のフォームと送信データを入れる
python main.py                    # http://127.0.0.1:8080 で起動
```

1. 初回起動時に管理者 `admin` が作られ、パスワードが `data/initial_admin_password.txt` に書き出されます
2. http://127.0.0.1:8080 を開き、`admin` とそのパスワードでログインします（最初にパスワード変更を求められます）
3. ログインできたら `data/initial_admin_password.txt` は削除してください
4. 「Forms」でフォームを作り、`examples/contact_form.html` をブラウザで開いて送信してみます

メールの送信を試すときは、別のターミナルで開発用の SMTP サーバーを起動すると、送られたメールが画面に表示されます（既定の送信先は `localhost:1025`）。

```bash
pip install aiosmtpd
python -m aiosmtpd -n -l localhost:1025
```

## 本番環境に置く

| 環境 | 手順 |
|---|---|
| Xserver・ロリポップなどの共用サーバー（CGI） | [docs/deploy-shared-hosting.md](docs/deploy-shared-hosting.md) |
| VPS など（gunicorn + nginx） | [docs/install.md](docs/install.md#vps-など-wsgi-で動かす) |

どちらの場合も、最低限 `BASE_URL` と `SMTP_*` を `config_local.py` に書いてください（[設定項目](docs/configuration.md)）。

## サイトにフォームを置く

```html
<form action="https://forms.example.com/api/form" method="POST" enctype="multipart/form-data">
  <input type="hidden" name="form_id" value="contact">
  <input type="text" name="_honeypot" style="display:none" tabindex="-1" autocomplete="off">
  <input type="text" name="name" required>
  <input type="email" name="email" required>
  <textarea name="message" required></textarea>
  <button type="submit">送信</button>
</form>
```

送信先・使える項目・Ajax での送り方は [docs/form-integration.md](docs/form-integration.md) にまとめています。

## ドキュメント

- [インストール](docs/install.md)
- [共用サーバー（CGI）への設置](docs/deploy-shared-hosting.md)
- [設定項目](docs/configuration.md)
- [フォームの組み込み方（API）](docs/form-integration.md)
- [運用（管理コマンド・バックアップ・更新）](docs/operations.md)
- [変更履歴](CHANGELOG.md) / [セキュリティ](SECURITY.md)

## フォルダ構成

```
FormRelay-OSS/
├── app/                     アプリ本体
│   ├── models/              DB のテーブル定義
│   ├── routes/              受付 API（api.py）と管理画面（admin.py）
│   ├── templates/           管理画面の HTML
│   ├── utils/               メール・認証・スパム判定・バックアップなど
│   └── migrations.py        既存 DB へのカラム追加
├── deploy/                  共用サーバー用の CGI 入口と .htaccess の例
├── docs/                    ドキュメントと製品ページ（GitHub Pages）
├── examples/                フォームの HTML 例
├── scripts/                 デモデータ投入など補助スクリプト
├── tests/                   テスト
├── config.py                設定の既定値（直接は編集しない）
├── config_local.example.py  設定の例（config_local.py にコピーして使う）
├── main.py                  アプリ本体と開発用サーバー
├── wsgi.py                  WSGI 入口（gunicorn など）
├── index.py                 CGI 入口
├── manage.py                管理コマンド
└── data/                    実行時に作られる（DB・ログ・秘密鍵・バックアップ。Git には入れない）
```

## テスト

```bash
pip install -r requirements-dev.txt
pytest
```

`tests/test_selenium.py`（ブラウザを使うテスト）は selenium と Chrome がある環境でだけ実行されます。

## ライセンス

GNU Affero General Public License v3.0（AGPL-3.0）です。改変したものをネットワーク越しに利用させる場合は、そのソースコードも同じライセンスで公開する必要があります。詳しくは [LICENSE](LICENSE) をご覧ください。

開発: [門王（monou.jp）](https://monou.jp/)
