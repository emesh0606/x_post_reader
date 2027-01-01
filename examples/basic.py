"""使用例。実行するとX APIの料金がかかる"""
import sys

from x_post_reader import api_load_main

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("使い方: python examples/basic.py ポストのURL")
    print(api_load_main(sys.argv[1]))
