"""投稿一覧の使用例。無料の経路だけを使うので、料金はかからない"""
import sys

from x_post_reader import load_user_posts

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("使い方: python examples/user_posts.py ユーザー名")
    for post in load_user_posts(sys.argv[1], max_posts=5):
        print(post)
