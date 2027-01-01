"""保存済みのポストを使い、足りない分だけを取得することを確認する"""
import json
import sqlite3

import pytest
import requests

from x_post_reader import KVStore, load_user_posts


class FakeX:
    """X APIの代役。since_idなどの条件どおりに返し、課金対象の件数を数える"""

    def __init__(self) -> None:
        self.post_ids: list[int] = []
        self.media_ids: set[int] = set()
        self.broken_photo_ids: set[int] = set()
        self.billed: list[int] = []
        self.photo_calls: list[int] = []
        self.user = {"id": "42", "name": "名前", "username": "Foo"}

    def get(self, url, headers=None, params=None, timeout=None) -> requests.Response:
        """requests.getの代わりに呼ばれる"""
        if "/2/profile/" in url:
            return self._response(500, {})
        if "fxtwitter" in url:
            post_id = int(url.rsplit("/", 1)[1])
            self.photo_calls.append(post_id)
            if post_id in self.broken_photo_ids:
                return self._response(500, {})
            return self._response(200, {"tweet": {"media": {"photos": [{"url": f"{post_id}.jpg"}]}}})
        if "/by/username/" in url:
            return self._response(200, {"data": self.user})
        return self._response(200, self._timeline(params))

    def _timeline(self, params: dict) -> dict:
        matched = [i for i in sorted(self.post_ids, reverse=True)
                   if int(params.get("since_id", 0)) < i < int(params.get("until_id", 10**18))]
        start = int(params.get("pagination_token", 0))
        end = start + int(params["max_results"])
        page = matched[start:end]
        self.billed += page
        if not page:
            return {"meta": {"result_count": 0}}
        data = [{"id": str(i), "text": f"本文{i}", "created_at": "c",
                 **({"attachments": {"media_keys": ["3_1"]}} if i in self.media_ids else {})}
                for i in page]
        return {"data": data, "meta": {"next_token": str(end)} if end < len(matched) else {}}

    @staticmethod
    def _response(status: int, body: dict) -> requests.Response:
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(body).encode()
        return response


@pytest.fixture
def x(monkeypatch) -> FakeX:
    """通信を代役に差し替える"""
    fake = FakeX()
    monkeypatch.setattr(requests, "get", fake.get)
    monkeypatch.setenv("X_BEARER_TOKEN", "dummy")
    return fake


@pytest.fixture
def load(tmp_path):
    """同じDBを使って、ポストIDの一覧を取得する関数を返す"""
    def _load(max_posts: int, **options) -> list[int]:
        posts = load_user_posts("foo", max_posts, allow_paid=True,
                                path=str(tmp_path / "users.db"), **options)
        return [int(post["rest_id"]) for post in posts]
    return _load


def test_second_call_is_free_without_new_posts(x, load):
    x.post_ids = list(range(1, 21))
    first = load(10)
    x.billed.clear()
    assert load(10) == first == list(range(20, 10, -1))
    assert x.billed == []


def test_only_new_posts_are_billed(x, load):
    x.post_ids = list(range(1, 21))
    load(10)
    x.billed.clear()
    x.post_ids += [21, 22, 23]
    assert load(10) == list(range(23, 13, -1))
    assert x.billed == [23, 22, 21]


def test_gap_is_not_hidden(x, load):
    """新着が多くて前回に届かないとき、抜けた分を黙って飛ばさない"""
    x.post_ids = list(range(1, 11))
    load(10)
    x.post_ids = list(range(1, 51))
    assert load(10) == list(range(50, 40, -1))
    assert load(45) == list(range(50, 5, -1))


def test_larger_request_bills_only_older_posts(x, load):
    x.post_ids = list(range(1, 31))
    load(10)
    x.billed.clear()
    assert load(20) == list(range(30, 10, -1))
    assert x.billed == list(range(20, 10, -1))


def test_explicit_since_id(x, load):
    x.post_ids = list(range(1, 21))
    load(10)
    x.billed.clear()
    assert load(10, since_id="17") == [20, 19, 18]
    assert x.billed == []
    # 保存分より新しいsince_idを使ったあとも、間のポストが抜けない
    x.post_ids += [21, 22, 23, 24]
    assert load(10, since_id="22") == [24, 23]
    assert load(10) == list(range(24, 14, -1))


def test_failed_photos_are_retried_next_time(x, load, tmp_path):
    x.post_ids = x_media = list(range(1, 6))
    x.media_ids = set(x_media)
    x.broken_photo_ids = {5, 4}
    load(5)
    assert x.photo_calls == [5, 4]
    # 2件は失敗したままでも、残りは次回に取得できる
    x.photo_calls.clear()
    posts = load_user_posts("foo", 5, allow_paid=True, path=str(tmp_path / "users.db"))
    assert x.photo_calls == [3, 2, 1, 5, 4]
    assert [post["url"] for post in posts] == [[], [], ["3.jpg"], ["2.jpg"], ["1.jpg"]]
    # 取得済みの画像は問い合わせない
    x.photo_calls.clear()
    x.broken_photo_ids = set()
    load(5)
    assert x.photo_calls == [5, 4]
    x.photo_calls.clear()
    load(5)
    assert x.photo_calls == []


def test_existing_user_table_is_kept(x, load, tmp_path):
    db = str(tmp_path / "users.db")
    store = KVStore("https://x.com/Foo/status/1", db)
    store.set(x.user)
    store.close()
    x.post_ids = [1]
    assert load(5) == [1]
    tables = sqlite3.connect(db).execute("SELECT name FROM sqlite_master ORDER BY name").fetchall()
    assert {"kv", "user_posts"} <= {name for (name,) in tables}
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM kv").fetchone() == (1,)
