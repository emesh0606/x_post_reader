"""有料のX API v2との通信"""
import os

import requests
from loguru import logger

from .post_url import extract_tweet_id

# 応答がないときに待ち続けないための上限（秒）
REQUEST_TIMEOUT = 30

# 原因が分かりにくいHTTPエラーの説明
ERROR_HINTS: dict[int, str] = {
    401: "Bearer Tokenが無効です。console.x.comで再発行してください",
    402: "クレジットが不足しています。console.x.comで残高を確認してください",
    403: "このアプリには権限がありません。console.x.comでアプリの設定を確認してください",
    429: "回数の上限に達しました。時間をおいて再実行してください",
}


class XApiError(Exception):
    """XのAPIからポストを取得できなかったときのエラー"""


def get_tweet_with_media(tweet_id: str, is_needs_update: bool) -> dict:
    """ポストの本文などを取得する。

    画像のexpansionは1枚ごとに課金されるため、ここでは付けない。

    Args:
        tweet_id: XのポストのURLまたはポストID
        is_needs_update: Trueなら投稿者の情報も取得する（追加で課金される）
    Returns:
        APIの応答（JSON）
    Raises:
        ValueError: ポストIDを取り出せない場合
        XApiError: トークンがない、またはAPIがエラーを返した場合
        requests.RequestException: 通信に失敗した場合
    """
    post_id = extract_tweet_id(tweet_id)
    if post_id is None:
        raise ValueError(f"ポストIDを取得できません: {tweet_id}")

    params = {"tweet.fields": "created_at,entities,attachments"}
    if is_needs_update:
        params["expansions"] = "author_id"
        params["user.fields"] = "username,name"
    return _request_post(post_id, params)


def get_photo_urls_via_expansion(post_id: str) -> list[str]:
    """expansionで写真のURLを取得する。

    動画なども含め、添付メディア1件ごとに課金される。
    無料の経路が失敗したときだけ使うこと。
    画像が取れなくても本文は使えるので、失敗しても例外にはしない。

    Args:
        post_id: ポストID
    Returns:
        写真URLのリスト。取得できなければ空リスト
    """
    params = {"expansions": "attachments.media_keys", "media.fields": "url,type"}
    try:
        data = _request_post(post_id, params)
    except (XApiError, requests.RequestException, ValueError) as e:
        logger.error(f"expansionでも画像URLを取得できませんでした: {e}")
        return []

    media_list = data.get("includes", {}).get("media") or []
    urls = [media["url"] for media in media_list
            if media.get("type") == "photo" and media.get("url")]
    # 順番を保ったまま重複を除く
    return list(dict.fromkeys(urls))


def request_x_api(endpoint: str, params: dict[str, str]) -> dict:
    """X APIを呼び、応答を返す。

    Args:
        endpoint: "https://api.x.com/2/"に続くパス
        params: クエリパラメータ
    Returns:
        APIの応答（JSON）
    Raises:
        XApiError: トークンがない、またはAPIがエラーを返した場合
        requests.RequestException: 通信に失敗した場合
    """
    bearer_token = os.getenv("X_BEARER_TOKEN")
    if not bearer_token:
        raise XApiError("X_BEARER_TOKENが設定されていません。.envを確認してください")

    response = requests.get(
        f"https://api.x.com/2/{endpoint}",
        headers={"Authorization": f"Bearer {bearer_token}"},
        params=params,
        timeout=REQUEST_TIMEOUT,
    )
    if not response.ok:
        hint = ERROR_HINTS.get(response.status_code, "APIがエラーを返しました")
        raise XApiError(f"{hint} (HTTP {response.status_code}): {response.text}")
    return response.json()


def _request_post(post_id: str, params: dict[str, str]) -> dict:
    """ポストを1件取得する。

    Args:
        post_id: ポストID
        params: クエリパラメータ
    Returns:
        APIの応答（JSON）。"data"を必ず含む
    Raises:
        XApiError: ポストを取得できない場合
        requests.RequestException: 通信に失敗した場合
    """
    data = request_x_api(f"tweets/{post_id}", params)
    # 削除済みや非公開のポストは、HTTP 200でもdataがなくerrorsだけが返る
    if "data" not in data:
        raise XApiError(f"ポストを取得できません: {data.get('errors')}")
    return data
