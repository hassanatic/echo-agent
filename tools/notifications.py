"""
notifications.py — two-way notification system.

OUTBOUND (Echo → your phone): Echo pushes alerts via ntfy.sh to your iPhone.
  - Morning brief
  - Missed bill reminders  
  - Calendar event reminders
  - Any urgent alert

INBOUND (phone → Echo): Limited on iPhone. 
  Works for: manual messages you send Echo via Telegram.
  Future: Android users get full notification forwarding via MacroDroid.

ntfy app on iPhone: subscribe to your topic to receive Echo's alerts.
Set NTFY_TOPIC in .env — pick something unique e.g. echo-hassan-x7k2m9
"""

import os
import sqlite3
import threading
import requests
import json
from datetime import datetime
from pathlib import Path

DB_PATH = Path("data/memory.db")
NTFY_BASE = "https://ntfy.sh"

URGENT_APPS = {"Phone", "FaceTime", "WhatsApp", "Messages"}
URGENT_KEYWORDS = {"missed call", "missed", "urgent", "emergency", "calling"}

_alert_fn = None


def set_alert_fn(fn):
    global _alert_fn
    _alert_fn = fn


def _get_topic() -> str:
    return os.getenv("NTFY_TOPIC", "").strip()


def _init_table():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS notifications (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                app       TEXT,
                title     TEXT,
                body      TEXT,
                read      INTEGER DEFAULT 0,
                timestamp TEXT
            )
        """)


# ── OUTBOUND: Echo → iPhone via ntfy ─────────────────────────────────────────

def push_to_phone(message: str, title: str = "Echo", priority: str = "default") -> bool:
    """
    Send a push notification to your iPhone via ntfy.sh.
    Your phone must be subscribed to NTFY_TOPIC in the ntfy app.
    Priority: min, low, default, high, urgent
    """
    topic = _get_topic()
    if not topic:
        return False
    try:
        requests.post(
            f"{NTFY_BASE}/{topic}",
            data=message.encode("utf-8"),
            headers={
                "Title": title,
                "Priority": priority,
                "Tags": "robot"
            },
            timeout=8
        )
        return True
    except Exception:
        return False


def push_urgent(message: str, title: str = "Echo — urgent"):
    """Push a high-priority alert to your phone."""
    push_to_phone(message, title=title, priority="high")


# ── INBOUND: Android notification forwarding (via ntfy subscribe) ─────────────

def save_notification(app: str, title: str, body: str):
    """Save an incoming notification (Android users / manual entries)."""
    _init_table()
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO notifications (app, title, body, timestamp) VALUES (?,?,?,?)",
            (app, title, body, datetime.utcnow().isoformat())
        )


def get_unread_notifications(limit: int = 50) -> list:
    _init_table()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("""
            SELECT id, app, title, body, timestamp
            FROM notifications WHERE read=0
            ORDER BY timestamp DESC LIMIT ?
        """, (limit,)).fetchall()
        return [dict(r) for r in rows]


def mark_all_read():
    _init_table()
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("UPDATE notifications SET read=1")


def get_notification_summary() -> str:
    items = get_unread_notifications()
    if not items:
        return "No unread notifications."

    by_app: dict = {}
    for n in items:
        by_app.setdefault(n["app"], []).append(n)

    lines = [f"{len(items)} unread notifications:"]
    for app, notifs in sorted(by_app.items()):
        lines.append(f"\n  {app} ({len(notifs)}):")
        for n in notifs[:5]:
            title = n["title"] or ""
            body = n["body"] or ""
            content = f"{title}: {body}" if title and body else title or body
            lines.append(f"    • {content[:100]}")
    return "\n".join(lines)


def _subscribe_loop(topic: str):
    """Android users: subscribe to ntfy topic to receive forwarded notifications."""
    url = f"{NTFY_BASE}/{topic}/json"
    print(f"ntfy subscriber running (topic: {topic}) — Android notification forwarding ready")

    while True:
        try:
            with requests.get(url, stream=True, timeout=90) as resp:
                for line in resp.iter_lines():
                    if not line:
                        continue
                    try:
                        msg = json.loads(line)
                        if msg.get("event") != "message":
                            continue

                        raw = msg.get("message", "").strip()
                        ntfy_title = msg.get("title", "").strip()

                        app, notif_title, body = "Android", "", ""
                        try:
                            parsed = json.loads(raw)
                            app = parsed.get("app", "Android")
                            notif_title = parsed.get("title", parsed.get("notification", ""))
                            body = parsed.get("body", parsed.get("message", ""))
                        except Exception:
                            parts = raw.split("|", 2)
                            if len(parts) == 3:
                                app, notif_title, body = parts
                            elif len(parts) == 2:
                                app, notif_title, body = parts[0], parts[1], ""
                            else:
                                app = ntfy_title or "Android"
                                notif_title = raw[:100]
                                body = ""

                        if not notif_title and not body:
                            continue

                        save_notification(app.strip(), notif_title.strip(), body.strip())

                    except Exception:
                        continue
        except requests.Timeout:
            continue
        except Exception as e:
            import time
            print(f"ntfy reconnecting: {e}")
            time.sleep(5)


def start_ntfy_subscriber():
    """Start background ntfy subscriber (useful for Android users)."""
    topic = _get_topic()
    if not topic:
        print("NTFY_TOPIC not set — push notifications disabled.")
        return
    _init_table()
    t = threading.Thread(target=_subscribe_loop, args=(topic,), daemon=True)
    t.start()
