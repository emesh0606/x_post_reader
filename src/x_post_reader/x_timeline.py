"""有料のX APIから、ユーザーの投稿一覧を取得する"""
import sys
from contextlib import closing

from .fxtwitter import get_photo_urls_via_fxtwitter
from .user_store import KVStore
from .x_api import XApiError, request_x_api

# X APIが1ページの件数として受け付ける範囲
MIN_PAGE_SIZE = 5
MAX_PAGE_SIZE = 100

# 画像の取得がこの回数続けて失敗したら、fxtwitterが落ちているとみなす。
# 1回で見切ると、閲覧制限のある1件のせいで残りの画像まで失うため、2回にする。
MAX_PHOTO_FAILURES = 2
# 本文は取得済みで画像はおまけなので、1件ずつ取得するときより短く見切る（秒）
PHOTO_TIMEOUT = 5

SECONDS_PER_DAY = 24 * 60 * 60


def fetch_user_posts(
    username: str, max_posts: int, since_id: str | None, path: str, save_days: int
) -> list[dict]:
    """ユーザー本人の投稿を取得する（返信とリポストは除く）。

    Args:
        username: ユーザー名
        max_posts: 取得する件数の上限
        since_id: このIDより新しい投稿だけを取得する。Noneなら制限しない
        path: ユーザー情報を保存するデータベースのパス
        save_days: ユーザー情報の保存日数
    Returns:
        api_load_mainと同じ形の辞書のリスト
    Raises:
        XApiError: APIから取得できない場合
        requests.RequestException: 通信に失敗した場合
    """
    user = _load_user(username, path, save_days)
    raw_posts = _fetch_raw_posts(user["id"], max_posts, since_id)[:max_posts]
    photo_urls = _load_photo_urls(raw_posts)
    return [
        {
            "name": user["name"],
            "id": user["username"],
            "text": post["text"],
            "created_at": post["created_at"],
            "rest_id": post["id"],
            "url": photo_urls.get(post["id"], []),
            "tag": [hashtag["tag"] for hashtag
                    in post.get("entities", {}).get("hashtags") or []],
        }
        for post in raw_posts
    ]


def _load_user(username: str, path: str, save_days: int) -> dict:
    """一覧の取得に必要なユーザーIDなどを、キャッシュを優先して用意する。

    ユーザー情報は1回0.010ドルかかるため、api_load_mainと同じDBを使い回す。

    Args:
        username: ユーザー名
        path: データベースのパス
        save_days: ユーザー情報の保存日数
    Returns:
        id, name, username を持つ辞書
    Raises:
        XApiError: ユーザーが見つからない場合
    """
    with closing(KVStore(f"https://x.com/{username}", path)) as store:
        if not store.is_needs_update(SECONDS_PER_DAY * save_days):
            user = store.get()["name"]
            if "id" in user:
                return user

        data = request_x_api(
            f"users/by/username/{username}", {"user.fields": "username,name"})
        if "data" not in data:
            raise XApiError(f"ユーザーを取得できません: {data.get('errors')}")
        store.set(data["data"])
        return data["data"]


def _fetch_raw_posts(user_id: str, max_posts: int, since_id: str | None) -> list[dict]:
    """必要な件数がそろうまで、ページをたどる。

    Args:
        user_id: 数字のユーザーID
        max_posts: 取得する件数の上限
        since_id: このIDより新しい投稿だけを取得する
    Returns:
        X APIが返したポストのリスト。最小ページサイズの都合で、上限を超えることがある
    Raises:
        XApiError: APIから取得できない場合
    """
    params = {"exclude": "replies,retweets",
              "tweet.fields": "created_at,entities,attachments"}
    if since_id:
        params["since_id"] = since_id

    posts: list[dict] = []
    while len(posts) < max_posts:
        # 返ってきた件数だけ課金されるので、残り必要な分だけを頼む
        remaining = max_posts - len(posts)
        params["max_results"] = str(min(max(remaining, MIN_PAGE_SIZE), MAX_PAGE_SIZE))
        data = request_x_api(f"users/{user_id}/tweets", params)

        # 投稿が0件のときもdataがないので、errorsの有無で失敗と区別する
        if "data" not in data and data.get("errors"):
            raise XApiError(f"投稿一覧を取得できません: {data['errors']}")
        posts.extend(data.get("data") or [])

        next_token = data.get("meta", {}).get("next_token")
        if not next_token:
            break
        params["pagination_token"] = next_token
    return posts


def _load_photo_urls(raw_posts: list[dict]) -> dict[str, list[str]]:
    """添付のあるポストの写真URLを、無料のfxtwitterから取得する。

    件数が多いと高くつくため、失敗しても有料のexpansionでは取り直さない。
    本文には課金済みなので、画像が取れなくても例外にはせず、早めに切り上げる。

    Args:
        raw_posts: X APIが返したポストのリスト
    Returns:
        ポストIDをキーとする、写真URLのリストの辞書
    """
    photo_urls: dict[str, list[str]] = {}
    failures = 0
    for post in raw_posts:
        if not post.get("attachments", {}).get("media_keys"):
            continue
        urls = get_photo_urls_via_fxtwitter(post["id"], PHOTO_TIMEOUT)
        if urls is not None:
            photo_urls[post["id"]] = urls
            failures = 0
            continue
        failures += 1
        if failures >= MAX_PHOTO_FAILURES:
            print("fxtwitterの失敗が続いたため、残りの画像URLの取得をやめます", file=sys.stderr)
            break
    return photo_urls
