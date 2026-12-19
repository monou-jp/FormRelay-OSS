# セキュリティについて

## 脆弱性の報告

脆弱性を見つけた場合は、公開の Issue には書かず、GitHub の「Security」タブの「Report a vulnerability」から非公開でお知らせください。
（この機能が使えない場合は、[門王（monou.jp）](https://monou.jp/) のお問い合わせからご連絡ください。）

次の情報があると対応が早くなります。

- 影響するバージョン
- 再現手順
- 想定される影響

## 対応するバージョン

最新のリリースだけを対象に修正します。

## 運用時のおすすめ

- アプリ本体は公開フォルダの外に置く（[docs/deploy-shared-hosting.md](docs/deploy-shared-hosting.md)）
- HTTPS で運用し、`BASE_URL` を `https://` で設定する
- 初期パスワードのファイル（`data/initial_admin_password.txt`）はログイン後すぐ削除する
- Allowed Domains を `*` のままにしない
- `config_local.py` のパーミッションを 600 にする
- 保存期間（`RETENTION_DAYS` など）を決め、不要になった個人情報を残さない
