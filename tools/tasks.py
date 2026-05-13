"""
tasks.py — simple task/to-do list stored in SQLite.
No external API needed — fully local.
"""

import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path("data/memory.db")


def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            title    TEXT,
            done     INTEGER DEFAULT 0,
            due      TEXT,
            created  TEXT
        )
    """)
    conn.commit()
    return conn


def add_task(title: str, due: str = None) -> str:
    with _conn() as conn:
        conn.execute(
            "INSERT INTO tasks (title, due, created) VALUES (?,?,?)",
            (title, due, datetime.utcnow().isoformat())
        )
    return f"Task added: '{title}'"


def list_tasks() -> str:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT id, title, due FROM tasks WHERE done=0 ORDER BY id"
        ).fetchall()
    if not rows:
        return "No open tasks."
    lines = []
    for r in rows:
        due = f" (due: {r['due']})" if r["due"] else ""
        lines.append(f"[{r['id']}] {r['title']}{due}")
    return "\n".join(lines)


def complete_task(task_id: int) -> str:
    with _conn() as conn:
        conn.execute("UPDATE tasks SET done=1 WHERE id=?", (task_id,))
    return f"Task {task_id} marked as done."
