"""
gmail.py — Gmail integration (stub).
Full implementation requires Google OAuth credentials.
See: https://developers.google.com/gmail/api/quickstart/python
"""


def get_unread_emails(max_results: int = 5) -> str:
    """Return unread email summaries."""
    # TODO: implement Gmail API call
    return "Gmail not connected yet. Add your Google credentials to enable this."


def send_email(to: str, subject: str, body: str) -> str:
    """Send an email."""
    # TODO: implement
    return f"Gmail not connected yet. Would send to {to}: {subject}"
