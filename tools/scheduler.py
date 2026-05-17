"""
scheduler.py — daily automated tasks for Echo.

Runs every day at the user's configured wake time:
  1. Scan emails for new bills
  2. Check for overdue / upcoming bills
  3. Send morning brief via Telegram + ntfy

Also runs a bill due-date checker every evening.
"""

import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path


def _get_wake_time() -> tuple:
    """Return (hour, minute) from USER_WAKE_TIME env or memory."""
    raw = os.getenv("USER_WAKE_TIME", "07:00")
    try:
        h, m = raw.strip().split(":")
        return int(h), int(m)
    except Exception:
        return 7, 0


def _seconds_until(hour: int, minute: int) -> float:
    """Seconds until next occurrence of HH:MM."""
    now = datetime.now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


def _run_morning_brief(delivery_fn):
    """Scan bills + build brief + deliver."""
    try:
        # 1. Scan for new bills first
        from tools.email_manager import scan_emails_for_bills
        scan_emails_for_bills(days_back=3)  # only last 3 days on daily runs
    except Exception as e:
        print(f"Daily bill scan error: {e}")

    try:
        # 2. Build and deliver the brief
        from tools.morning_brief import get_morning_brief
        brief = get_morning_brief()

        # Telegram
        if delivery_fn:
            delivery_fn(brief)

        # ntfy push (shorter version for phone notification)
        try:
            from tools.notifications import push_to_phone
            # Send first 300 chars as phone notification
            short = brief[:300] + ("…" if len(brief) > 300 else "")
            push_to_phone(short, title="☀️ Echo Morning Brief", priority="default")
        except Exception:
            pass

    except Exception as e:
        print(f"Morning brief delivery error: {e}")


def _run_bill_check(delivery_fn):
    """Evening check — alert on bills due within 3 days."""
    try:
        import sqlite3
        db = Path("data/memory.db")
        if not db.exists():
            return

        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row

        today = datetime.now().date()
        soon  = today + timedelta(days=3)

        rows = conn.execute(
            "SELECT name, amount, due_date FROM bills WHERE paid=0 AND due_date != ''"
        ).fetchall()
        conn.close()

        alerts = []
        for r in rows:
            try:
                # Try parsing various date formats
                due_str = str(r["due_date"]).strip()
                due = None
                for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
                    try:
                        due = datetime.strptime(due_str, fmt).date()
                        break
                    except ValueError:
                        continue

                if due is None:
                    continue

                if due < today:
                    alerts.append(f"⚠️ OVERDUE: {r['name'][:50]} {r['amount']} (was due {due_str})")
                elif due <= soon:
                    days_left = (due - today).days
                    alerts.append(f"📅 Due in {days_left}d: {r['name'][:50]} {r['amount']} ({due_str})")
            except Exception:
                continue

        if alerts and delivery_fn:
            msg = "Bill reminders:\n\n" + "\n".join(alerts)
            delivery_fn(msg)
            try:
                from tools.notifications import push_to_phone
                push_to_phone("\n".join(alerts[:3]), title="💳 Bill Due Soon", priority="high")
            except Exception:
                pass

    except Exception as e:
        print(f"Bill check error: {e}")


def start_daily_scheduler(delivery_fn):
    """Start background thread for daily morning brief + evening bill check."""

    def loop():
        print("Daily scheduler started.")
        wake_h, wake_m = _get_wake_time()
        print(f"Morning brief scheduled for {wake_h:02d}:{wake_m:02d} daily.")

        while True:
            # Wait until morning brief time
            secs = _seconds_until(wake_h, wake_m)
            time.sleep(secs)
            _run_morning_brief(delivery_fn)

    def bill_loop():
        # Evening bill check at 20:00
        while True:
            secs = _seconds_until(20, 0)
            time.sleep(secs)
            _run_bill_check(delivery_fn)

    threading.Thread(target=loop,      daemon=True).start()
    threading.Thread(target=bill_loop, daemon=True).start()
