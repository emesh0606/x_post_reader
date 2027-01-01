"""URLの解釈を確認する"""
import pytest

from x_post_reader.post_url import extract_tweet_id, extract_username

ID = "2138669185823883310"


@pytest.mark.parametrize("value, expected", [
    (f"https://x.com/foo/status/{ID}/photo/1", ID),
    (f" {ID} ", ID),
    ("123", None),
    ("", None),
    ("https://x.com/foo", None),
])
def test_extract_tweet_id(value, expected):
    assert extract_tweet_id(value) == expected


def test_extract_username_is_lowercase():
    assert extract_username(f"https://twitter.com/Foo/status/{ID}") == "foo"


@pytest.mark.parametrize("url", [
    f"https://example.com/foo/status/{ID}",
    f"https://x.com/i/status/{ID}",
    ID,
])
def test_extract_username_rejects(url):
    with pytest.raises(ValueError):
        extract_username(url)
