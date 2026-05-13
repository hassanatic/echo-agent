"""
Echo Agent — entry point.
Usage:
    python main.py --cli        # terminal mode (start here)
    python main.py --telegram   # Telegram bot mode
"""

import argparse
from dotenv import load_dotenv

load_dotenv()


def main():
    parser = argparse.ArgumentParser(description="Echo Agent")
    parser.add_argument("--cli", action="store_true", help="Run in terminal mode")
    parser.add_argument("--telegram", action="store_true", help="Run Telegram bot")
    args = parser.parse_args()

    if args.telegram:
        from interface.telegram_bot import run_telegram
        run_telegram()
    else:
        from interface.cli import run_cli
        run_cli()


if __name__ == "__main__":
    main()
