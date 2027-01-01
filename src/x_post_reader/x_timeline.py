"""有料のX APIから、ユーザーの投稿一覧を取得する

一度取得したポストはDBに保存し、次からは足りない分だけを取得する。
"""
from contextlib import closing

from loguru import logger

from .fxtwitter import get_photo_urls_via_fxtwitter
from .post_store import PostStore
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
        path: ユーザー情報とポストを保存するデータベースのパス
        save_days: ユーザー情報の保存日数
    Returns:
        api_load_mainと同じ形の辞書のリスト
    Raises:
        XApiError: APIから取得できない場合
        requests.RequestException: 通信に失敗した場合
    """
    user = _load_user(username, path, save_days)
    with closing(PostStore(path)) as store:
        _update_store(store, user, max_posts, since_id)
        posts = store.get_latest(user["id"], max_posts, since_id)
        _fill_photo_urls(store, user["id"], posts)

    # 保存後に表示名などが変わっていても、全件を今の名前にそろえる
    return [{**post, "name": user["name"], "id": user["username"]} for post in posts]


def _update_store(store: PostStore, user: dict, max_posts: int, since_id: str | None) -> None:
    """DBに足りないポストだけを、X APIから取得して保存する。

    Args:
        store: ポストの保存場所
        user: ユーザー情報
        max_posts: 必要な件数
        since_id: このIDより新しい投稿だけが必要なときに指定する
    """
    user_id = user["id"]
    saved_range = store.get_id_range(user_id)
    if saved_range is None:
        raw_posts, _ = _fetch_raw_posts(user_id, max_posts, since_id)
        _save_raw_posts(store, user, raw_posts)
        return

    # 1. 前回より新しい分
    oldest_id, newest_id = saved_range
    start_id = max(newest_id, int(since_id or 0))
    raw_posts, reached_start = _fetch_raw_posts(user_id, max_posts, str(start_id))
    # 前回の分まで届かなかったら間が抜けるので、古い保存分は捨てる
    has_gap = not reached_start or start_id > newest_id
    if raw_posts:
        _save_raw_posts(store, user, raw_posts, clear_old=has_gap)

    # 2. 保存分だけでは件数が足りないときの、さらに古い分
    missing = max_posts - len(store.get_latest(user_id, max_posts, since_id))
    if missing > 0 and not (raw_posts and has_gap) and int(since_id or 0) < oldest_id:
        raw_posts, _ = _fetch_raw_posts(user_id, missing, since_id, until_id=str(oldest_id))
        _save_raw_posts(store, user, raw_posts)


def _save_raw_posts(
    store: PostStore, user: dict, raw_posts: list[dict], clear_old: bool = False
) -> None:
    """X APIのポストを、api_load_mainと同じ形に直して保存する。

    課金済みの本文を失わないよう、時間のかかる画像の取得より先に保存する。

    Args:
        store: ポストの保存場所
        user: ユーザー情報
        raw_posts: X APIが返したポストのリスト
        clear_old: Trueなら、以前の分を消してから保存する
    """
    posts = [
        {
            "name": user["name"],
            "id": user["username"],
            "text": post["text"],
            "created_at": post["created_at"],
            "rest_id": post["id"],
            "url": [],
            "tag": [hashtag["tag"] for hashtag
                    in post.get("entities", {}).get("hashtags") or []],
        }
        for post in raw_posts
    ]
    photo_pending_ids = {post["id"] for post in raw_posts
                         if post.get("attachments", {}).get("media_keys")}
    store.add(user["id"], posts, photo_pending_ids, clear_old)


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


def _fetch_raw_posts(
    user_id: str, max_posts: int, since_id: str | None, until_id: str | None = None
) -> tuple[list[dict], bool]:
    """必要な件数がそろうまで、ページをたどる。

    Args:
        user_id: 数字のユーザーID
        max_posts: 取得する件数の上限
        since_id: このIDより新しい投稿だけを取得する
        until_id: このIDより古い投稿だけを取得する
    Returns:
        X APIが返したポストのリストと、範囲の最後まで取得できたか。
        最小ページサイズの都合で、件数は上限を超えることがある
    Raises:
        XApiError: APIから取得できない場合
    """
    params = {"exclude": "replies,retweets",
              "tweet.fields": "created_at,entities,attachments"}
    if since_id:
        params["since_id"] = since_id
    if until_id:
        params["until_id"] = until_id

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
            return posts, True
        params["pagination_token"] = next_token
    return posts, False


def _fill_photo_urls(store: PostStore, user_id: str, posts: list[dict]) -> None:
    """未取得の写真URLを無料のfxtwitterから取得し、postsとDBに反映する。

    件数が多いと高くつくため、失敗しても有料のexpansionでは取り直さない。
    失敗した分はDBに記録が残るので、次に呼ばれたときにまた試す。

    Args:
        store: ポストの保存場所
        user_id: 数字のユーザーID
        posts: 呼び出し元に返すポストのリスト（"url"を書き換える）
    """
    photo_tries = store.get_photo_tries(user_id)
    pending_posts = [post for post in posts if post["rest_id"] in photo_tries]
    # いつも失敗するポストに邪魔されて残りを試せなくならないよう、失敗の少ない順に試す
    pending_posts.sort(key=lambda post: photo_tries[post["rest_id"]])

    failures = 0
    for post in pending_posts:
        urls = get_photo_urls_via_fxtwitter(post["rest_id"], PHOTO_TIMEOUT)
        if urls is not None:
            post["url"] = urls
            store.save_photo_result(user_id, post, tries=None)
            failures = 0
            continue
        store.save_photo_result(user_id, post, tries=photo_tries[post["rest_id"]] + 1)
        failures += 1
        if failures >= MAX_PHOTO_FAILURES:
            logger.warning("fxtwitterの失敗が続いたため、残りの画像URLは次回に取得します")
            break
