"""SQLite TTL cache for Bilibili video summaries."""

from __future__ import annotations

from contextlib import closing
import json
import sqlite3
import time
from pathlib import Path
from typing import Any


class SummaryCacheStore:
    """Lightweight SQLite cache keyed by (bvid, page)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path, timeout=10.0)

    def _init_db(self) -> None:
        with closing(self._connect()) as conn:
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS summary_cache (
                        bvid TEXT NOT NULL,
                        page INTEGER NOT NULL,
                        payload TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        PRIMARY KEY (bvid, page)
                    )
                    """
                )

    def get(self, bvid: str, page: int, ttl_hours: float) -> dict[str, Any] | None:
        """Return cached payload if present and within TTL."""
        if ttl_hours <= 0:
            return None

        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT payload, created_at FROM summary_cache WHERE bvid = ? AND page = ?",
                (bvid, page),
            ).fetchone()

        if not row:
            return None

        payload_str, created_at = row
        if (time.time() - float(created_at)) > ttl_hours * 3600:
            self.delete(bvid, page)
            return None

        try:
            return json.loads(payload_str)
        except json.JSONDecodeError:
            self.delete(bvid, page)
            return None

    def set(self, bvid: str, page: int, payload: dict[str, Any]) -> None:
        """Insert or update a cached summary record."""
        with closing(self._connect()) as conn:
            with conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO summary_cache (bvid, page, payload, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (bvid, page, json.dumps(payload, ensure_ascii=False), time.time()),
                )

    def delete(self, bvid: str, page: int) -> None:
        """Delete a specific cache entry."""
        with closing(self._connect()) as conn:
            with conn:
                conn.execute(
                    "DELETE FROM summary_cache WHERE bvid = ? AND page = ?",
                    (bvid, page),
                )
