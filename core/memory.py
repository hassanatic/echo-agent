"""
memory.py — short-term and long-term memory for Echo Agent.

Short-term : last N messages in a list (in RAM, resets on restart)
Long-term  : SQLite database of facts learned about the user
Semantic   : ChromaDB vector store for searching past context (future)
"""

import sqlite3
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

DB_PATH = Path("data/memory.db")


def _get_conn():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create tables if they don't exist."""
    with _get_conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS facts (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                key       TEXT UNIQUE,
                value     TEXT,
                updated   TEXT
            );

            CREATE TABLE IF NOT EXISTS history (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                role      TEXT,
                content   TEXT,
                timestamp TEXT
            );
        """)


# ── Long-term facts ──────────────────────────────────────────────────────────

def save_fact(key: str, value: str):
    """Store or update a fact about the user. e.g. save_fact('name', 'Hassan')"""
    with _get_conn() as conn:
        conn.execute("""
            INSERT INTO facts (key, value, updated)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated
        """, (key, value, datetime.utcnow().isoformat()))


def get_fact(key: str) -> Optional[str]:
    with _get_conn() as conn:
        row = conn.execute("SELECT value FROM facts WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None


def get_all_facts() -> dict:
    with _get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM facts").fetchall()
        return {r["key"]: r["value"] for r in rows}


# ── Conversation history ─────────────────────────────────────────────────────

def save_message(role: str, content: str):
    """Persist a message to history."""
    with _get_conn() as conn:
        conn.execute(
            "INSERT INTO history (role, content, timestamp) VALUES (?,?,?)",
            (role, content, datetime.utcnow().isoformat())
        )


def get_recent_history(n: int = 20) -> list[dict]:
    """Return the last n messages as dicts."""
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT role, content FROM history ORDER BY id DESC LIMIT ?", (n,)
        ).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


# ── Short-term buffer (in-RAM) ───────────────────────────────────────────────

class ShortTermMemory:
    def __init__(self, max_messages: int = 20):
        self._buffer: list[dict] = []
        self._max = max_messages

    def add(self, role: str, content: str):
        self._buffer.append({"role": role, "content": content})
        if len(self._buffer) > self._max:
            self._buffer.pop(0)

    def get(self) -> list[dict]:
        return list(self._buffer)

    def clear(self):
        self._buffer = []
