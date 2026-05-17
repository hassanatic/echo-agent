"""
telegram_bot.py — Telegram interface for Echo Agent.
Handles text, voice messages, commands.
Delivery uses direct HTTP — works from any background thread.
"""

import os
import logging
import asyncio
import sqlite3
from pathlib import Path
from telegram import Update
from telegram.ext import (
    ApplicationBuilder, MessageHandler,
    CommandHandler, filters, ContextTypes
)
from typing import Dict, Optional
from core.agent import EchoAgent

logging.basicConfig(format="%(asctime)s [%(levelname)s] %(message)s", level=logging.WARNING)

_agents: Dict[int, EchoAgent] = {}
_app    = None
_loop   = None
DB_PATH = Path("data/memory.db")


def _save_chat_id(chat_id: int):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute(
            "INSERT INTO settings(key,value) VALUES('chat_id',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(chat_id),)
        )


def _load_chat_id() -> Optional[int]:
    try:
        with sqlite3.connect(DB_PATH) as conn:
            row = conn.execute("SELECT value FROM settings WHERE key='chat_id'").fetchone()
            return int(row[0]) if row else None
    except Exception:
        return None


def _get_agent(user_id: int) -> EchoAgent:
    if user_id not in _agents:
        _agents[user_id] = EchoAgent()
    return _agents[user_id]


def deliver(text: str):
    """Send from any background thread via direct HTTP — no asyncio needed."""
    import requests as _req
    chat_id = _load_chat_id()
    token   = os.getenv("TELEGRAM_BOT_TOKEN", "")
    if chat_id and token:
        try:
            _req.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": text},
                timeout=10
            )
        except Exception as e:
            print(f"Telegram delivery error: {e}")
    try:
        from tools.notifications import push_to_phone
        push_to_phone(text, title="⏰ Echo", priority="high")
    except Exception:
        pass


# ── Handlers ──────────────────────────────────────────────────────────────────

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _save_chat_id(update.effective_chat.id)
    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")
    response = _get_agent(update.effective_user.id).chat(update.message.text)
    await update.message.reply_text(response)


async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Voice message → Whisper transcription → Echo response."""
    _save_chat_id(update.effective_chat.id)
    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")
    try:
        voice_file = await context.bot.get_file(update.message.voice.file_id)
        file_bytes = await voice_file.download_as_bytearray()
        from interface.voice import transcribe_telegram_voice
        text = transcribe_telegram_voice(bytes(file_bytes), ".ogg")
        if not text:
            await update.message.reply_text("Didn't catch that — try again?")
            return
        await update.message.reply_text(f"_{text}_", parse_mode="Markdown")
        response = _get_agent(update.effective_user.id).chat(text)
        await update.message.reply_text(response)
    except Exception as e:
        await update.message.reply_text(f"Voice error: {e}")


async def handle_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _save_chat_id(update.effective_chat.id)
    await update.message.reply_text(
        "Hey — I'm Echo, your personal AI agent.\n"
        "I'll learn about you over time and help manage your day.\n\n"
        "What's your name?"
    )


async def handle_tasks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from tools.tasks import list_tasks
    await update.message.reply_text(list_tasks())


async def handle_done(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from tools.tasks import complete_task
    if context.args and context.args[0].isdigit():
        await update.message.reply_text(complete_task(int(context.args[0])))
    else:
        await update.message.reply_text("Usage: /done <task_id>  e.g. /done 3")


async def handle_reminders(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from tools.reminders import list_reminders
    await update.message.reply_text(list_reminders())


async def handle_brief(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from tools.morning_brief import get_morning_brief
    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")
    await update.message.reply_text(get_morning_brief())


async def handle_markpaid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from tools.email_manager import mark_bill_paid
    if not context.args:
        await update.message.reply_text("Usage: /markpaid <part of bill name>")
        return
    await update.message.reply_text(mark_bill_paid(" ".join(context.args)))


async def handle_memory(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from core.memory import get_all_facts
    facts = get_all_facts()
    if not facts:
        await update.message.reply_text("I don't know anything about you yet.")
        return
    lines = [f"*{k}*: {v}" for k, v in facts.items()]
    await update.message.reply_text(
        "What I know about you:\n\n" + "\n".join(lines),
        parse_mode="Markdown"
    )


async def handle_forget(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Usage: /forget <key>  or  /forget all")
        return
    with sqlite3.connect(DB_PATH) as db:
        if context.args[0].lower() == "all":
            db.execute("DELETE FROM facts")
            user_id = update.effective_user.id
            if user_id in _agents:
                del _agents[user_id]
            await update.message.reply_text("Memory wiped. Fresh start.")
        else:
            db.execute("DELETE FROM facts WHERE key=?", (context.args[0].lower(),))
            await update.message.reply_text(f"Forgot: {context.args[0]}")


# ── Startup ───────────────────────────────────────────────────────────────────

async def _post_init(application):
    global _loop
    _loop = asyncio.get_running_loop()

    from tools.reminders import set_delivery as set_reminder_delivery
    set_reminder_delivery(deliver)

    from tools.scheduler import start_daily_scheduler
    start_daily_scheduler(deliver)

    from tools.notifications import set_alert_fn, push_urgent
    set_alert_fn(push_urgent)

    chat_id = _load_chat_id()
    if chat_id:
        try:
            await application.bot.send_message(chat_id=chat_id, text="Echo is online ✓")
        except Exception:
            pass
    print(f"Echo ready. Chat ID: {_load_chat_id()}")


def run_telegram():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise ValueError("TELEGRAM_BOT_TOKEN not set in .env")

    global _app
    _app = ApplicationBuilder().token(token).post_init(_post_init).build()

    _app.add_handler(CommandHandler("start",     handle_start))
    _app.add_handler(CommandHandler("tasks",     handle_tasks))
    _app.add_handler(CommandHandler("done",      handle_done))
    _app.add_handler(CommandHandler("reminders", handle_reminders))
    _app.add_handler(CommandHandler("brief",     handle_brief))
    _app.add_handler(CommandHandler("markpaid",  handle_markpaid))
    _app.add_handler(CommandHandler("memory",    handle_memory))
    _app.add_handler(CommandHandler("forget",    handle_forget))
    _app.add_handler(MessageHandler(filters.VOICE, handle_voice))
    _app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    print("Echo Telegram bot starting...")
    _app.run_polling(drop_pending_updates=True)
