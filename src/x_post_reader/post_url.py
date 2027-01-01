"""XのURLから、ポストIDやユーザー名を取り出す"""
import re
from urllib.parse import urlparse

X_HOSTS = ("x.com", "www.x.com", "twitter.com",
           "www.twitter.com", "mobile.twitter.com")

# URL上でユーザー名と同じ位置に来るが、ユーザー名ではないもの
NOT_USERNAMES = ("", "i", "home", "search", "hashtag",
                 "intent", "share", "explore")


def extract_tweet_id(input_str: str) -> str | None:
    """XのURLまたはポストIDから、ポストIDだけを取り出す。

    Args:
        input_str: XのポストのURL、またはポストID
    Returns:
        ポストID。取り出せなければNone
    """
    if not input_str:
        return None

    input_str = input_str.strip()

    if input_str.isdigit():
        # ポストIDとして妥当な長さかチェック（15〜20桁程度）
        return input_str if 15 <= len(input_str) <= 20 else None

    match = re.search(r"status/(\d+)", input_str)
    return match.group(1) if match else None


def extract_username(url: str) -> str:
    """XのURLからユーザー名を取り出す。

    Args:
        url: XのポストのURL
    Returns:
        小文字にそろえたユーザー名（Xは大文字と小文字を区別しないため）
    Raises:
        ValueError: XのURLではない、またはユーザー名を含まない場合
    """
    parsed = urlparse(url)
    if parsed.hostname not in X_HOSTS:
        raise ValueError(f"XのURLではありません: {url}")

    parts = parsed.path.split("/")
    name = parts[1].lower() if len(parts) > 1 else ""
    if name in NOT_USERNAMES:
        raise ValueError(f"ユーザー名を取得できません: {url}")
    return name
