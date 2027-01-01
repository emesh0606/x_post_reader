"""旧名でimportしても、同じものが使えることを確認する"""
import api_x_load
import x_post_reader


def test_old_name_exposes_same_objects():
    for name in api_x_load.__all__:
        assert getattr(api_x_load, name) is getattr(x_post_reader, name)
