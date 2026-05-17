"""
email_manager.py — multi-account email reader for Echo.

Supports any number of accounts simultaneously:
  - Gmail (imap.gmail.com)
  - Outlook / Hotmail / Live (outlook.office365.com)
  - Apple Mail / iCloud (imap.mail.me.com)
  - Any standard IMAP server

Configuration in .env — add as many accounts as you want:

  EMAIL_ACCOUNTS=[
    {"name":"Gmail","address":"you@gmail.com","password":"app_password","server":"imap.gmail.com"},
    {"name":"Outlook","address":"you@outlook.com","password":"app_password","server":"outlook.office365.com"},
    {"name":"iCloud","address":"you@icloud.com","password":"app_password","server":"imap.mail.me.com"}
  ]

All passwords must be APP PASSWORDS, not your real login password.
How to generate:
  Gmail:   myaccount.google.com → Security → 2-Step → App Passwords
  Outlook: account.microsoft.com → Security → Advanced → App passwords
  iCloud:  appleid.apple.com → Sign-In & Security → App-Specific Passwords
"""

import imaplib
import email
import os
import re
import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from email.header import decode_header
from typing import List, Dict, Optional

DB_PATH = Path("data/memory.db")

# Known IMAP servers for auto-detection
KNOWN_SERVERS = {
    "gmail.com":      {"imap": "imap.gmail.com",           "smtp": "smtp.gmail.com",          "port": 993},
    "googlemail.com": {"imap": "imap.gmail.com",           "smtp": "smtp.gmail.com",          "port": 993},
    "outlook.com":    {"imap": "outlook.office365.com",    "smtp": "smtp.office365.com",      "port": 993},
    "hotmail.com":    {"imap": "outlook.office365.com",    "smtp": "smtp.office365.com",      "port": 993},
    "live.com":       {"imap": "outlook.office365.com",    "smtp": "smtp.office365.com",      "port": 993},
    "icloud.com":     {"imap": "imap.mail.me.com",         "smtp": "smtp.mail.me.com",        "port": 993},
    "me.com":         {"imap": "imap.mail.me.com",         "smtp": "smtp.mail.me.com",        "port": 993},
    "mac.com":        {"imap": "imap.mail.me.com",         "smtp": "smtp.mail.me.com",        "port": 993},
    "yahoo.com":      {"imap": "imap.mail.yahoo.com",      "smtp": "smtp.mail.yahoo.com",     "port": 993},
}


# ── Account loading ────────────────────────────────────────────────────────────

def _get_accounts() -> List[Dict]:
    """Load all configured email accounts from .env."""
    accounts = []

    # Simple per-account variables — easiest to configure
    simple = [
        ("Gmail",   "GMAIL_ADDRESS",   "GMAIL_PASSWORD"),
        ("Outlook", "OUTLOOK_ADDRESS", "OUTLOOK_PASSWORD"),
        ("iCloud",  "ICLOUD_ADDRESS",  "ICLOUD_PASSWORD"),
    ]
    for name, addr_key, pwd_key in simple:
        addr = os.getenv(addr_key, "").strip()
        pwd  = os.getenv(pwd_key,  "").strip()
        if addr and pwd:
            domain = addr.split("@")[-1].lower()
            server_info = KNOWN_SERVERS.get(domain, {})
            accounts.append({
                "name":    name,
                "address": addr,
                "password": pwd,
                "server":  server_info.get("imap", "imap.gmail.com"),
                "smtp":    server_info.get("smtp", "smtp.gmail.com"),
                "port":    server_info.get("port", 993),
            })

    # Also support JSON EMAIL_ACCOUNTS for advanced users / extra accounts
    raw = os.getenv("EMAIL_ACCOUNTS", "").strip()
    if raw and raw.startswith("["):
        try:
            extras = json.loads(raw)
            for acc in extras:
                addr = acc.get("address", "").strip()
                if not addr:
                    continue
                # Skip if already added via simple vars
                if any(a["address"] == addr for a in accounts):
                    continue
                domain = addr.split("@")[-1].lower()
                info = KNOWN_SERVERS.get(domain, {})
                acc.setdefault("server", info.get("imap", "imap.gmail.com"))
                acc.setdefault("smtp",   info.get("smtp",  "smtp.gmail.com"))
                acc.setdefault("port",   info.get("port",  993))
                accounts.append(acc)
        except json.JSONDecodeError:
            pass

    return accounts


def _connect(account: Dict) -> tuple:
    """Connect to an IMAP server. Returns (connection, error_string)."""
    try:
        mail = imaplib.IMAP4_SSL(account["server"], account.get("port", 993))
        mail.login(account["address"], account["password"])
        return mail, None
    except imaplib.IMAP4.error as e:
        return None, f"Auth failed for {account.get('name','?')}: {e}"
    except Exception as e:
        return None, f"Connection failed for {account.get('name','?')}: {e}"


# ── Email parsing helpers ──────────────────────────────────────────────────────

def _decode_str(h) -> str:
    if not h:
        return ""
    parts = decode_header(h)
    result = []
    for part, enc in parts:
        if isinstance(part, bytes):
            result.append(part.decode(enc or "utf-8", errors="ignore"))
        else:
            result.append(str(part))
    return " ".join(result).strip()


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
    return body[:3000]


def _parse_message(msg_data: bytes, account_name: str) -> Optional[Dict]:
    """Parse a raw email into a clean dict."""
    try:
        msg = email.message_from_bytes(msg_data)
        return {
            "account":  account_name,
            "subject":  _decode_str(msg["Subject"])[:120],
            "sender":   _decode_str(msg["From"])[:100],
            "date":     msg["Date"] or "",
            "body":     _get_body(msg),
        }
    except Exception:
        return None


# ── Core email operations ──────────────────────────────────────────────────────

def get_unread_emails(max_per_account: int = 5) -> str:
    """Fetch unread emails from all configured accounts."""
    accounts = _get_accounts()
    if not accounts:
        return _config_help()

    all_summaries = []
    errors = []

    for acc in accounts:
        mail, err = _connect(acc)
        if err:
            errors.append(err)
            continue

        try:
            mail.select("INBOX")
            _, data = mail.search(None, "UNSEEN")
            ids = data[0].split()
            total = len(ids)

            if not ids:
                all_summaries.append(f"[{acc['name']}] No unread emails.")
                mail.logout()
                continue

            recent = ids[-max_per_account:]
            lines = [f"[{acc['name']}] {total} unread — most recent:"]

            for uid in reversed(recent):
                _, msg_data = mail.fetch(uid, "(RFC822)")
                parsed = _parse_message(msg_data[0][1], acc["name"])
                if parsed:
                    lines.append(f"  From: {parsed['sender']}")
                    lines.append(f"  Subject: {parsed['subject']}")
                    lines.append("")

            all_summaries.append("\n".join(lines))
            mail.logout()

        except Exception as e:
            errors.append(f"{acc['name']}: {e}")
            try:
                mail.logout()
            except Exception:
                pass

    result = "\n\n".join(all_summaries)
    if errors:
        result += "\n\nErrors:\n" + "\n".join(f"  • {e}" for e in errors)
    return result or "No email accounts configured."


def search_emails(query: str, days_back: int = 30, max_results: int = 5) -> str:
    """Search emails across all accounts."""
    accounts = _get_accounts()
    if not accounts:
        return _config_help()

    results = []
    query_upper = query.upper()

    for acc in accounts:
        mail, err = _connect(acc)
        if err:
            continue
        try:
            mail.select("INBOX")
            since = (datetime.now() - timedelta(days=days_back)).strftime("%d-%b-%Y")

            # Try subject search first, then full text
            _, data = mail.search(None, f'SINCE {since} SUBJECT "{query}"')
            ids = data[0].split()

            if not ids:
                _, data = mail.search(None, f'SINCE {since} TEXT "{query}"')
                ids = data[0].split()

            for uid in ids[-max_results:]:
                _, msg_data = mail.fetch(uid, "(RFC822)")
                parsed = _parse_message(msg_data[0][1], acc["name"])
                if parsed:
                    results.append(
                        f"[{acc['name']}] {parsed['subject']}\n"
                        f"  From: {parsed['sender']} | {parsed['date'][:16]}"
                    )

            mail.logout()
        except Exception:
            try:
                mail.logout()
            except Exception:
                pass

    if not results:
        return f"No emails found matching '{query}'."
    return f"Found {len(results)} emails matching '{query}':\n\n" + "\n\n".join(results)


def send_email(to: str, subject: str, body: str, account_name: str = None) -> str:
    """Send an email. Uses first account by default, or specify account_name."""
    import smtplib
    from email.mime.text import MIMEText

    accounts = _get_accounts()
    if not accounts:
        return _config_help()

    # Pick account
    acc = None
    if account_name:
        for a in accounts:
            if a["name"].lower() == account_name.lower():
                acc = a
                break
    if not acc:
        acc = accounts[0]

    domain = acc["address"].split("@")[-1].lower()
    smtp_info = KNOWN_SERVERS.get(domain, {})
    smtp_server = acc.get("smtp", smtp_info.get("smtp", "smtp.gmail.com"))

    try:
        msg = MIMEText(body)
        msg["Subject"] = subject
        msg["From"] = acc["address"]
        msg["To"] = to

        with smtplib.SMTP(smtp_server, 587) as smtp:
            smtp.starttls()
            smtp.login(acc["address"], acc["password"])
            smtp.send_message(msg)
        return f"Email sent to {to} via {acc['name']}."
    except Exception as e:
        return f"Failed to send: {e}"


# ── Bill detection ─────────────────────────────────────────────────────────────

BILL_KEYWORDS = [
    "invoice", "bill", "payment due", "amount due", "due date",
    "statement", "subscription", "receipt", "direct debit",
    "your payment", "payment confirmation", "renewal", "overdue",
    "lasku", "maksu", "eräpäivä",   # Finnish
    "factura", "pago",               # Spanish
    "rechnung", "zahlung",           # German
]

AMOUNT_RE = re.compile(r"[\$€£]\s?[\d,]+\.?\d*|\d+[\.,]\d{2}\s?(?:EUR|USD|GBP|€|\$|£)", re.IGNORECASE)
DATE_RE   = re.compile(
    r"\b(\d{1,2}[\/\-\.]\d{1,2}[\/\-\.]\d{2,4}"
    r"|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{2,4})\b",
    re.IGNORECASE
)


def _init_bills_table():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS bills (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                name      TEXT,
                amount    TEXT,
                due_date  TEXT,
                paid      INTEGER DEFAULT 0,
                account   TEXT,
                source    TEXT,
                created   TEXT
            )
        """)


def scan_emails_for_bills(days_back: int = 30) -> str:
    """
    Scan all accounts for bill emails using server-side search.
    Only downloads emails that match bill keywords — fast even with large inboxes.
    """
    _init_bills_table()
    accounts = _get_accounts()
    if not accounts:
        return _config_help()

    total_found = 0
    total_checked = 0

    # Search terms sent to the IMAP server — no need to download everything
    SEARCH_TERMS = [
        "invoice", "bill", "payment due", "statement",
        "subscription", "receipt", "renewal", "direct debit",
        "amount due", "your order", "lasku", "maksu",
    ]

    for acc in accounts:
        mail, err = _connect(acc)
        if err:
            continue
        try:
            mail.select("INBOX")
            since = (datetime.now() - timedelta(days=days_back)).strftime("%d-%b-%Y")

            matched_ids = set()
            for term in SEARCH_TERMS:
                try:
                    # Search subject first (fast)
                    _, data = mail.search(None, f'SINCE {since} SUBJECT "{term}"')
                    for uid in data[0].split():
                        matched_ids.add(uid)
                except Exception:
                    continue

            total_checked += len(matched_ids)

            for uid in matched_ids:
                try:
                    _, msg_data = mail.fetch(uid, "(RFC822)")
                    parsed = _parse_message(msg_data[0][1], acc["name"])
                    if not parsed:
                        continue

                    amount   = (AMOUNT_RE.findall(parsed["subject"] + " " + parsed["body"][:500]) or [""])[0]
                    due_date = (DATE_RE.findall(parsed["subject"] + " " + parsed["body"][:500]) or [""])[0]

                    with sqlite3.connect(DB_PATH) as conn:
                        exists = conn.execute(
                            "SELECT id FROM bills WHERE name=? AND account=?",
                            (parsed["subject"][:100], acc["name"])
                        ).fetchone()
                        if not exists:
                            conn.execute(
                                "INSERT INTO bills (name, amount, due_date, account, source, created) VALUES (?,?,?,?,?,?)",
                                (parsed["subject"][:100], amount, str(due_date),
                                 acc["name"], parsed["sender"][:100], datetime.utcnow().isoformat())
                            )
                            total_found += 1
                except Exception:
                    continue

            mail.logout()
        except Exception:
            try:
                mail.logout()
            except Exception:
                pass

    return f"Scanned {total_checked} matching emails across {len(accounts)} account(s) — found {total_found} new bills."


def get_unpaid_bills() -> str:
    """Return all unpaid bills sorted by due date."""
    _init_bills_table()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT name, amount, due_date, account FROM bills WHERE paid=0 ORDER BY due_date"
        ).fetchall()

    if not rows:
        return "No unpaid bills tracked. Say 'scan my emails for bills' to find them."

    lines = ["Unpaid bills:"]
    for r in rows:
        amt  = f" ({r['amount']})"     if r["amount"]   else ""
        due  = f" — due {r['due_date']}" if r["due_date"] else ""
        acct = f" [{r['account']}]"    if r["account"]  else ""
        lines.append(f"  • {r['name'][:70]}{amt}{due}{acct}")
    return "\n".join(lines)


def mark_bill_paid(bill_name_fragment: str) -> str:
    """Mark a bill as paid by partial name match."""
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            "SELECT id, name FROM bills WHERE paid=0 AND name LIKE ?",
            (f"%{bill_name_fragment}%",)
        ).fetchall()
        if not rows:
            return f"No unpaid bill matching '{bill_name_fragment}'."
        for row in rows:
            conn.execute("UPDATE bills SET paid=1 WHERE id=?", (row[0],))
        names = ", ".join(r[1][:40] for r in rows)
        return f"Marked as paid: {names}"


def list_accounts() -> str:
    """Show which email accounts are configured."""
    accounts = _get_accounts()
    if not accounts:
        return _config_help()
    lines = ["Configured email accounts:"]
    for acc in accounts:
        server = acc.get("server", "auto-detect")
        lines.append(f"  • {acc['name']} ({acc['address']}) — {server}")
    return "\n".join(lines)


# ── Setup helper ───────────────────────────────────────────────────────────────

def _config_help() -> str:
    return """No email accounts configured.

Add this to your .env file:

EMAIL_ACCOUNTS=[
  {"name":"Gmail","address":"you@gmail.com","password":"your_app_password"},
  {"name":"Outlook","address":"you@outlook.com","password":"your_app_password"}
]

Use App Passwords (not your real password):
  Gmail:   myaccount.google.com → Security → App Passwords
  Outlook: account.microsoft.com → Security → App passwords
  iCloud:  appleid.apple.com → App-Specific Passwords"""
