"""Хранилище памяти диалогов, настроек и журнала действий (SQLite)."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Memory:
    def __init__(self, path: Path, *, keep_per_channel: int = 300):
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._keep = max(50, int(keep_per_channel))
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self._path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER,
                    channel_id INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    author_id INTEGER,
                    author_name TEXT NOT NULL DEFAULT '',
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_messages_channel_id ON messages (channel_id, id);

                CREATE TABLE IF NOT EXISTS kv (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    guild_id INTEGER,
                    guild_name TEXT NOT NULL DEFAULT '',
                    channel_id INTEGER,
                    channel_name TEXT NOT NULL DEFAULT '',
                    actor_id INTEGER,
                    actor_name TEXT NOT NULL DEFAULT '',
                    tool TEXT NOT NULL,
                    args TEXT NOT NULL DEFAULT '',
                    result TEXT NOT NULL DEFAULT ''
                );
                """
            )
            self._conn.commit()

    # ------------------------------------------------------------------ messages

    def add_message(
        self,
        channel_id: int,
        role: str,
        author_id: Optional[int],
        author_name: str,
        content: str,
        *,
        guild_id: Optional[int] = None,
    ) -> None:
        text = (content or "").strip()[:8000]
        if not text:
            return
        cid = int(channel_id)
        with self._lock:
            self._conn.execute(
                "INSERT INTO messages (guild_id, channel_id, role, author_id, author_name, content, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (guild_id, cid, role, author_id, (author_name or "")[:100], text, _utc_now()),
            )
            count = self._conn.execute(
                "SELECT COUNT(*) FROM messages WHERE channel_id = ?", (cid,)
            ).fetchone()[0]
            if count > self._keep + 50:
                self._conn.execute(
                    "DELETE FROM messages WHERE channel_id = ? AND id NOT IN "
                    "(SELECT id FROM messages WHERE channel_id = ? ORDER BY id DESC LIMIT ?)",
                    (cid, cid, self._keep),
                )
            self._conn.commit()

    def history(self, channel_id: int, limit: int) -> list[dict[str, Any]]:
        limit = max(1, int(limit))
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, role, author_id, author_name, content, created_at "
                "FROM messages WHERE channel_id = ? ORDER BY id DESC LIMIT ?",
                (int(channel_id), limit),
            ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def recent_messages(self, channel_id: int, limit: int = 60) -> list[dict[str, Any]]:
        rows = self.history(channel_id, limit)
        return rows

    def count_messages(self, channel_id: int) -> int:
        with self._lock:
            return int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM messages WHERE channel_id = ?", (int(channel_id),)
                ).fetchone()[0]
            )

    def clear_channel(self, channel_id: int) -> int:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM messages WHERE channel_id = ?", (int(channel_id),)
            )
            self._conn.commit()
            return int(cur.rowcount or 0)

    def channel_stats(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT channel_id, COUNT(*) AS messages, MAX(created_at) AS last_at, "
                "MIN(created_at) AS first_at "
                "FROM messages GROUP BY channel_id ORDER BY last_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def total_messages(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0])

    # ------------------------------------------------------------------ kv store

    def get_kv(self, key: str) -> Any:
        with self._lock:
            row = self._conn.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        try:
            return json.loads(row["value"])
        except (TypeError, ValueError):
            return None

    def set_kv(self, key: str, value: Any) -> None:
        payload = json.dumps(value, ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                "INSERT INTO kv (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, payload, _utc_now()),
            )
            self._conn.commit()

    def delete_kv(self, key: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM kv WHERE key = ?", (key,))
            self._conn.commit()

    # ------------------------------------------------------------------ audit log

    def add_audit(
        self,
        *,
        guild_id: Optional[int],
        guild_name: str,
        channel_id: Optional[int],
        channel_name: str,
        actor_id: Optional[int],
        actor_name: str,
        tool: str,
        args: str,
        result: str,
    ) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO audit (created_at, guild_id, guild_name, channel_id, channel_name, "
                "actor_id, actor_name, tool, args, result) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    _utc_now(),
                    guild_id,
                    (guild_name or "")[:200],
                    channel_id,
                    (channel_name or "")[:200],
                    actor_id,
                    (actor_name or "")[:200],
                    (tool or "")[:100],
                    (args or "")[:4000],
                    (result or "")[:4000],
                ),
            )
            count = self._conn.execute("SELECT COUNT(*) FROM audit").fetchone()[0]
            if count > 2500:
                self._conn.execute(
                    "DELETE FROM audit WHERE id NOT IN "
                    "(SELECT id FROM audit ORDER BY id DESC LIMIT 2000)"
                )
            self._conn.commit()

    def list_audit(self, limit: int = 200) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 1000))
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def count_audit(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM audit").fetchone()[0])

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass
