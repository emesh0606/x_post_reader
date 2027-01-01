"""無料のfxtwitterから、ユーザーの投稿一覧を取得する"""
import sys
import time
from datetime import datetime, timezone

import requests

from .fxtwitter import FXTWITTER_HEADERS, to_plain_photo_url

MAX_PAGE_SIZE = 100

# 不調のときは待っても取れないことが多いので、早めに見切る（秒）
TIMELINE_TIMEOUT = 5

# 2ページ目以降で失敗したときに、同じページを試す回数と間隔（秒）。
# 1ページ目は早くエラーを出すため、頼み直さない。
NEXT_PAGE_ATTEMPTS = 2
RETRY_WAIT_SECONDS = 1


class FxTwitterError(Exception):
    """fxtwitterから投稿一覧を取得できなかったときのエラー"""


class _NotFoundError(FxTwitterError):
    """404が返ったときのエラー。一覧の終わりかどうかの判断に使う"""


def fetch_user_posts(username: str, max_posts: int, since_id: str | None) -> list[dict]:
    """ユーザー本人の投稿を取得する（返信とリポストは除く）。

    通常の一覧だけが500になる障害が2026年12月に報告されている。
    その間も返信込みの一覧は動くことがあったため、失敗したらそちらも試す。

    Args:
        username: ユーザー名
        max_posts: 取得する件数の上限
        since_id: このIDより新しい投稿だけを取得する。Noneなら制限しない
    Returns:
        api_load_mainと同じ形の辞書のリスト
    Raises:
        FxTwitterError: どちらの方法でも取得できない場合
    """
    try:
        return _fetch_all_pages(username, max_posts, since_id, with_replies=False)
    except FxTwitterError as first_error:
        try:
            return _fetch_all_pages(username, max_posts, since_id, with_replies=True)
        except FxTwitterError as second_error:
            raise FxTwitterError(
                f"fxtwitterから@{username}の投稿一覧を取得できません。"
                "fxtwitterの一時的な障害か、ユーザーが存在しない・非公開・投稿なしの"
                f"可能性があります（通常の一覧: {first_error} / "
                f"返信込みの一覧: {second_error}）") from second_error


def _fetch_all_pages(
    username: str, max_posts: int, since_id: str | None, with_replies: bool
) -> list[dict]:
    """必要な件数がそろうまで、ページをたどる。

    Args:
        username: ユーザー名
        max_posts: 取得する件数の上限
        since_id: このIDより新しい投稿だけを取得する
        with_replies: 返信込みの一覧を使うか（返信は受け取ったあとで除く）
    Returns:
        api_load_mainと同じ形の辞書のリスト
    Raises:
        FxTwitterError: 途中で取得に失敗した、または応答の形が想定と違う場合
    """
    posts: dict[str, dict] = {}  # ページ間の重複を除くため、IDをキーにする
    params: dict[str, str | int] = {"count": min(max_posts, MAX_PAGE_SIZE)}
    if with_replies:
        params["with_replies"] = "1"

    # 返信やリポストばかりのユーザーで、いつまでもたどり続けないための上限
    page_limit = max_posts // 10 + 10
    for _ in range(page_limit):
        try:
            data = _request_page(username, params)
        except _NotFoundError:
            # 404は「投稿なし」も意味するので、2ページ目以降なら終わりとみなす。
            # 障害で途切れた可能性も残るため、気づけるように知らせる。
            if "cursor" not in params:
                raise
            print(f"fxtwitterの一覧が{len(posts)}件で終わりました", file=sys.stderr)
            break
        try:
            statuses = [s for s in data["results"] if s.get("type", "status") == "status"]
            if since_id:
                statuses = [s for s in statuses if int(s["id"]) > int(since_id)]
            for status in statuses:
                if _is_own_post(status, username):
                    posts[status["id"]] = _to_post(status)
            next_cursor = (data.get("cursor") or {}).get("bottom")
        except (AttributeError, KeyError, TypeError, ValueError) as e:
            raise FxTwitterError(f"応答の形式が想定と違います: {e!r}") from e

        is_last_page = not statuses or not next_cursor or next_cursor == params.get("cursor")
        if len(posts) >= max_posts or is_last_page:
            break
        params["cursor"] = next_cursor

    return list(posts.values())


def _request_page(username: str, params: dict[str, str | int]) -> dict:
    """一覧を1ページ分取得する。

    2ページ目以降は、取得済みの分を無駄にしないため、失敗したら頼み直す。

    Args:
        username: ユーザー名
        params: クエリパラメータ
    Returns:
        fxtwitterの応答（JSON）
    Raises:
        FxTwitterError: 取得できない場合
    """
    max_attempts = NEXT_PAGE_ATTEMPTS if "cursor" in params else 1
    for attempt in range(1, max_attempts + 1):
        try:
            return _request_page_once(username, params)
        except FxTwitterError:
            if attempt == max_attempts:
                raise
            time.sleep(RETRY_WAIT_SECONDS)
    raise AssertionError("ここには到達しない")


def _request_page_once(username: str, params: dict[str, str | int]) -> dict:
    """一覧を1ページ分、1回だけ頼む。

    Args:
        username: ユーザー名
        params: クエリパラメータ
    Returns:
        fxtwitterの応答（JSON）
    Raises:
        FxTwitterError: 通信に失敗した、またはエラーが返った場合
    """
    try:
        response = requests.get(
            f"https://api.fxtwitter.com/2/profile/{username}/statuses",
            headers=FXTWITTER_HEADERS, params=params, timeout=TIMELINE_TIMEOUT)
        if response.status_code == 404:
            raise _NotFoundError("HTTP 404")
        if not response.ok:
            raise FxTwitterError(f"HTTP {response.status_code}")
        data = response.json()
    except (requests.RequestException, ValueError) as e:
        raise FxTwitterError(str(e)) from e

    # HTTP 200でも、本文のcodeがエラーになっていることがある
    if not isinstance(data, dict):
        raise FxTwitterError("応答の形式が想定と違います")
    code = data.get("code", 200)
    if code == 404:
        raise _NotFoundError("code 404")
    if code != 200:
        raise FxTwitterError(f"code {code}")
    return data


def _is_own_post(status: dict, username: str) -> bool:
    """本人の投稿で、返信でもリポストでもないかを返す"""
    return (
        not status.get("replying_to")
        and not status.get("reposted_by")
        and status["author"]["screen_name"].lower() == username.lower()
    )


def _to_post(status: dict) -> dict:
    """fxtwitterのポストを、api_load_mainと同じ形に直す"""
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
        "url": [to_plain_photo_url(photo["url"]) for photo in photos],
        "tag": [facet["original"].lstrip("#＃") for facet in facets
                if facet.get("type") == "hashtag" and facet.get("original")],
    }
