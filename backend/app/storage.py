"""Small persistent store. A single process owns the local demo's shared watchlist."""

import json
import sqlite3
import time
from pathlib import Path

DEFAULT_WATCHLIST = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "QQQ"]


class Store:
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(directory / "market.db", check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT, saved REAL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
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
