"""
morning_brief.py — generates a daily summary for Echo to deliver each morning.

Combines: calendar, unread notifications, unpaid bills, open tasks.
Triggered automatically at wake_time or when user says "good morning".
"""

from datetime import datetime


def get_morning_brief() -> str:
    """Compile a full morning summary from all sources."""
    sections = []
    now = datetime.now()
    sections.append(f"Good morning. It's {now.strftime('%A, %d %B')}.\n")

    # Calendar
    try:
        from tools.calendar import get_todays_events
        cal = get_todays_events()
        sections.append(f"SCHEDULE\n{cal}")
    except Exception as e:
        sections.append(f"SCHEDULE\nCould not load calendar: {e}")

    # Notifications
    try:
        from tools.notifications import get_notification_summary, mark_all_read
        notifs = get_notification_summary()
        sections.append(f"NOTIFICATIONS\n{notifs}")
        mark_all_read()
    except Exception as e:
        sections.append(f"NOTIFICATIONS\nCould not load: {e}")

    # Unpaid bills
    try:
        from tools.email_manager import get_unpaid_bills
        bills = get_unpaid_bills()
        if "No unpaid" not in bills:
            sections.append(f"BILLS\n{bills}")
    except Exception:
        pass

    # Open tasks
    try:
        from tools.tasks import list_tasks
        tasks = list_tasks()
        sections.append(f"TASKS\n{tasks}")
    except Exception as e:
        pass

    return "\n\n".join(sections)
