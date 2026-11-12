"""Persistent research history with user ownership and shared market caches."""

import json
import sqlite3
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

DEFAULT_WATCHLIST = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "QQQ"]


class Store:
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(directory / "market.db", check_same_thread=False, timeout=15)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT, saved REAL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, title TEXT, created TEXT, updated TEXT)")
        if "user_id" not in {row[1] for row in self.db.execute("PRAGMA table_info(conversations)")}:
            self.db.execute("ALTER TABLE conversations ADD COLUMN user_id TEXT")
        self.db.execute("CREATE INDEX IF NOT EXISTS conversations_user ON conversations(user_id, updated)")
        self.db.execute("CREATE TABLE IF NOT EXISTS messages (id TEXT PRIMARY KEY, conversation TEXT, role TEXT, payload TEXT, created TEXT)")
        self.db.execute("CREATE INDEX IF NOT EXISTS messages_conversation ON messages (conversation, created)")
        if self.db.execute("SELECT 1 FROM settings WHERE key='watchlist'").fetchone() is None:
            self.save_watchlist(DEFAULT_WATCHLIST)
        self.db.commit()

    def get(self, key: str, ttl: float | None = None):
        row = self.db.execute("SELECT value, saved FROM cache WHERE key=?", (key,)).fetchone()
        if row is None or (ttl is not None and time.time() - row[1] > ttl):
            return None
        return json.loads(row[0])

    def put(self, key: str, value):
        self.db.execute(
            "INSERT OR REPLACE INTO cache VALUES (?, ?, ?)",
            (key, json.dumps(value, allow_nan=False), time.time()),
        )
        self.db.commit()

    def watchlist(self) -> list[str]:
        row = self.db.execute("SELECT value FROM settings WHERE key='watchlist'").fetchone()
        return json.loads(row[0])

    def save_watchlist(self, symbols: list[str]):
        self.db.execute(
            "INSERT OR REPLACE INTO settings VALUES ('watchlist', ?)", (json.dumps(symbols),)
        )
        self.db.commit()

    def invalidate_history(self, symbol: str):
        self.db.execute("DELETE FROM cache WHERE key LIKE ?", (f"bars:{symbol}:%",))
        self.db.commit()

    def close(self):
        self.db.close()

    def conversations(self, user_id: str) -> list[dict]:
        return [dict(zip(("id", "title", "created", "updated"), row)) for row in self.db.execute(
            "SELECT id, title, created, updated FROM conversations WHERE user_id=? ORDER BY updated DESC LIMIT 100", (user_id,)
        ).fetchall()]

    def conversation(self, key: str, user_id: str | None = None) -> dict | None:
        row = self.db.execute("SELECT id, title, created, updated FROM conversations WHERE id=?" +
                              (" AND user_id=?" if user_id is not None else ""),
                              (key, user_id) if user_id is not None else (key,)).fetchone()
        if row is None:
            return None
        result = dict(zip(("id", "title", "created", "updated"), row))
        result["messages"] = [json.loads(r[0]) for r in self.db.execute(
            "SELECT payload FROM messages WHERE conversation=? ORDER BY created, rowid", (key,)
        ).fetchall()]
        return result

    def new_conversation(self, user_id: str | None = None) -> dict:
        key, now = uuid.uuid4().hex, datetime.now(UTC).isoformat()
        self.db.execute("INSERT INTO conversations (id, title, created, updated, user_id) VALUES (?, ?, ?, ?, ?)",
                        (key, "New research", now, now, user_id))
        self.db.commit()
        return {"id": key, "title": "New research", "created": now, "updated": now, "messages": []}

    def delete_conversation(self, key: str):
        with self.db:
            self.db.execute("DELETE FROM messages WHERE conversation=?", (key,))
            self.db.execute("DELETE FROM conversations WHERE id=?", (key,))

    def save_message(self, conversation: str, role: str, payload: dict) -> dict:
        now = datetime.now(UTC).isoformat()
        message = {"id": uuid.uuid4().hex, "role": role, "created": now, **payload}
        self.db.execute("INSERT INTO messages VALUES (?, ?, ?, ?, ?)",
                        (message["id"], conversation, role, json.dumps(message, allow_nan=False), now))
        self.db.execute("UPDATE conversations SET updated=? WHERE id=?", (now, conversation))
        if role == "user":
            self.db.execute("UPDATE conversations SET title=? WHERE id=? AND title='New research'",
                            (payload["text"][:80], conversation))
        self.db.commit()
        return message
