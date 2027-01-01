"""テスト共通の準備。実際のAPIには接続しない（料金もかからない）"""
from collections.abc import Iterator

import pytest
import requests
from loguru import logger

POST_ID = "2138669185823883310"


class FakeApis:
    """X APIとfxtwitterの代役。呼ばれた順番をcallsに記録する"""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.has_media = True
        # 1件取得（/2/status/）の応答。既定では失敗させ、X APIに切り替わるようにする
        self.fx_post_status = 500
        self.fx_post_body: dict = {}
        self.fx_post_calls = 0
        self.fx_status = 200
        self.fx_body: dict = {"tweet": {"media": {"photos": [{"url": "https://pbs.twimg.com/media/fx.jpg?name=orig"}]}}}
        self.fx_error: Exception | None = None
        self.post_status = 200
        self.media_status = 200

    def get(self, url: str, headers: dict, params: dict | None = None,
            timeout: int = 0) -> requests.Response:
        """requests.getの代わりに呼ばれる"""
        if "fxtwitter.com/2/status/" in url:
            self.fx_post_calls += 1
            return _response(self.fx_post_status, self.fx_post_body)

        if "fxtwitter" in url:
            self.calls.append("fxtwitter")
            if self.fx_error:
                raise self.fx_error
            return _response(self.fx_status, self.fx_body)

        expansions = (params or {}).get("expansions")
        if expansions == "attachments.media_keys":
            self.calls.append("x:media")
            return _response(self.media_status, {
                "data": {"id": POST_ID},
                "includes": {"media": [{"type": "photo", "url": "x.jpg"},
                                       {"type": "video"}]}})

        self.calls.append("x:post+user" if expansions else "x:post")
        post = {"id": POST_ID, "text": "本文", "created_at": "2027-01-01",
                "entities": {"hashtags": [{"tag": "タグ"}]}}
        if self.has_media:
            post["attachments"] = {"media_keys": ["3_1"]}
        body: dict = {"data": post}
        if expansions:
            body["includes"] = {"users": [{"name": "名前", "username": "Foo"}]}
        return _response(self.post_status, body)


def _response(status: int, body: dict) -> requests.Response:
    """本物のResponseを組み立て、okなどの挙動を実際と同じにする"""
    response = requests.Response()
    response.status_code = status
    response.json = lambda: body
    response._content = b"error"
    return response


@pytest.fixture
def apis(monkeypatch: pytest.MonkeyPatch) -> FakeApis:
    """通信を代役に差し替える"""
    fake = FakeApis()
    monkeypatch.setattr(requests, "get", fake.get)
    monkeypatch.setenv("X_BEARER_TOKEN", "dummy")
    return fake


@pytest.fixture
def logs() -> Iterator[list[str]]:
    """テスト中に出たログの本文を集める。

    loguruは最初に読み込まれたときの標準エラーに書き続けるため、
    pytestのcapsysでは受け取れない。代わりに出力先を1つ追加する。
    """
    messages: list[str] = []
    handler_id = logger.add(messages.append, format="{message}")
    yield messages
    logger.remove(handler_id)
