"""
Echo Agent — entry point.
Usage:
    python main.py --cli        # terminal mode
    python main.py --telegram   # Telegram bot (recommended)
"""

import argparse
from dotenv import load_dotenv

load_dotenv()


def main():
    parser = argparse.ArgumentParser(description="Echo Agent")
    parser.add_argument("--cli",      action="store_true", help="Run in terminal mode")
    parser.add_argument("--telegram", action="store_true", help="Run Telegram bot")
    parser.add_argument("--voice",    action="store_true", help="Voice chat on Mac")
    args = parser.parse_args()

    # ── Start reminder scheduler (always) ──────────────────────────────────────
    from tools.reminders import start_scheduler
    start_scheduler()

    # ── Start ntfy subscriber (Android notification forwarding) ────────────────
    from tools.notifications import start_ntfy_subscriber
    start_ntfy_subscriber()

    if args.voice:
        from interface.voice import run_voice_loop
        run_voice_loop()
    elif args.telegram:
        from interface.telegram_bot import run_telegram
        run_telegram()
    else:
        from interface.cli import run_cli
        run_cli()


if __name__ == "__main__":
    main()
