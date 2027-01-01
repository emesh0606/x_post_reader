# x_post_reader

Xのポストの本文・投稿者・ハッシュタグ・画像URLを、API料金を抑えて取得するPythonライブラリです。

## インストール

Python 3.10以降が必要です。

```
pip install git+https://github.com/emesh0606/x_post_reader
```
UVを導入している場合
```
uv add git+https://github.com/emesh0606/x_post_reader
```

## 使い方

`.env`か環境変数で、`X_BEARER_TOKEN`にX APIのBearer Tokenを設定します（fxtwitterで取得できないときに使います）。`.env`はカレントフォルダから上に向かって探します。

```python
from x_post_reader import api_load_main

post = api_load_main("https://x.com/ユーザー名/status/ポストID")
```

結果は次のキーを持つ辞書です。

| キー | 内容 |
|---|---|
| `name` / `id` | 投稿者の表示名 / ユーザー名 |
| `text` | 本文 |
| `created_at` | 投稿日時 |
| `rest_id` | ポストID |
| `url` | 画像URLのリスト（動画・GIFは対象外） |
| `tag` | ハッシュタグのリスト |

ポストを取得できないときは`XApiError`、URLが正しくないときは`ValueError`になります。

画像URLは`https://pbs.twimg.com/media/xxxx.jpg`の形で返します。元のサイズで保存したいときは、ダウンロードするときだけ末尾に`?name=orig`を付けてください。「?」はWindowsのファイル名に使えないので、ファイル名には付けないでください。

### ユーザーの投稿一覧

```python
from x_post_reader import load_user_posts

posts = load_user_posts("ユーザー名", max_posts=20)
```

本人の投稿だけを新しい順に並べ、`api_load_main`と同じ形の辞書のリストで返します。返信（自分への返信も含む）とリポストは除きます。

| 引数 | 内容 |
|---|---|
| `max_posts` | 取得する件数の上限（必須） |
| `since_id` | このポストIDより新しい投稿だけを取得する |
| `allow_paid` | `True`なら、無料の経路が失敗したときにX APIを使う（既定は`False`） |

既定では無料のfxtwitterだけを使い、失敗すると`FxTwitterError`になります。fxtwitterは実在するユーザーにも一時的に404や500を返すことがあるため、通常の一覧と返信込みの一覧を1回ずつ試します。どちらも失敗したら、時間をおいて再実行してください。トークンは要りません。

`allow_paid=True`でX APIに切り替わった場合の注意点です。

- 1件$0.005かかり、初めてのユーザーは$0.010が加わります。X APIの1ページは最小5件なので、`max_posts`より最大4件多く課金されることがあります。
- さかのぼれるのは最新800件までです。
- 取得したポストは`x_user_database.db`の`user_posts`テーブルに保存し、次からは新着と足りない分だけを取得します。Xで編集・削除されたポストも、保存したときの内容で返ります。
- 画像URLだけは無料のfxtwitterから取り、取れなければ空リストにします。取れなかった分は、次に呼んだときに取り直します。
- 本文の表記が少し変わることがあります（URLが`t.co`の短縮形になるなど）。

## 料金を抑える仕組み

2026-11-22から、X APIのexpansionsで返るオブジェクトが個別に課金されるようになりました。単価は2027-01-01時点で、ポスト$0.005、メディア1件$0.005、ユーザー$0.010です。最新の料金は[公式の料金表](https://docs.x.com/x-api/getting-started/pricing)で確認してください。

- **1件の取得（`api_load_main`）** は、無料の第三者API「fxtwitter」で行います。失敗したときだけX APIに切り替え、その旨をログに出します。
- **X APIに切り替わったとき**は、1ポスト$0.005です。初めてのユーザーは$0.010が加わります。画像URLはもう一度fxtwitterから取り、それも失敗したときだけ1枚$0.005で取得します。
- **ユーザー情報**はSQLiteに保存し、既定では60日間使い回します（X APIを使うときだけ）。

どちらで取得したかによって、本文の表記が少し変わることがあります。fxtwitterではリンクが元のURLになり、X APIでは`t.co`の短縮形になります。

ポストIDはfxtwitterに送信されます。

### 採用しなかった方法

- API v2の`entities`には画像の情報が含まれず、画像URLを取れませんでした。
- syndication（cdn.syndication.twimg.com）は、VPSからHTTP 403で使えませんでした。

## 1ファイル版（api_x_load.py）からの移行

`x_user_database.db`はそのまま使えます。旧名の`from api_x_load import api_load_main`も互換用に残してありますが、新しいコードでは`x_post_reader`を使ってください。

移行方法は次のどちらかです。

- **pipで入れる:** 手元の`api_x_load.py`を消して、このライブラリをインストールします。`.env`はカレントフォルダから上に向かって探すので、実行時のカレントフォルダが`.env`の場所と違う場合は見つかりません。
- **ファイルを置き換える:** `api_x_load.py`があった場所に、`src`の中身（`x_post_reader`フォルダと新しい`api_x_load.py`）を置きます。この場合は、カレントフォルダに関係なく、以前と同じ場所の`.env`を読みます。

## 開発

```
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

Linuxでは、2行目を`source .venv/bin/activate`に置き換えます。テストは実際のAPIに接続しないので、料金はかかりません。
