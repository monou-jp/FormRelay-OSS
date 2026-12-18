# フォームの組み込み方（API）

## 送信先

次のどれに送っても同じです。

| URL | form_id の指定 |
|---|---|
| `POST /api/form` | `form_id` 項目（hidden）またはクエリ `?form_id=...` |
| `POST /form/<form_id>` | URL に含める |
| `POST /f/<form_id>` | URL に含める（短縮形） |

FormRelay を `https://example.com/formrelay/` に置いた場合は `https://example.com/formrelay/api/form` です。

## 送れる形式

- `application/x-www-form-urlencoded`（通常のフォーム）
- `multipart/form-data`（添付ファイルあり）
- `application/json`（`{"form_id": "contact", "name": "..."}` のような JSON オブジェクト）

項目名は自由で、送られた項目はすべて保存されます。同じ名前の項目（チェックボックスなど、`topics[]` 形式も可）は `A, B` のようにまとめて保存します。

## 特別な項目

| 項目 | 説明 |
|---|---|
| `form_id` | 必須（URL で指定する場合は不要） |
| `_next` | 送信後に移動するページ。**フォームの Allowed Domains、送信元のサイト、完了ページと同じホストの URL だけ** 使えます（それ以外は無視） |
| `_honeypot` | スパム対策の隠し項目。値が入っていたらスパムとして扱います |
| `g-recaptcha-response` | reCAPTCHA を有効にした場合のトークン |
| `email`（または `Email`・`mail`・`メールアドレス`） | 送信者のアドレス。通知メールの返信先と、自動返信の宛先に使います |

`_` で始まる項目は保存されません。

## 応答

### 通常のフォーム送信

- 成功: `_next`、なければフォーム設定の完了ページへ 303 で移動。どちらもなければ JSON を返します
- エラー: フォーム設定のエラーページ（Cancel URL）があれば `?error=メッセージ` を付けて移動。なければ JSON

### fetch / Ajax

`Accept: application/json`、`X-Requested-With: XMLHttpRequest`、または JSON ボディで送ると、移動せずに JSON を返します。

```json
{"status": "success", "message": "Submission received"}
```

```json
{"error": "Field 'email' is required"}
```

| ステータス | 意味 |
|---|---|
| 200 | 受付完了（スパム判定された場合も 200 を返します） |
| 400 | 入力エラー、`form_id` がない、JSON が壊れている、reCAPTCHA の失敗 |
| 403 | 許可されていないドメインからの送信、ブラックリストの IP |
| 404 | フォームが存在しないか停止中 |
| 413 | 送信サイズが大きすぎる |
| 429 | 送信回数の制限を超えた |

例は `examples/ajax_form.html` を見てください。

## 例: 通常のフォーム

```html
<form action="https://forms.example.com/api/form" method="POST" enctype="multipart/form-data">
  <input type="hidden" name="form_id" value="contact">
  <input type="hidden" name="_next" value="https://www.example.com/thanks.html">
  <input type="text" name="_honeypot" style="display:none" tabindex="-1" autocomplete="off">

  <input type="text" name="name" required>
  <input type="email" name="email" required>
  <label><input type="checkbox" name="topics[]" value="見積もり"> 見積もり</label>
  <label><input type="checkbox" name="topics[]" value="資料請求"> 資料請求</label>
  <textarea name="message" required></textarea>
  <input type="file" name="attachment">
  <button type="submit">送信</button>
</form>
```

## 例: JSON で送る

```bash
curl -X POST https://forms.example.com/api/form \
  -H 'Content-Type: application/json' \
  -H 'Origin: https://www.example.com' \
  -d '{"form_id": "contact", "name": "山田", "email": "yamada@example.com", "message": "テスト"}'
```

## Allowed Domains について

ブラウザが付ける `Origin`（なければ `Referer`）ヘッダーで送信元のサイトを確認します。`*` にするとどのサイトからでも送れるため、本番では送信元のドメインを指定してください。なお、このチェックはブラウザ以外（curl など）からの送信を完全には防げません。スパム対策（ハニーポット・送信回数の制限・reCAPTCHA）も併用してください。
