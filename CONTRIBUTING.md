# 開発への参加

不具合の報告・機能の提案・プルリクエストを歓迎します。

## Issue

- 不具合の報告には、FormRelay のバージョン、Python のバージョン、動かしている環境（CGI / gunicorn / Docker）、再現手順、`data/app.log` の該当部分を書いてください。
- **セキュリティに関する問題は Issue に書かず**、[SECURITY.md](SECURITY.md) の方法で連絡してください。

## 開発環境

```bash
git clone https://github.com/monou-jp/FormRelay-OSS.git
cd FormRelay-OSS
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

python manage.py create-user admin --role admin
python manage.py seed-demo
python main.py
```

テスト用のメールは Mailpit（`docker run -p 1025:1025 -p 8025:8025 axllent/mailpit`）で受け取ると便利です。

## テスト

```bash
python -m pytest                       # すべて
python -m pytest tests/test_api.py     # ファイルを指定
```

- `tests/test_selenium.py` は selenium と Chrome がある場合だけ実行されます。
- テストはメモリ上の DB（または一時フォルダの DB）を使うので、`data/` のデータには影響しません。
- 機能の追加・不具合の修正には、できるだけテストを付けてください。

## プルリクエスト

1. `main` から作業用のブランチを作る
2. 変更とテストを追加し、`python -m pytest` がすべて通ることを確認する
3. 利用者に影響する変更は `CHANGELOG.md` の先頭と、必要に応じて `docs/` を更新する
4. DB のカラムを追加した場合は `app/migrations.py` の `MIGRATIONS` にも追加する（既存の DB を自動で更新するため）

## コードの方針

- 実行に必要なライブラリは最小限に保ちます（共用サーバーの CGI でも動かすため）。新しい依存を追加する場合は Issue で相談してください。
- CGI では標準出力がそのまま HTTP 応答になるため、アプリのコードでは `print` を使わず `logging` を使ってください（`manage.py` は例外）。
- 送信内容は信用できないデータとして扱い、表示・メール・ログに出すときは必ずエスケープまたは除去してください。
- 管理画面には Content-Security-Policy をかけているため、テンプレートに `<script>`・`<style>`・`style="..."`・`onclick` などのインライン記述は使えません。スタイルは `app/static/css/app.css`、動きは `app/static/js/app.js` に書いてください（`tests/test_ui.py` で確認しています）。
- 外部の CDN は使わないでください（オフラインの環境や CSP のため）。
- コメント・ドキュメントは日本語で書いています。

## ライセンス

コントリビューションは [AGPL-3.0](LICENSE) のもとで公開されることに同意したものとみなします。
