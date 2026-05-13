"""
reminders.py — schedule future reminders via APScheduler.
Supports natural language time parsing: '5 minutes', '2pm', 'tomorrow 9am'.
"""

from apscheduler.schedulers.background import BackgroundScheduler
from datetime import datetime, timedelta
import re

scheduler = BackgroundScheduler()
scheduler.start()

_delivery_fn = print  # default: print to terminal


def set_delivery(fn):
    """Set how reminders are delivered. Pass a Telegram send function here."""
    global _delivery_fn
    _delivery_fn = fn


def parse_when(when_str: str):
    """
    Parse a natural language time string into a datetime.
    Examples: '5 minutes', '2 hours', '2pm', 'tomorrow 9am', '30 seconds'
    Returns a datetime or None if unparsable.
    """
    now = datetime.now()
    s = when_str.lower().strip()

    # Relative: X minutes/hours/seconds
    m = re.match(r"(\d+)\s*(second|minute|hour|day)s?", s)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        delta = {"second": timedelta(seconds=n), "minute": timedelta(minutes=n),
                 "hour": timedelta(hours=n), "day": timedelta(days=n)}[unit]
        return now + delta

    # Tomorrow + optional time
    base = now
    if "tomorrow" in s:
        base = now + timedelta(days=1)
        s = s.replace("tomorrow", "").strip()

    # Time like 2pm, 9am, 14:00
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", s)
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2)) if m.group(2) else 0
        meridiem = m.group(3)
        if meridiem == "pm" and hour != 12:
            hour += 12
        elif meridiem == "am" and hour == 12:
            hour = 0
        return base.replace(hour=hour, minute=minute, second=0, microsecond=0)

    return None


def add_reminder(message: str, when: datetime) -> str:
    scheduler.add_job(
        func=lambda: _delivery_fn(f"\n reminder: {message}\n"),
        trigger="date",
        run_date=when,
        id=f"reminder_{when.timestamp()}"
    )
    return f"Reminder set for {when.strftime('%H:%M on %d %b')}: {message}"


def list_reminders() -> str:
    jobs = scheduler.get_jobs()
    if not jobs:
        return "No reminders scheduled."
    return "\n".join(str(j) for j in jobs)
