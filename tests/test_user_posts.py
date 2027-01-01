"""投稿一覧の取得と、許可なく課金されないことを確認する"""
import json

import pytest
import requests

from x_post_reader import FxTwitterError, KVStore, XApiError, load_user_posts


def fx_status(post_id: int, **extra) -> dict:
    """fxtwitterのポストを、公式の仕様書の形で作る"""
    return {
        "type": "status", "id": str(post_id), "text": f"本文{post_id}",
        "created_timestamp": 1798761600, "replying_to": None,
        "author": {"name": "名前", "screen_name": "Foo"},
        "media": {"photos": [{"url": f"https://pbs.twimg.com/media/{post_id}.jpg?name=orig"}]},
        "raw_text": {"facets": [{"type": "hashtag", "original": "タグ"},
                                {"type": "url", "original": "https://t.co/a"}]},
        **extra}


def fx_page(*statuses: dict, cursor: str | None = None) -> dict:
    """fxtwitterの1ページ分の応答を作る"""
    return {"code": 200, "results": list(statuses), "cursor": {"bottom": cursor}}


class FakeServer:
    """URLごとに用意した応答を順に返す。最後の応答は繰り返し使う"""

    def __init__(self) -> None:
        self.fx: list[tuple[int, dict]] = [(500, {})]
        self.x_pages: list[dict] = []
        self.single: dict = {"tweet": {"media": {"photos": [{"url": "one.jpg"}]}}}
        self.calls: list[tuple[str, dict]] = []

    def get(self, url, headers=None, params=None, timeout=None) -> requests.Response:
        """requests.getの代わりに呼ばれる"""
        self.calls.append((url, dict(params or {})))
        if "/2/profile/" in url:
            return self._response(*(self.fx.pop(0) if len(self.fx) > 1 else self.fx[0]))
        if "fxtwitter" in url:
            return self._response(200, self.single)
        if "/users/by/username/" in url:
            return self._response(200, {"data": {"id": "42", "name": "名前", "username": "Foo"}})
        return self._response(200, self.x_pages.pop(0))

    @staticmethod
    def _response(status: int, body: dict) -> requests.Response:
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(body).encode()
        return response

    def paid_calls(self) -> list[tuple[str, dict]]:
        """有料のX APIへの呼び出しだけを返す"""
        return [call for call in self.calls if "api.x.com" in call[0]]


@pytest.fixture
def server(monkeypatch) -> FakeServer:
    """通信を代役に差し替える"""
    fake = FakeServer()
    monkeypatch.setattr(requests, "get", fake.get)
    # 再試行の待ち時間を省く
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    monkeypatch.setenv("X_BEARER_TOKEN", "dummy")
    return fake


@pytest.fixture
def db(tmp_path) -> str:
    """テストごとに空のDBを使う"""
    return str(tmp_path / "users.db")


def x_page(*ids: int, next_token: str | None = None, **extra) -> dict:
    """X APIの1ページ分の応答を作る"""
    meta = {"next_token": next_token} if next_token else {}
    return {"data": [{"id": str(i), "text": f"本文{i}", "created_at": "c", **extra}
                     for i in ids], "meta": meta}


def ids(posts: list[dict]) -> list[str]:
    """ポストIDだけを取り出す"""
    return [post["rest_id"] for post in posts]


def test_free_route_returns_same_shape(server):
    server.fx = [(200, fx_page(fx_status(10)))]
    assert load_user_posts("@Foo", 5) == [{
        "name": "名前", "id": "Foo", "text": "本文10",
        "created_at": "2027-01-01T00:00:00.000Z", "rest_id": "10",
        "url": ["https://pbs.twimg.com/media/10.jpg"], "tag": ["タグ"]}]
    assert server.paid_calls() == []


def test_replies_reposts_and_duplicates_are_removed(server):
    server.fx = [(200, fx_page(
        fx_status(5),
        fx_status(9, replying_to={"screen_name": "bar"}),
        fx_status(8, author={"name": "他人", "screen_name": "bar"}),
        fx_status(7, reposted_by={"screen_name": "Foo"}),
        fx_status(6), fx_status(6)))]
    assert ids(load_user_posts("foo", 10)) == ["6", "5"]


def test_follows_pages_until_enough(server):
    server.fx = [(200, fx_page(fx_status(9), fx_status(8), cursor="a")),
                 (200, fx_page(fx_status(7), fx_status(6), cursor="b"))]
    assert ids(load_user_posts("foo", 3)) == ["9", "8", "7"]
    assert server.calls[1][1]["cursor"] == "a"


def test_404_after_first_page_means_end(server, capsys):
    server.fx = [(200, fx_page(fx_status(9), cursor="a")), (404, {"code": 404})]
    assert ids(load_user_posts("foo", 5)) == ["9"]
    assert "1件で終わりました" in capsys.readouterr().err


def test_since_id_stops_at_known_posts(server):
    server.fx = [(200, fx_page(fx_status(9), fx_status(8), cursor="a")),
                 (200, fx_page(fx_status(7), cursor="b"))]
    assert ids(load_user_posts("foo", 50, since_id="8")) == ["9"]
    assert len(server.calls) == 2


def test_endless_replies_do_not_loop_forever(server):
    server.fx = [(200, fx_page(fx_status(i, replying_to={"a": 1}), cursor=str(i)))
                 for i in range(1, 100)]
    assert load_user_posts("foo", 5) == []
    assert len(server.calls) == 10


@pytest.mark.parametrize("broken", [
    (404, {"code": 404}), (500, {}), (200, {"code": 500, "results": []}),
    (200, {"code": 200, "results": [{"id": "1"}]})])
def test_falls_back_to_timeline_with_replies(server, broken):
    server.fx = [broken, (200, fx_page(fx_status(9), fx_status(8, replying_to={"a": 1})))]
    assert ids(load_user_posts("foo", 5)) == ["9"]
    assert server.calls[-1][1]["with_replies"] == "1"


@pytest.mark.parametrize("status", [404, 500])
def test_next_page_failure_is_retried(server, status):
    server.fx = [(200, fx_page(fx_status(9), cursor="a")), (status, {}),
                 (200, fx_page(fx_status(8)))]
    assert ids(load_user_posts("foo", 5)) == ["9", "8"]
    assert all("with_replies" not in params for _, params in server.calls)


def test_never_pays_without_permission(server):
    with pytest.raises(FxTwitterError, match="一時的な障害"):
        load_user_posts("foo", 5)
    assert server.paid_calls() == []
    # 早くエラーを出すため、2種類の一覧を1回ずつしか試さない
    assert len(server.calls) == 2


def test_paid_route(server, db):
    media = {"attachments": {"media_keys": ["3_1"]},
             "entities": {"hashtags": [{"tag": "タグ"}]}}
    server.x_pages = [x_page(9, 8, next_token="n", **media), x_page(7, 6, 5, 4, 3)]
    posts = load_user_posts("foo", 3, allow_paid=True, since_id="1", path=db)
    assert ids(posts) == ["9", "8", "7"]
    assert posts[0]["url"] == ["one.jpg"] and posts[0]["tag"] == ["タグ"]
    first, second = [params for url, params in server.paid_calls() if url.endswith("/42/tweets")]
    assert (first["max_results"], first["exclude"], first["since_id"]) == ("5", "replies,retweets", "1")
    assert second["pagination_token"] == "n"
    assert all("media" not in str(params) for _, params in server.paid_calls())


def test_user_cached_by_single_post_is_reused(server, db):
    """api_load_mainが保存したユーザー情報があれば、0.010ドルを節約できる"""
    store = KVStore("https://x.com/Foo/status/1", db)
    store.set({"id": "42", "name": "名前", "username": "Foo"})
    store.close()
    server.x_pages = [{"meta": {"result_count": 0}}]
    assert load_user_posts("foo", 5, allow_paid=True, path=db) == []
    assert [url for url, _ in server.paid_calls()] == ["https://api.x.com/2/users/42/tweets"]


def test_protected_user_is_an_error(server, db):
    server.x_pages = [{"errors": [{"title": "Authorization Error"}]}]
    with pytest.raises(XApiError, match="Authorization"):
        load_user_posts("foo", 5, allow_paid=True, path=db)


def test_photo_lookup_gives_up_when_fxtwitter_is_down(server, db):
    server.single = {"tweet": None}
    server.x_pages = [x_page(*range(1, 11), attachments={"media_keys": ["3_1"]})]
    posts = load_user_posts("foo", 10, allow_paid=True, path=db)
    assert len(posts) == 10 and all(post["url"] == [] for post in posts)
    assert sum("fxtwitter.com/status/" in url for url, _ in server.calls) == 2


@pytest.mark.parametrize("args", [
    {"username": "foo/../bar", "max_posts": 5}, {"username": "", "max_posts": 5},
    {"username": "foo", "max_posts": 0}, {"username": "foo", "max_posts": 5, "since_id": "abc"}])
def test_bad_arguments_make_no_request(server, args):
    with pytest.raises(ValueError):
        load_user_posts(**args)
    assert server.calls == []


def test_accepts_profile_url(server):
    server.fx = [(200, fx_page(fx_status(9)))]
    assert ids(load_user_posts("https://x.com/Foo", 5)) == ["9"]
