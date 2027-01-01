"""旧名での import を、そのまま動かすための互換用ファイル。

中身はx_post_readerにある。旧名を使うコードがなくなったら削除してよい。
"""
from x_post_reader import (KVStore, XApiError, api_load_main,
                           extract_tweet_id, get_tweet_with_media)

__all__ = ["KVStore", "XApiError", "api_load_main",
           "extract_tweet_id", "get_tweet_with_media"]
