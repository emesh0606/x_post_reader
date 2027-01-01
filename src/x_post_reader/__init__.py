"""Xのポストを、API料金を抑えて取得するライブラリ"""
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

from .fxtwitter_timeline import FxTwitterError
from .loader import api_load_main
from .post_url import extract_tweet_id
from .user_posts import load_user_posts
from .user_store import KVStore
from .x_api import XApiError, get_tweet_with_media

__all__ = ["FxTwitterError", "KVStore", "XApiError", "api_load_main",
           "extract_tweet_id", "get_tweet_with_media", "load_user_posts"]

# 1ファイル版（api_x_load.py）と同じ場所の.envを読む。
# 今はフォルダになったので、その1つ上が以前のファイルの場所にあたる。
load_dotenv(Path(__file__).resolve().parent.parent / ".env")
# pipでインストールした場合はそこに.envがないので、カレントフォルダからも探す。
load_dotenv(find_dotenv(usecwd=True))
