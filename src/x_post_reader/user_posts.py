"""ユーザーの投稿一覧を、無料の経路を優先して取得する"""
import re
import sys
from loguru import logger
from . import fxtwitter_timeline, x_timeline
from .post_url import extract_username


def load_user_posts(
    username: str,
    max_posts: int,
    *,
    since_id: str | None = None,
    allow_paid: bool = False,
    path: str = "x_user_database.db",
    save_days: int = 60,
) -> list[dict]:
    """ユーザー本人の投稿を、新しい順に取得する（返信とリポストは除く）。

    Args:
        username: ユーザー名（@付きも可）、またはXのURL
        max_posts: 取得する件数の上限
        since_id: このポストIDより新しい投稿だけを取得する
        allow_paid: Trueなら、無料の経路が失敗したときに有料のX APIを使う
        path: ユーザー情報を保存するデータベースのパス（X APIを使うときだけ）
        save_days: ユーザー情報の保存日数（X APIを使うときだけ）
    Returns:
        api_load_mainと同じ形の辞書のリスト
    Raises:
        ValueError: 引数が正しくない場合
        FxTwitterError: 無料の経路が失敗し、allow_paidがFalseの場合
        XApiError: X APIでも取得できない場合
        requests.RequestException: X APIとの通信に失敗した場合
    """
    name = _normalize_username(username)
    if max_posts < 1:
        raise ValueError(f"max_postsは1以上にしてください: {max_posts}")
    if since_id is not None and not re.fullmatch(r"[0-9]{1,19}", since_id):
        raise ValueError(f"since_idはポストIDで指定してください: {since_id}")

    try:
        posts = fxtwitter_timeline.fetch_user_posts(name, max_posts, since_id)
    except fxtwitter_timeline.FxTwitterError as e:
        # 一覧は件数分の課金になるので、許可がなければ有料の経路は使わない
        if not allow_paid:
            raise
        logger.info(f"{e}\n有料のX APIで取り直します（最大{max_posts}件）", file=sys.stderr)
        posts = x_timeline.fetch_user_posts(
            name, max_posts, since_id, path, save_days)

    # IDは時刻順に増えるので、ID順に並べれば新しい順になる
    posts.sort(key=lambda post: int(post["rest_id"]), reverse=True)
    return posts[:max_posts]


def _normalize_username(value: str) -> str:
    """@付きやURLの入力を、ユーザー名だけにそろえる。

    Args:
        value: ユーザー名、またはXのURL
    Returns:
        小文字のユーザー名
    Raises:
        ValueError: ユーザー名として正しくない場合
    """
    value = value.strip()
    name = extract_username(
        value) if "://" in value else value.removeprefix("@").lower()
    # そのままAPIのURLに埋め込むので、使える文字を限定する
    if not re.fullmatch(r"[a-z0-9_]+", name):
        raise ValueError(f"ユーザー名が正しくありません: {value}")
    return name
