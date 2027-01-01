"""投稿者の情報をSQLiteに保存し、有料のユーザー情報取得を減らす"""
import json
import sqlite3
import time

from .post_url import extract_username


class KVStore:
    """1人の投稿者の情報を読み書きするキャッシュ。

    テーブルの形は1ファイル版と同じなので、以前のDBファイルをそのまま使える。
    """

    def __init__(self, url: str, db: str) -> None:
        """DBを開く。テーブルがなければ作る。

        Args:
            url: XのポストのURL（ユーザー名をキーとして使う）
            db: データベースファイルのパス
        Raises:
            ValueError: URLからユーザー名を取り出せない場合
        """
        # URLが不正なときに空のDBファイルを残さないよう、開く前に確認する
        self.user_id = extract_username(url)

        self.conn = sqlite3.connect(db)
        self.conn.execute("PRAGMA journal_mode=WAL")
        with self.conn:
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS kv (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at INTEGER
                ) WITHOUT ROWID
            """)

    def set(self, name: dict) -> None:
        """投稿者の情報を保存する（既にある場合は更新する）。

        Args:
            name: X APIが返したユーザー情報
        """
        timestamp = int(time.time())
        # キー名の"name"は1ファイル版のDBとの互換のため。中身はユーザー情報全体
        data = {"timestamp": timestamp, "name": name}
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO kv (key, value, updated_at) VALUES (?, ?, ?)",
                (self.user_id, json.dumps(data, ensure_ascii=False), timestamp))

    def get(self) -> dict | None:
        """保存した値を取得する。

        Returns:
            "timestamp"と"name"を持つ辞書。未保存ならNone
        """
        row = self.conn.execute(
            "SELECT value FROM kv WHERE key = ?", (self.user_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def is_needs_update(self, seconds: int) -> bool:
        """ユーザー情報の再取得が必要かを返す。

        Args:
            seconds: 保存した情報を有効とみなす秒数
        Returns:
            未保存、または指定秒数以上たっていればTrue
        """
        saved = self.get()
        if saved is None:
            return True
        return int(time.time()) - saved["timestamp"] >= seconds

    def get_all_query(self) -> dict[str, dict]:
        """保存済みの全ユーザーの値を取得する。

        Returns:
            ユーザー名をキーとする辞書
        """
        rows = self.conn.execute("SELECT key, value FROM kv").fetchall()
        return {key: json.loads(value) for key, value in rows}

    def delete(self, key: str) -> None:
        """指定したユーザーの情報を削除する。

        Args:
            key: ユーザー名
        """
        with self.conn:
            self.conn.execute("DELETE FROM kv WHERE key = ?", (key.lower(),))

    def close(self) -> None:
        """DBを閉じる"""
        self.conn.close()
