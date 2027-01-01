"""無料の第三者API、fxtwitterとの通信"""
import sys
from datetime import datetime, timezone
from pathlib import PurePosixPath
from urllib.parse import urlsplit, urlunsplit

import requests

# 落ちていても有料の代替があるので、X APIより短く見切る（秒）
FXTWITTER_TIMEOUT = 10
# 運営元がアプリ名を名乗るよう求めているため、明示的に指定する
FXTWITTER_HEADERS = {"User-Agent": "x_post_reader"}


def get_post_via_fxtwitter(post_id: str) -> dict | None:
    """ポスト1件を、投稿者や画像URLも含めて取得する。

    Args:
        post_id: ポストID
    Returns:
        api_load_mainと同じ形の辞書。取得に失敗したらNone
    """
    url = f"https://api.fxtwitter.com/2/status/{post_id}"
    try:
        response = requests.get(
            url, headers=FXTWITTER_HEADERS, timeout=FXTWITTER_TIMEOUT)
        response.raise_for_status()
        return to_post(response.json()["status"])
    except (requests.RequestException, ValueError) as e:
        print(f"fxtwitter取得失敗: {e}", file=sys.stderr)
    except (AttributeError, KeyError, TypeError) as e:
        # 削除・非公開のポストや、fxtwitter側の仕様変更で、必要な項目がないことがある
        print(f"fxtwitter取得失敗: 応答にポストの情報がありません（{e!r}）", file=sys.stderr)
    return None


def get_photo_urls_via_fxtwitter(
    post_id: str, timeout: int = FXTWITTER_TIMEOUT
) -> list[str] | None:
    """写真のURLを取得する。

    「取得失敗」と「写真がない（動画・GIFのみ）」を区別する。
    両方を空リストにすると、動画ポストでも有料の再取得が走るため。

    Args:
        post_id: ポストID
        timeout: 応答を待つ上限（秒）
    Returns:
        写真URLのリスト。写真がなければ空リスト、取得に失敗したらNone
    """
    url = f"https://api.fxtwitter.com/status/{post_id}"
    try:
        response = requests.get(
            url, headers=FXTWITTER_HEADERS, timeout=timeout)
        response.raise_for_status()
        tweet = response.json().get("tweet")
    except (requests.RequestException, ValueError) as e:
        print(f"fxtwitter取得失敗: {e}", file=sys.stderr)
        return None

    # HTTP 200でもポスト本体が入っていないことがある
    if not tweet:
        print("fxtwitter取得失敗: 応答にtweetがありません", file=sys.stderr)
        return None

    photos = (tweet.get("media") or {}).get("photos") or []
    urls = [to_plain_photo_url(photo["url"]) for photo in photos if photo.get("url")]
    # 順番を保ったまま重複を除く
    return list(dict.fromkeys(urls))


def to_plain_photo_url(url: str) -> str:
    """画像URLを、X APIが返すものと同じ「?」なしの形にそろえる。

    fxtwitterのURLには「?name=orig」が付く。URLの末尾をファイル名に使うと、
    Windowsでは「?」が使えず保存に失敗するため、取り除く。

    Args:
        url: fxtwitterが返した画像URL
    Returns:
        「?」以降を除いたURL。拡張子がないURLは、除くと形式が分からなくなるのでそのまま返す
    """
    parts = urlsplit(url)
    if not PurePosixPath(parts.path).suffix:
        return url
    return urlunsplit(parts._replace(query="", fragment=""))


def to_post(status: dict) -> dict:
    """fxtwitter（API v2）のポストを、api_load_mainと同じ形に直す。

    Args:
        status: fxtwitterが返したポスト
    Returns:
        name, id, text, created_at, rest_id, url（画像URL）, tag を持つ辞書
    Raises:
        KeyError, TypeError: 必要な項目がない場合
    """
    # fxtwitterの日時は書式が違うので、X APIと同じ書式にそろえる
    created_at = datetime.fromtimestamp(status["created_timestamp"], timezone.utc)
    photos = (status.get("media") or {}).get("photos") or []
    facets = (status.get("raw_text") or {}).get("facets") or []
    return {
        "name": status["author"]["name"],
        "id": status["author"]["screen_name"],
        "text": status["text"],
        "created_at": created_at.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "rest_id": status["id"],
        # 順番を保ったまま重複を除く
        "url": list(dict.fromkeys(to_plain_photo_url(photo["url"]) for photo in photos)),
        "tag": [facet["original"].lstrip("#＃") for facet in facets
                if facet.get("type") == "hashtag" and facet.get("original")],
    }
