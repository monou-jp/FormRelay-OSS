# フォーム送信 API

Web サイトのフォームから FormRelay へ送信するための仕様です。

## エンドポイント

次の 3 つは同じ処理です。使いやすいものを選んでください。

| メソッド | パス | form_id の指定 |
| --- | --- | --- |
| `POST` | `/f/<form_id>` | URL に含める（おすすめ） |
| `POST` | `/form/<form_id>` | URL に含める |
| `POST` | `/api/form` | 送信データの `form_id` 項目、またはクエリ `?form_id=` |

`OPTIONS` にも応答するので、別ドメインから `fetch` で送っても CORS のプリフライトが通ります。

## 送信できる形式

| Content-Type | 用途 |
| --- | --- |
| `application/x-www-form-urlencoded` | 通常の HTML フォーム |
| `multipart/form-data` | 添付ファイルを含むフォーム（`enctype="multipart/form-data"`） |
| `application/json` | JavaScript から JSON で送る（添付ファイルは不可） |

- 項目名（`name` 属性）は自由です。日本語も使えます。
- 同じ名前の項目が複数ある場合（チェックボックスなど）は `", "` でつないで 1 つの値になります。`name="items[]"` のような `[]` 付きの名前は `[]` を取り除いて保存します。
- JSON の配列は `", "` でつなぎ、オブジェクトは JSON 文字列として保存します。
- 項目数は 100 まで、1 項目は 20,000 文字までです。

## 特別な項目

| 項目名 | 説明 |
| --- | --- |
| `form_id` | フォームの ID（`/api/form` を使う場合は必須） |
| `_next` | 送信成功後のリダイレクト先 URL。管理画面の Success URL より優先。**許可ドメイン・送信元サイト・Success URL と同じサイトの URL だけ** が使われ、それ以外は無視（オープンリダイレクト対策） |
| `_honeypot` | スパム対策用の隠し項目。値が入っていたらスパムとして扱う |
| `g-recaptcha-response` | reCAPTCHA のトークン（`RECAPTCHA_ENABLED = True` の場合は必須） |

`_` で始まる項目と `form_id`・`g-recaptcha-response` は保存・通知されません。

### Honeypot の書き方

人には見えず、ボットだけが入力してしまう項目を置きます。`display:none` だけでなく、画面外に飛ばす方法もよく使われます。

```html
<div style="position:absolute;left:-10000px" aria-hidden="true">
  <input type="text" name="_honeypot" tabindex="-1" autocomplete="off">
</div>
```

### reCAPTCHA v2 の書き方

`config_local.py` で `RECAPTCHA_ENABLED = True` とキーを設定し、フォームにウィジェットを置きます。
（reCAPTCHA の検証は全フォーム共通です）

```html
<script src="https://www.google.com/recaptcha/api.js" async defer></script>
<form action="https://forms.example.com/f/contact-form" method="POST">
  ...
  <div class="g-recaptcha" data-sitekey="あなたのサイトキー"></div>
  <button type="submit">送信</button>
</form>
```

## 応答

応答の形は、送信のしかたによって変わります。

| 送信のしかた | 成功時 | エラー時 |
| --- | --- | --- |
| HTML フォーム（ブラウザ） | `_next` か Success URL があれば **303 リダイレクト**。無ければ FormRelay の完了ページ | 入力チェック・reCAPTCHA のエラーで Cancel/Error URL があれば `?error=メッセージ` を付けて **303 リダイレクト**。それ以外は FormRelay のエラーページ |
| `Accept: application/json`、`X-Requested-With: XMLHttpRequest`、または JSON で送信 | `200` と JSON | ステータスコードと JSON |

JSON の例:

```json
{"status": "success", "message": "Submission received"}
```

```json
{"error": "Field 'email' is required"}
```

### エラーの一覧

| ステータス | error | 原因 |
| --- | --- | --- |
| 400 | `form_id is required` | form_id が無い |
| 400 | `Invalid JSON body` | JSON が壊れている、またはオブジェクトでない |
| 400 | `Field '...' is required` など | フォームの入力チェック（Validation Rules）に合わない |
| 400 | `reCAPTCHA verification failed` | reCAPTCHA の検証に失敗 |
| 403 | `Domain not allowed` | 送信元サイトが Allowed Domains に無い |
| 403 | `Forbidden IP` | `IP_BLACKLIST` に含まれる |
| 403 | `Bot detected or UA missing` | `UA_CHECK_ENABLED` が有効で、User-Agent がボットらしい |
| 404 | `Form configuration not found or inactive` | form_id が存在しない、または無効 |
| 413 | `Request too large` | `MAX_REQUEST_SIZE` を超えた |
| 429 | `Too many requests` | レート制限を超えた |

スパムと判定された送信は、ボットに気づかれないよう **成功と同じ応答** を返します。

## 送信元ドメインの確認（Allowed Domains）

フォーム設定の Allowed Domains に、送信を受け付けるサイトをカンマ区切りで書きます。

| 書き方 | 意味 |
| --- | --- |
| `*` | どのサイトからでも受け付ける |
| `example.com` | `example.com` だけ（`www.example.com` は含まない） |
| `https://www.example.com` | `www.example.com`（スキーム・ポートは無視） |
| `*.example.com` | `example.com` とそのすべてのサブドメイン |

ブラウザが付ける `Origin` ヘッダー（無ければ `Referer`）で判定します。
ドメインを指定した場合、どちらのヘッダーも無い送信（curl やサーバー間通信など）は拒否されます。

## 入力チェック（Validation Rules）

フォーム設定の Validation Rules に JSON で書きます。

```json
{
  "required": ["name", "email", "message"],
  "email": ["email"],
  "max_length": {"message": 2000, "name": 100}
}
```

| キー | 内容 |
| --- | --- |
| `required` | 空ではいけない項目のリスト |
| `email` | メールアドレスの形式でなければいけない項目のリスト（空は OK。必須にするなら `required` にも書く） |
| `max_length` | 項目ごとの最大文字数 |

## 添付ファイル

`multipart/form-data` で `type="file"` の項目を送ると、添付ファイルとして保存され、通知メールにも添付されます。
保存できる拡張子・サイズ・個数は [configuration.md](configuration.md#添付ファイル) で設定します。条件に合わないファイルは保存されません（送信自体は成功します）。

## 通知メールのテンプレート

### 件名（Email Subject Template）

`{項目名}` で送信内容を差し込めます。`{form_name}` はフォームの表示名です。存在しない項目は空になります。

```
【お問い合わせ】{form_name} - {name} 様
```

### 本文（Email Body Template）

空にすると、すべての項目を表にした HTML メールになります。自分で書く場合は HTML で書き、`{項目名}` で差し込みます。
差し込まれる値は HTML エスケープ済みなので、送信者がタグを書いても実行されません。

```html
<p>{name} 様からお問い合わせがありました。</p>
<p>メール: {email}</p>
<p>内容:<br>{message}</p>
```

本文の最後には管理画面へのリンクが自動で付きます。
送信内容に `email`（または `mail`・`メールアドレス` など）という項目があれば、通知メールの Reply-To に設定されるので、そのまま返信できます。

## 送信者への自動返信

フォーム設定の **Auto-reply to Submitter** を有効にすると、送信者が入力したメールアドレスへ確認メール（テキスト形式）を送ります。

| 設定 | 説明 |
| --- | --- |
| Email field name | 送信者のメールアドレスが入る項目名（既定 `email`） |
| Auto-reply subject | 件名。`{項目名}`・`{form_name}` が使える |
| Auto-reply body | 本文（テキスト）。`{項目名}`・`{form_name}`・`{submission_id}`・`{all_fields}`（全項目を「項目名: 値」で並べたもの）が使える |

```
{name} 様

このたびはお問い合わせいただきありがとうございます。
以下の内容で受け付けました。担当者より 2 営業日以内にご連絡いたします。

{all_fields}

--
株式会社サンプル
```

- スパム判定された送信、メールアドレスが無い・形式が正しくない送信には送りません。
- 第三者のアドレスを入力して迷惑メールを送らせる悪用を防ぐため、reCAPTCHA やレート制限と組み合わせて使ってください。

## その他のエンドポイント

| メソッド | パス | 説明 |
| --- | --- | --- |
| `GET` | `/healthz` | 死活監視用。DB に接続できれば `{"status": "ok"}` |

## 送信例

### curl

```bash
curl -X POST http://localhost:8080/f/contact-form \
  -H "Accept: application/json" \
  -d "name=山田太郎" -d "email=taro@example.com" -d "message=こんにちは"
```

### fetch（JSON）

```js
const res = await fetch('https://forms.example.com/f/contact-form', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
  body: JSON.stringify({ name: '山田太郎', email: 'taro@example.com', message: 'こんにちは' }),
});
console.log(res.status, await res.json());
```

### fetch（FormData・添付ファイルあり）

[examples/ajax_form.html](../examples/ajax_form.html) を参照してください。
