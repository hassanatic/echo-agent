"""
reminders.py — persistent reminders that survive restarts and actually deliver.

Reminders are stored in SQLite (not just in RAM) so they survive restarts.
Delivery goes to Telegram + ntfy phone push.
"""

import sqlite3
import threading
import time
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

DB_PATH = Path("data/memory.db")

_delivery_fn = None   # set by telegram_bot: fn(text) sends Telegram message
_running     = False


def set_delivery(fn):
    global _delivery_fn
    _delivery_fn = fn


def _init_table():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reminders (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                message   TEXT,
                fire_at   TEXT,
                fired     INTEGER DEFAULT 0,
                created   TEXT
            )
        """)


def parse_when(when_str: str) -> Optional[datetime]:
    """Parse natural language time into a datetime."""
    now = datetime.now()
    s   = when_str.lower().strip()

    # Relative: X seconds/minutes/hours/days
    m = re.match(r"(\d+)\s*(second|minute|hour|day)s?", s)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        delta = {
            "second": timedelta(seconds=n),
            "minute": timedelta(minutes=n),
            "hour":   timedelta(hours=n),
            "day":    timedelta(days=n),
        }[unit]
        return now + delta

    # Base date
    base = now
    if "tomorrow" in s:
        base = now + timedelta(days=1)
        s = s.replace("tomorrow", "").strip()

    # Time like 2pm, 9am, 14:00, 9:30am
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", s)
    if m:
        hour   = int(m.group(1))
        minute = int(m.group(2)) if m.group(2) else 0
        mer    = m.group(3)
        if mer == "pm" and hour != 12:
            hour += 12
        elif mer == "am" and hour == 12:
            hour  = 0
        target = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
        # If time already passed today, push to tomorrow
        if target <= now and "tomorrow" not in when_str.lower():
            target += timedelta(days=1)
        return target

    return None


def add_reminder(message: str, when: datetime) -> str:
    _init_table()
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO reminders (message, fire_at, created) VALUES (?,?,?)",
            (message, when.isoformat(), datetime.now().isoformat())
        )
    return f"Reminder set for {when.strftime('%H:%M on %d %b')}: {message}"


def list_reminders() -> str:
    _init_table()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT message, fire_at FROM reminders WHERE fired=0 ORDER BY fire_at"
        ).fetchall()
    if not rows:
        return "No reminders scheduled."
    lines = ["Upcoming reminders:"]
    for r in rows:
        dt = datetime.fromisoformat(r["fire_at"])
        lines.append(f"  • {dt.strftime('%H:%M %d %b')} — {r['message']}")
    return "\n".join(lines)


def _deliver(message: str):
    """Send reminder via Telegram and ntfy."""
    text = f"⏰ Reminder: {message}"
    # Telegram
    if _delivery_fn:
        try:
            _delivery_fn(text)
        except Exception as e:
            print(f"Reminder Telegram delivery failed: {e}")
    # ntfy phone push
    try:
        from tools.notifications import push_to_phone
        push_to_phone(message, title="⏰ Echo Reminder", priority="high")
    except Exception:
        pass
    # Fallback print
    print(text)


def _scheduler_loop():
    """Background thread — checks every 30s for due reminders."""
    global _running
    _running = True
    _init_table()
    print("Reminder scheduler started.")

    while _running:
        try:
            now = datetime.now().isoformat()
            with sqlite3.connect(DB_PATH) as conn:
                conn.row_factory = sqlite3.Row
                due = conn.execute(
                    "SELECT id, message FROM reminders WHERE fired=0 AND fire_at <= ?",
                    (now,)
                ).fetchall()

                for r in due:
                    conn.execute("UPDATE reminders SET fired=1 WHERE id=?", (r["id"],))
                    threading.Thread(
                        target=_deliver,
                        args=(r["message"],),
                        daemon=True
                    ).start()
        except Exception as e:
            print(f"Scheduler error: {e}")

        time.sleep(30)  # check every 30 seconds


def start_scheduler():
    t = threading.Thread(target=_scheduler_loop, daemon=True)
    t.start()
