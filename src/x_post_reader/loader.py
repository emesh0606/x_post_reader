"""1件のポストを、無料のfxtwitterを優先して取得する"""
import sys
from contextlib import closing

from .fxtwitter import get_photo_urls_via_fxtwitter, get_post_via_fxtwitter
from .post_url import extract_tweet_id, extract_username
from .user_store import KVStore
from .x_api import get_photo_urls_via_expansion, get_tweet_with_media

SECONDS_PER_DAY = 24 * 60 * 60


def api_load_main(tweet_id: str, path: str = "x_user_database.db", save_days: int = 60) -> dict:
    """ポストの本文・投稿者・ハッシュタグ・画像URLを取得する。

    無料のfxtwitterで取得し、失敗したときだけ有料のX APIを使う。
    fxtwitterでは、本文のリンクがt.coの短縮形ではなく元のURLになる。

    Args:
        tweet_id: XのポストのURL（X APIでユーザー名を使うため、IDだけでは不可）
        path: ユーザー情報を保存するデータベースのパス
        save_days: ユーザー情報の保存日数
    Returns:
        name, id, text, created_at, rest_id, url（画像URL）, tag を持つ辞書
    Raises:
        ValueError: URLからユーザー名またはポストIDを取り出せない場合
        XApiError: APIからポストを取得できない場合
        requests.RequestException: X APIとの通信に失敗した場合
    """
    # 取得元によって結果が変わらないよう、URLの確認は通信より先に済ませる
    extract_username(tweet_id)
    post_id = extract_tweet_id(tweet_id)
    if post_id is None:
        raise ValueError(f"ポストIDを取得できません: {tweet_id}")

    free_post = get_post_via_fxtwitter(post_id)
    if free_post is not None:
        return free_post

    print("fxtwitterで取得できなかったため、有料のX APIを使います", file=sys.stderr)
    return _load_via_x_api(tweet_id, path, save_days)


def _load_via_x_api(tweet_id: str, path: str, save_days: int) -> dict:
    """X APIでポストを取得する。

    Args:
        tweet_id: XのポストのURL
        path: ユーザー情報を保存するデータベースのパス
        save_days: ユーザー情報の保存日数
    Returns:
        api_load_mainと同じ形の辞書
    Raises:
        XApiError: APIからポストを取得できない場合
        requests.RequestException: 通信に失敗した場合
    """
    # 取得に失敗してもDBは必ず閉じる
    with closing(KVStore(tweet_id, path)) as store:
        post, user = _load_post_and_user(store, tweet_id, save_days)

    hashtags = post.get("entities", {}).get("hashtags") or []
    return {
        "name": user["name"],
        "id": user["username"],
        "text": post["text"],
        "created_at": post["created_at"],
        "rest_id": post["id"],
        "url": _load_photo_urls(post),
        "tag": [hashtag["tag"] for hashtag in hashtags],
    }


def _load_post_and_user(store: KVStore, tweet_id: str, save_days: int) -> tuple[dict, dict]:
    """ポストと投稿者の情報をそろえる。

    投稿者の情報はポスト本体より高いので、キャッシュが古いときだけ取得する。

    Args:
        store: ユーザー情報のキャッシュ
        tweet_id: XのポストのURL
        save_days: ユーザー情報の保存日数
    Returns:
        ポスト本体と、投稿者の情報
    """
    is_needs_update = store.is_needs_update(SECONDS_PER_DAY * save_days)
    data = get_tweet_with_media(tweet_id, is_needs_update)

    if is_needs_update:
        user = data["includes"]["users"][0]
        store.set(user)
    else:
        user = store.get()["name"]
    return data["data"], user


def _load_photo_urls(post: dict) -> list[str]:
    """写真のURLを、無料の経路を優先して取得する。

    Args:
        post: X APIが返したポスト本体
    Returns:
        写真URLのリスト。写真がない、または取得できなければ空リスト
    """
    # 添付がなければ、どちらのAPIも呼ばない
    if not post.get("attachments", {}).get("media_keys"):
        return []

    photo_urls = get_photo_urls_via_fxtwitter(post["id"])
    if photo_urls is not None:
        return photo_urls

    # 取得に失敗したときだけ、有料のexpansionで取り直す
    print("無料経路で画像URLが取れなかったため、expansionで取り直します", file=sys.stderr)
    return get_photo_urls_via_expansion(post["id"])
