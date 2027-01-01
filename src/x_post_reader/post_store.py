"""X APIで取得したポストをSQLiteに保存し、同じポストへの再課金を防ぐ"""
import json
import sqlite3


class PostStore:
    """ユーザーごとのポストの保存場所。

    保存済みのポストは、最新から古い方へ切れ目なく並んでいることを前提に使う。
    切れ目があると、その間のポストが抜けたまま気づけないため。
    KVStoreと同じDBファイルに、別のテーブルとして保存する。
    """

    def __init__(self, path: str) -> None:
        """DBを開く。テーブルがなければ作る。

        Args:
            path: データベースファイルのパス
        """
        self.conn = sqlite3.connect(path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        with self.conn:
            # user_id: ユーザー名は変更や譲渡がありえるので、変わらない数字のIDを使う
            # photo_tries: 画像URLの取得に失敗した回数。取得済みか画像なしならNULL
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS user_posts (
                    user_id TEXT NOT NULL,
                    post_id INTEGER NOT NULL,
                    post TEXT NOT NULL,
                    photo_tries INTEGER,
                    PRIMARY KEY (user_id, post_id)
                ) WITHOUT ROWID
            """)

    def get_id_range(self, user_id: str) -> tuple[int, int] | None:
        """保存済みの範囲を返す。

        Args:
            user_id: 数字のユーザーID
        Returns:
            最も古いIDと最も新しいID。未保存ならNone
        """
        oldest, newest = self.conn.execute(
            "SELECT MIN(post_id), MAX(post_id) FROM user_posts WHERE user_id = ?",
            (user_id,)).fetchone()
        return None if newest is None else (oldest, newest)

    def add(self, user_id: str, posts: list[dict], photo_pending_ids: set[str],
            clear_old: bool = False) -> None:
        """ポストを保存する。

        Args:
            user_id: 数字のユーザーID
            posts: api_load_mainと同じ形の辞書のリスト
            photo_pending_ids: 画像URLをまだ取得していないポストのID
            clear_old: Trueなら、以前の分を消してから保存する
        """
        rows = [(user_id, int(post["rest_id"]), json.dumps(post, ensure_ascii=False),
                 0 if post["rest_id"] in photo_pending_ids else None)
                for post in posts]
        with self.conn:
            if clear_old:
                self.conn.execute("DELETE FROM user_posts WHERE user_id = ?", (user_id,))
            self.conn.executemany(
                "INSERT OR REPLACE INTO user_posts VALUES (?, ?, ?, ?)", rows)

    def get_latest(self, user_id: str, max_posts: int, since_id: str | None) -> list[dict]:
        """保存済みのポストを、新しい順に取得する。

        Args:
            user_id: 数字のユーザーID
            max_posts: 取得する件数の上限
            since_id: このIDより新しいポストだけを取得する。Noneなら制限しない
        Returns:
            api_load_mainと同じ形の辞書のリスト
        """
        rows = self.conn.execute(
            "SELECT post FROM user_posts WHERE user_id = ? AND post_id > ?"
            " ORDER BY post_id DESC LIMIT ?",
            (user_id, int(since_id or 0), max_posts)).fetchall()
        return [json.loads(post) for (post,) in rows]

    def get_photo_tries(self, user_id: str) -> dict[str, int]:
        """画像URLが未取得のポストと、これまでの失敗回数を取得する。

        Args:
            user_id: 数字のユーザーID
        Returns:
            ポストIDをキー、失敗回数を値とする辞書
        """
        rows = self.conn.execute(
            "SELECT post_id, photo_tries FROM user_posts"
            " WHERE user_id = ? AND photo_tries IS NOT NULL", (user_id,)).fetchall()
        return {str(post_id): tries for post_id, tries in rows}

    def save_photo_result(self, user_id: str, post: dict, tries: int | None) -> None:
        """画像URLの取得結果を保存する。

        Args:
            user_id: 数字のユーザーID
            post: 画像URLを反映したポスト
            tries: 失敗した回数。取得できたらNone
        """
        with self.conn:
            self.conn.execute(
                "UPDATE user_posts SET post = ?, photo_tries = ?"
                " WHERE user_id = ? AND post_id = ?",
                (json.dumps(post, ensure_ascii=False), tries, user_id, int(post["rest_id"])))

    def close(self) -> None:
        """DBを閉じる"""
        self.conn.close()
