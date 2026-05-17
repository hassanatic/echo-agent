"""
gmail.py — email reader supporting Gmail and Outlook via IMAP.

Works with:
  - Gmail: enable IMAP + use App Password (not your real password)
  - Outlook: enable IMAP in settings + use App Password
  - iCloud Mail: enable IMAP + generate app-specific password

Set in .env:
  EMAIL_ADDRESS=you@gmail.com
  EMAIL_PASSWORD=your_app_password   (NOT your real password)
  EMAIL_IMAP_SERVER=imap.gmail.com   (or outlook.office365.com / imap.mail.me.com)
  EMAIL_IMAP_PORT=993
"""

import imaplib
import email
import os
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from email.header import decode_header

DB_PATH = Path("data/memory.db")

# ── IMAP connection ────────────────────────────────────────────────────────────

def _get_imap():
    addr = os.getenv("EMAIL_ADDRESS", "").strip()
    pwd = os.getenv("EMAIL_PASSWORD", "").strip()
    server = os.getenv("EMAIL_IMAP_SERVER", "imap.gmail.com").strip()
    port = int(os.getenv("EMAIL_IMAP_PORT", "993"))

    if not addr or not pwd:
        return None, "EMAIL_ADDRESS or EMAIL_PASSWORD not set in .env"

    try:
        mail = imaplib.IMAP4_SSL(server, port)
        mail.login(addr, pwd)
        return mail, None
    except Exception as e:
        return None, str(e)


def _decode_header_str(h) -> str:
    if not h:
        return ""
    parts = decode_header(h)
    result = []
    for part, enc in parts:
        if isinstance(part, bytes):
            result.append(part.decode(enc or "utf-8", errors="ignore"))
        else:
            result.append(str(part))
    return " ".join(result)


def _get_body(msg) -> str:
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                try:
                    body = part.get_payload(decode=True).decode("utf-8", errors="ignore")
                    break
                except Exception:
                    pass
    else:
        try:
            body = msg.get_payload(decode=True).decode("utf-8", errors="ignore")
        except Exception:
            pass
    return body[:2000]


# ── Unread email summary ───────────────────────────────────────────────────────

def get_unread_emails(max_results: int = 10) -> str:
    mail, err = _get_imap()
    if err:
        return f"Email not configured: {err}"

    try:
        mail.select("INBOX")
        _, data = mail.search(None, "UNSEEN")
        ids = data[0].split()

        if not ids:
            return "No unread emails."

        ids = ids[-max_results:]  # most recent
        summaries = []

        for uid in reversed(ids):
            _, msg_data = mail.fetch(uid, "(RFC822)")
            msg = email.message_from_bytes(msg_data[0][1])
            subject = _decode_header_str(msg["Subject"])
            sender = _decode_header_str(msg["From"])
            summaries.append(f"  From: {sender[:40]}\n  Subject: {subject[:80]}")

        mail.logout()
        total = len(data[0].split())
        return f"{total} unread emails. Most recent:\n\n" + "\n\n".join(summaries)
    except Exception as e:
        return f"Email error: {e}"


# ── Bill detection ─────────────────────────────────────────────────────────────

BILL_KEYWORDS = [
    "invoice", "bill", "payment due", "amount due", "due date",
    "statement", "subscription", "receipt", "charge", "renewal",
    "your order", "payment confirmation", "direct debit"
]

AMOUNT_PATTERN = re.compile(r"[\$€£]\s?[\d,]+\.?\d*|\d+[\.,]\d{2}\s?(?:EUR|USD|GBP|€|\$|£)")
DATE_PATTERN = re.compile(
    r"\b(\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{2,4}|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4})\b",
    re.IGNORECASE
)


def _init_bills_table():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS bills (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                name      TEXT,
                amount    TEXT,
                due_date  TEXT,
                paid      INTEGER DEFAULT 0,
                source    TEXT,
                created   TEXT
            )
        """)


def _is_bill_email(subject: str, body: str) -> bool:
    text = f"{subject} {body}".lower()
    return any(kw in text for kw in BILL_KEYWORDS)


def _extract_amount(text: str) -> str:
    matches = AMOUNT_PATTERN.findall(text)
    return matches[0] if matches else ""


def _extract_due_date(text: str) -> str:
    matches = DATE_PATTERN.findall(text)
    return matches[0] if matches else ""


def scan_emails_for_bills(days_back: int = 30) -> str:
    """Scan recent emails for bills and save them to the bills table."""
    _init_bills_table()
    mail, err = _get_imap()
    if err:
        return f"Email not configured: {err}"

    try:
        mail.select("INBOX")
        since = (datetime.now() - timedelta(days=days_back)).strftime("%d-%b-%Y")
        _, data = mail.search(None, f'SINCE {since}')
        ids = data[0].split()

        found = 0
        for uid in ids:
            _, msg_data = mail.fetch(uid, "(RFC822)")
            msg = email.message_from_bytes(msg_data[0][1])
            subject = _decode_header_str(msg["Subject"])
            sender = _decode_header_str(msg["From"])
            body = _get_body(msg)

            if _is_bill_email(subject, body):
                amount = _extract_amount(f"{subject} {body}")
                due_date = _extract_due_date(f"{subject} {body}")

                with sqlite3.connect(DB_PATH) as conn:
                    # Avoid duplicates
                    exists = conn.execute(
                        "SELECT id FROM bills WHERE name=? AND amount=?",
                        (subject[:100], amount)
                    ).fetchone()
                    if not exists:
                        conn.execute(
                            "INSERT INTO bills (name, amount, due_date, source, created) VALUES (?,?,?,?,?)",
                            (subject[:100], amount, due_date, sender[:100], datetime.utcnow().isoformat())
                        )
                        found += 1

        mail.logout()
        return f"Scanned {len(ids)} emails — found {found} new bills."
    except Exception as e:
        return f"Bill scan error: {e}"


def get_unpaid_bills() -> str:
    """Return all unpaid bills."""
    _init_bills_table()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT name, amount, due_date FROM bills WHERE paid=0 ORDER BY due_date"
        ).fetchall()

    if not rows:
        return "No unpaid bills tracked."

    lines = ["Unpaid bills:"]
    for r in rows:
        due = f" — due {r['due_date']}" if r["due_date"] else ""
        amt = f" ({r['amount']})" if r["amount"] else ""
        lines.append(f"  • {r['name'][:60]}{amt}{due}")
    return "\n".join(lines)


def send_email(to: str, subject: str, body: str) -> str:
    """Send an email via SMTP."""
    import smtplib
    from email.mime.text import MIMEText

    addr = os.getenv("EMAIL_ADDRESS", "").strip()
    pwd = os.getenv("EMAIL_PASSWORD", "").strip()
    server = os.getenv("EMAIL_SMTP_SERVER", "smtp.gmail.com").strip()
    port = int(os.getenv("EMAIL_SMTP_PORT", "587"))

    if not addr or not pwd:
        return "EMAIL_ADDRESS or EMAIL_PASSWORD not set in .env"

    try:
        msg = MIMEText(body)
        msg["Subject"] = subject
        msg["From"] = addr
        msg["To"] = to

        with smtplib.SMTP(server, port) as smtp:
            smtp.starttls()
            smtp.login(addr, pwd)
            smtp.send_message(msg)
        return f"Email sent to {to}"
    except Exception as e:
        return f"Failed to send email: {e}"
