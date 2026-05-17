"""
calendar.py — multi-source calendar reader.

Supports:
  - Outlook for Mac (via AppleScript) — auto-detected
  - Apple Calendar (.ics files) — auto-detected
  - Google Calendar — needs GOOGLE_CALENDAR_ID + credentials (future)

Echo tries all available sources and merges results.
"""

import subprocess
import os
import glob
from datetime import date, timedelta, datetime
from pathlib import Path


# ── Source detection ──────────────────────────────────────────────────────────

def _has_outlook() -> bool:
    result = subprocess.run(
        ["osascript", "-e", 'tell application "System Events" to return exists process "Microsoft Outlook"'],
        capture_output=True, text=True, timeout=5
    )
    return "true" in result.stdout.lower()


def _has_apple_calendar() -> bool:
    base = Path.home() / "Library" / "Calendars"
    return base.exists() and len(glob.glob(str(base / "**" / "*.ics"), recursive=True)) > 0


# ── Outlook for Mac (AppleScript) ─────────────────────────────────────────────

def _run_applescript(script: str) -> str:
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=15
        )
        return result.stdout.strip()
    except Exception as e:
        return f"error: {e}"


def _outlook_events_today() -> list:
    script = '''
tell application "Microsoft Outlook"
    set theDate to current date
    set startOfDay to theDate - (time of theDate)
    set endOfDay to startOfDay + (23 * hours) + (59 * minutes)
    set todayEvents to every calendar event whose start time >= startOfDay and start time <= endOfDay
    set output to ""
    repeat with e in todayEvents
        set d to start time of e
        set h to hours of d as integer
        set m to minutes of d as integer
        if m < 10 then set mStr to "0" & m else set mStr to m as string
        set timeStr to h & ":" & mStr
        set output to output & timeStr & "|" & (subject of e) & "\n"
    end repeat
    return output
end tell
'''
    raw = _run_applescript(script)
    if not raw or "error" in raw.lower():
        return []
    events = []
    for line in raw.strip().split("\n"):
        if "|" in line:
            parts = line.split("|", 1)
            events.append({"time": parts[0].strip(), "title": parts[1].strip(), "source": "Outlook"})
    return events


def _outlook_events_week() -> list:
    script = '''
tell application "Microsoft Outlook"
    set theDate to current date
    set startOfDay to theDate - (time of theDate)
    set endOfWeek to startOfDay + (7 * days)
    set weekEvents to every calendar event whose start time >= startOfDay and start time <= endOfWeek
    set output to ""
    repeat with e in weekEvents
        set d to start time of e
        set dayNum to day of d as integer
        set monNum to month of d as integer
        set h to hours of d as integer
        set m to minutes of d as integer
        if m < 10 then set mStr to "0" & m else set mStr to m as string
        set output to output & dayNum & "/" & monNum & " " & h & ":" & mStr & "|" & (subject of e) & "\n"
    end repeat
    return output
end tell
'''
    raw = _run_applescript(script)
    if not raw or "error" in raw.lower():
        return []
    events = []
    for line in raw.strip().split("\n"):
        if "|" in line:
            parts = line.split("|", 1)
            events.append({"time": parts[0].strip(), "title": parts[1].strip(), "source": "Outlook"})
    return events


# ── Apple Calendar (.ics) ─────────────────────────────────────────────────────

def _apple_calendar_events(target_date: date) -> list:
    try:
        from icalendar import Calendar
        import recurring_ical_events
    except ImportError:
        return []

    base = Path.home() / "Library" / "Calendars"
    ics_files = glob.glob(str(base / "**" / "*.ics"), recursive=True)
    events = []

    for path in ics_files:
        try:
            with open(path, "rb") as f:
                cal = Calendar.from_ical(f.read())
            for e in recurring_ical_events.of(cal).at(target_date):
                summary = str(e.get("SUMMARY", "Untitled"))
                dtstart = e.get("DTSTART")
                time_str = "All day"
                if dtstart:
                    dt = dtstart.dt
                    if isinstance(dt, datetime):
                        time_str = dt.strftime("%H:%M")
                events.append({"time": time_str, "title": summary, "source": "Apple Calendar"})
        except Exception:
            continue

    return events


# ── Google Calendar (stub — ready when credentials added) ─────────────────────

def _google_calendar_events(target_date: date) -> list:
    creds_path = os.getenv("GOOGLE_CREDENTIALS_PATH", "")
    cal_id = os.getenv("GOOGLE_CALENDAR_ID", "primary")

    if not creds_path or not Path(creds_path).exists():
        return []

    try:
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        creds = Credentials.from_authorized_user_file(creds_path)
        service = build("calendar", "v3", credentials=creds)

        start = datetime.combine(target_date, datetime.min.time()).isoformat() + "Z"
        end = datetime.combine(target_date + timedelta(days=1), datetime.min.time()).isoformat() + "Z"

        result = service.events().list(
            calendarId=cal_id, timeMin=start, timeMax=end,
            singleEvents=True, orderBy="startTime"
        ).execute()

        events = []
        for item in result.get("items", []):
            start_raw = item["start"].get("dateTime", item["start"].get("date", ""))
            time_str = "All day"
            if "T" in start_raw:
                time_str = start_raw[11:16]
            events.append({"time": time_str, "title": item.get("summary", "Untitled"), "source": "Google Calendar"})
        return events
    except Exception:
        return []


# ── Public API ────────────────────────────────────────────────────────────────

def _format_events(events: list, label: str) -> str:
    if not events:
        return f"No events {label}."
    events.sort(key=lambda x: x["time"])
    today_str = date.today().strftime("%A, %d %B %Y")
    lines = [f"Schedule for {label} ({today_str}):"]
    for e in events:
        src = f" [{e['source']}]" if len(set(ev['source'] for ev in events)) > 1 else ""
        lines.append(f"  {e['time']:>8}  {e['title']}{src}")
    return "\n".join(lines)


def get_todays_events() -> str:
    today = date.today()
    events = []

    if _has_outlook():
        events += _outlook_events_today()
    if _has_apple_calendar():
        events += _apple_calendar_events(today)
    events += _google_calendar_events(today)

    if not events and not _has_outlook() and not _has_apple_calendar():
        return "No calendar connected. Outlook for Mac or Apple Calendar needed."

    return _format_events(events, "today")


def get_week_events() -> str:
    today = date.today()
    events = []

    if _has_outlook():
        events += _outlook_events_week()

    if _has_apple_calendar():
        for i in range(7):
            events += _apple_calendar_events(today + timedelta(days=i))

    for i in range(7):
        events += _google_calendar_events(today + timedelta(days=i))

    return _format_events(events, "this week")


def create_event(title: str, start: str, end: str) -> str:
    if _has_outlook():
        script = f'''
tell application "Microsoft Outlook"
    make new calendar event with properties {{subject:"{title}", start time:date "{start}", end time:date "{end}"}}
    return "created"
end tell
'''
        result = _run_applescript(script)
        if "created" in result:
            return f"Event created in Outlook: {title}"
        return f"Could not create event: {result}"
    return "No calendar app available to create event."
