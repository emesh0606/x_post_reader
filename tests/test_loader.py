"""取得結果と、余計な課金が起きないことを確認する"""
import pytest
import requests

from x_post_reader import XApiError, api_load_main

URL = "https://x.com/Foo/status/2138669185823883310/photo/1"


@pytest.fixture
def db(tmp_path) -> str:
    """テストごとに空のDBを使う"""
    return str(tmp_path / "users.db")


def test_returns_post(apis, db):
    assert api_load_main(URL, db) == {
        "name": "名前", "id": "Foo", "text": "本文", "created_at": "2027-01-01",
        "rest_id": "2138669185823883310", "url": ["https://pbs.twimg.com/media/fx.jpg"], "tag": ["タグ"]}


def test_user_is_fetched_only_once(apis, db):
    first = api_load_main(URL, db)
    second = api_load_main(URL, db)
    assert first == second
    assert apis.calls == ["x:post+user", "fxtwitter", "x:post", "fxtwitter"]


def test_expired_user_is_fetched_again(apis, db):
    api_load_main(URL, db)
    api_load_main(URL, db, save_days=0)
    assert apis.calls.count("x:post+user") == 2


def test_video_does_not_use_paid_fallback(apis, db):
    """動画を「取得失敗」と誤認すると、毎回余計に課金される"""
    apis.fx_body = {"tweet": {"media": {"videos": [{"url": "v.mp4"}]}}}
    assert api_load_main(URL, db)["url"] == []
    assert "x:media" not in apis.calls


def test_no_media_skips_image_requests(apis, db):
    apis.has_media = False
    assert api_load_main(URL, db)["url"] == []
    assert apis.calls == ["x:post+user"]


@pytest.mark.parametrize("failure", [
    {"fx_status": 500},
    {"fx_body": {"tweet": None}},
    {"fx_error": requests.Timeout("timeout")},
])
def test_fxtwitter_failure_uses_paid_fallback(apis, db, failure):
    for name, value in failure.items():
        setattr(apis, name, value)
    assert api_load_main(URL, db)["url"] == ["x.jpg"]


def test_text_survives_when_all_image_routes_fail(apis, db, capsys):
    apis.fx_status = 500
    apis.media_status = 402
    result = api_load_main(URL, db)
    assert (result["text"], result["url"]) == ("本文", [])
    assert "クレジットが不足" in capsys.readouterr().err


def test_post_error_is_reported(apis, db):
    apis.post_status = 401
    with pytest.raises(XApiError, match="Bearer Token"):
        api_load_main(URL, db)


def test_missing_token_makes_no_request(apis, db, monkeypatch):
    monkeypatch.delenv("X_BEARER_TOKEN")
    with pytest.raises(XApiError):
        api_load_main(URL, db)
    assert apis.calls == []


def test_size_option_is_removed_from_photo_url(apis, db):
    """"?"が残ると、URLの末尾をファイル名にしたときWindowsで保存できない"""
    apis.fx_body = {"tweet": {"media": {"photos": [
        {"url": "https://pbs.twimg.com/media/abc.jpg?name=orig"}]}}}
    assert api_load_main(URL, db)["url"] == ["https://pbs.twimg.com/media/abc.jpg"]
