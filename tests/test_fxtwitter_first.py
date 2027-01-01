"""1件の取得で、無料のfxtwitterが先に使われることを確認する"""
import pytest

from x_post_reader import XApiError, api_load_main

POST_ID = "2138669185823883310"
URL = f"https://x.com/Foo/status/{POST_ID}/photo/1"


def fx_post(**extra) -> dict:
    """fxtwitterの応答を、公式の仕様書の形で作る"""
    return {"code": 200, "status": {
        "type": "status", "id": POST_ID, "text": "本文 https://example.com/",
        "created_timestamp": 1798761600,
        "author": {"name": "名前", "screen_name": "Foo"},
        "media": {"photos": [{"url": "https://pbs.twimg.com/media/a.jpg?name=orig"}]},
        "raw_text": {"facets": [{"type": "hashtag", "original": "タグ"}]},
        **extra}}


def test_free_route_makes_no_paid_request(apis, tmp_path, monkeypatch):
    monkeypatch.delenv("X_BEARER_TOKEN")
    apis.fx_post_status, apis.fx_post_body = 200, fx_post()
    db = tmp_path / "users.db"
    assert api_load_main(URL, str(db)) == {
        "name": "名前", "id": "Foo", "text": "本文 https://example.com/",
        "created_at": "2027-01-01T00:00:00.000Z", "rest_id": POST_ID,
        "url": ["https://pbs.twimg.com/media/a.jpg"], "tag": ["タグ"]}
    assert apis.calls == [] and not db.exists()


def test_post_without_photos(apis, tmp_path):
    apis.fx_post_status, apis.fx_post_body = 200, fx_post(media={}, raw_text=None)
    result = api_load_main(URL, str(tmp_path / "users.db"))
    assert (result["url"], result["tag"], apis.calls) == ([], [], [])


@pytest.mark.parametrize("status, body", [
    (404, {"code": 404}), (500, {}), (200, {"code": 404, "status": None}), (200, {}), (200, []),
    (200, {"code": 200, "status": {"type": "tombstone", "reason": "private"}})])
def test_failure_switches_to_x_api(apis, tmp_path, capsys, status, body):
    apis.fx_post_status, apis.fx_post_body = status, body
    assert api_load_main(URL, str(tmp_path / "users.db"))["text"] == "本文"
    assert apis.calls[0] == "x:post+user"
    assert "有料のX APIを使います" in capsys.readouterr().err


def test_error_when_both_fail(apis, tmp_path):
    apis.post_status = 402
    with pytest.raises(XApiError, match="クレジット"):
        api_load_main(URL, str(tmp_path / "users.db"))


@pytest.mark.parametrize("url", [POST_ID, "https://x.com/Foo", f"https://example.com/a/status/{POST_ID}"])
def test_bad_url_makes_no_request(apis, tmp_path, url):
    with pytest.raises(ValueError):
        api_load_main(url, str(tmp_path / "users.db"))
    assert apis.fx_post_calls == 0
