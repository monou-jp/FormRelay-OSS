# FormRelay

[![tests](https://github.com/monou-jp/FormRelay-OSS/actions/workflows/tests.yml/badge.svg)](https://github.com/monou-jp/FormRelay-OSS/actions/workflows/tests.yml)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](LICENSE)

複数の Web サイトのお問い合わせフォームを 1 か所で受け付け、メールで通知し、管理画面で対応状況まで管理できるセルフホスト型のフォームサーバーです。

静的サイトや複数ドメインのサイトでも、フォームの `action` を FormRelay に向けるだけで使えます。
Python と SQLite だけで動くので、共用レンタルサーバー（CGI）・VPS・Docker のどこにでも設置できます。

- 製品サイト: <https://monou-jp.github.io/FormRelay-OSS/>
- ドキュメント: [docs/](docs/)

![受信一覧の画面](docs/images/submissions.png)

## 主な機能

**フォーム受信**
- 通常の HTML フォーム・`fetch`（JSON / FormData）のどちらでも送信可能。日本語の項目名にも対応
- フォームごとの入力チェック（必須・メール形式・最大文字数）
- 送信後のリダイレクト（`_next`・完了ページ URL）。指定が無ければ完了ページを表示
- 添付ファイル（拡張子・サイズ・個数の制限つき）

**通知**
- SMTP でのメール通知（HTML + テキスト、添付ファイル付き、Reply-To に送信者のアドレス）
- フォームごとの通知先・件名・本文テンプレート
- 送信者への自動返信メール
- 失敗したメールの記録と再送

**スパム・攻撃対策**
- Honeypot、reCAPTCHA v2、IP ごとのレート制限、IP ブラックリスト、User-Agent チェック
- 内容によるスパム判定（日本語必須、URL の数、NG ワード）
- 送信元ドメインの制限（Origin / Referer）、オープンリダイレクト対策

**管理画面（CRM）**
- 日本語の管理画面。スマートフォン・ダークモードに対応し、外部の CDN に頼らず動作
- ダッシュボード（未対応の件数・直近 14 日のグラフ・フォーム別の件数）
- 受信一覧: ステータス別のタブ、全文検索、本文のプレビュー、一括操作、ゴミ箱（復元・完全削除）、CSV 出力（Excel 対応）
- 受信の詳細: ワンクリック返信、対応状況とメモ、対応履歴、メールの送信記録と再送
- フォーム設定: 埋め込みコードのコピー、入力チェック・自動返信を画面で設定
- ユーザー管理（管理者 / 一般の 2 権限）

**運用**
- 管理コマンド（ユーザー作成・パスワード再設定・テストメール・バックアップ・データの完全削除など）
- DB の自動バックアップ、起動時の自動マイグレーション
- 保存期間を過ぎたデータの自動削除（ゴミ箱 30 日・スパム 90 日など。cron 不要）
- サブドメイン・サブフォルダのどちらにも設置可能
- ヘルスチェック用エンドポイント `/healthz`

## クイックスタート

Python 3.7 以上が必要です（3.10 以上を推奨）。

```bash
git clone https://github.com/monou-jp/FormRelay-OSS.git
cd FormRelay-OSS
pip install -r requirements.txt

python manage.py create-user admin --role admin   # 管理者を作成（パスワードを入力）
python manage.py seed-demo                        # デモ用のフォームとデータ（任意）
python main.py                                    # http://localhost:8080
```

ブラウザで <http://localhost:8080> を開いてログインし、`examples/contact_form.html` から送信してみてください。

Docker の場合（テスト用メールサーバー Mailpit 付き）:

```bash
docker compose up --build
# 管理画面 http://localhost:8080  （admin / change-me-please）
# 届いたメール http://localhost:8025
```

詳しい手順は **[クイックスタート](docs/getting-started.md)** を参照してください。

## 画面

| ダッシュボード | 受信の詳細 |
| --- | --- |
| ![ダッシュボード](docs/images/dashboard.png) | ![受信の詳細](docs/images/submission-detail.png) |
| **フォームの設定（埋め込みコード）** | **ダークモード** |
| ![フォームの設定](docs/images/form-settings.png) | ![ダークモード](docs/images/submissions-dark.png) |

画面ごとの説明は [管理画面の使い方](docs/admin-guide.md) を参照してください。

## フォームへの組み込み

```html
<form action="https://forms.example.com/f/contact-form" method="POST">
  <!-- スパム対策（人には見えない項目） -->
  <input type="text" name="_honeypot" style="display:none" tabindex="-1" autocomplete="off">
  <!-- 送信後に移動するページ（任意） -->
  <input type="hidden" name="_next" value="https://www.example.com/thanks.html">

  <input type="text" name="name" required>
  <input type="email" name="email" required>
  <textarea name="message"></textarea>
  <button type="submit">送信</button>
</form>
```

## ドキュメント

| ドキュメント | 内容 |
| --- | --- |
| [クイックスタート](docs/getting-started.md) | 手元で動かして試すまで |
| [フォーム送信 API](docs/api.md) | エンドポイント・特別な項目・応答・テンプレート・自動返信 |
| [設定リファレンス](docs/configuration.md) | `config_local.py` / 環境変数で変えられる設定の一覧 |
| [本番環境への設置](docs/deployment.md) | 共用サーバー（CGI）・VPS・Docker、公開前チェックリスト、バックアップ、アップデート |
| [管理画面の使い方](docs/admin-guide.md) | 権限・送信データの管理・フォーム設定 |
| [セキュリティポリシー](SECURITY.md) | 脆弱性の報告方法・セキュリティ設計 |
| [変更履歴](CHANGELOG.md) | バージョンごとの変更点 |
| [開発への参加](CONTRIBUTING.md) | 開発環境・テストの実行方法 |

## ディレクトリ構成

```
FormRelay/
├── main.py                 アプリ本体（python main.py で開発用サーバー起動）
├── wsgi.py                 WSGI エントリーポイント（gunicorn など）
├── index.py                CGI エントリーポイント（共用サーバー）
├── manage.py               管理コマンド
├── config.py               設定の既定値（編集しない）
├── config_local.example.py ローカル設定の例 → config_local.py にコピーして使う
├── app/
│   ├── models/             DB モデル（Peewee）
│   ├── routes/             フォーム受信 API・管理画面
│   ├── templates/          管理画面の HTML（Jinja2）
│   ├── static/             管理画面の CSS・JavaScript（外部 CDN 不要）
│   ├── utils/              認証・メール・スパム対策・バックアップなど
│   ├── migrations.py       DB マイグレーション
│   ├── maintenance.py      スパム再判定・データの完全削除
│   └── demo.py             デモデータ
├── deploy/                 Apache(CGI)・nginx・systemd の設定例
├── docs/                   ドキュメント・製品サイト（GitHub Pages）
├── examples/               フォームのサンプル
├── tests/                  テスト
├── Dockerfile / docker-compose.yml
└── data/, uploads/         実行時に作られる（DB・ログ・添付ファイル。Git 管理外）
```

## テスト

```bash
pip install -r requirements-dev.txt
python -m pytest
```

Selenium の E2E テストは selenium と Chrome がある場合だけ実行され、無ければスキップされます。

## 技術スタック

Python 3.7+ / [Bottle](https://bottlepy.org/) / [Peewee](https://docs.peewee-orm.com/) + SQLite / [Jinja2](https://jinja.palletsprojects.com/) / [itsdangerous](https://itsdangerous.palletsprojects.com/) / 管理画面は素の CSS・JavaScript（フレームワーク・CDN なし）。アイコンは [Feather Icons](https://feathericons.com/)（MIT）をもとにしています

## ライセンス

[GNU Affero General Public License v3.0](LICENSE)

FormRelay を改変してネットワーク越しにサービスとして提供する場合は、利用者に改変後のソースコードを公開する必要があります。

## 作者

[門王 (monou.jp)](https://monou.jp) — 導入支援・カスタマイズのご相談も受け付けています。
