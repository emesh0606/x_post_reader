"""無料の第三者API、fxtwitterとの通信"""
import sys
from pathlib import PurePosixPath
from urllib.parse import urlsplit, urlunsplit

import requests

# 落ちていても有料の代替があるので、X APIより短く見切る（秒）
FXTWITTER_TIMEOUT = 10
# 運営元がアプリ名を名乗るよう求めているため、明示的に指定する
FXTWITTER_HEADERS = {"User-Agent": "x_post_reader"}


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
