"""
telegram_bot.py — Telegram interface for Echo Agent.

Each Telegram user_id gets a fully isolated EchoAgent instance.
Reminders are delivered back as Telegram messages.

Setup:
  1. Message @BotFather on Telegram → /newbot → copy the token
  2. Set TELEGRAM_BOT_TOKEN in .env
  3. Run: python main.py --telegram
  4. Find your bot on Telegram and say hi
"""

import os
import logging
import asyncio
from telegram import Update
from telegram.ext import (
    ApplicationBuilder, MessageHandler,
    CommandHandler, filters, ContextTypes
)
from typing import Dict
from core.agent import EchoAgent
from tools.reminders import set_delivery

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(message)s",
    level=logging.WARNING
)

# One agent per Telegram user — fully isolated memory
_agents: Dict[int, EchoAgent] = {}
_app = None  # set when bot starts


def _get_agent(user_id: int) -> EchoAgent:
    if user_id not in _agents:
        _agents[user_id] = EchoAgent()
    return _agents[user_id]


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user_text = update.message.text

    # Show typing indicator
    await context.bot.send_chat_action(
        chat_id=update.effective_chat.id,
        action="typing"
    )

    agent = _get_agent(user_id)
    response = agent.chat(user_text)
    await update.message.reply_text(response)


async def handle_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Hey — I'm Echo, your personal AI agent.\n"
        "I'll learn about you over time and help manage your day.\n\n"
        "Let's start — what's your name?"
    )


async def handle_done(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Mark a task done: /done 3"""
    user_id = update.effective_user.id
    agent = _get_agent(user_id)
    args = context.args
    if args and args[0].isdigit():
        response = agent.chat(f"mark task {args[0]} as done")
    else:
        response = "Usage: /done <task_id>  — e.g. /done 3"
    await update.message.reply_text(response)


async def handle_tasks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/tasks — show open tasks"""
    user_id = update.effective_user.id
    agent = _get_agent(user_id)
    response = agent.chat("show me my tasks")
    await update.message.reply_text(response)


async def handle_memory(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/memory — show everything Echo knows about the user"""
    from core.memory import get_all_facts
    facts = get_all_facts()
    if not facts:
        await update.message.reply_text("I don't know anything about you yet.")
        return
    lines = [f"*{k}*: {v}" for k, v in facts.items()]
    await update.message.reply_text(
        "Here's what I know about you:\n\n" + "\n".join(lines),
        parse_mode="Markdown"
    )


async def handle_forget(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/forget <key> — delete a specific fact, or 'all' to wipe everything"""
    from core.memory import get_all_facts
    import sqlite3
    from pathlib import Path

    args = context.args
    if not args:
        await update.message.reply_text(
            "Usage:\n/forget <key> — forget one fact\n/forget all — wipe everything"
        )
        return

    db = sqlite3.connect(Path("data/memory.db"))
    if args[0].lower() == "all":
        db.execute("DELETE FROM facts")
        db.commit()
        db.close()
        # Clear the agent so it re-onboards
        user_id = update.effective_user.id
        if user_id in _agents:
            del _agents[user_id]
        await update.message.reply_text("Memory wiped. Starting fresh.")
    else:
        key = args[0].lower()
        db.execute("DELETE FROM facts WHERE key=?", (key,))
        db.commit()
        db.close()
        await update.message.reply_text(f"Forgot: {key}")


def run_telegram():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise ValueError(
            "TELEGRAM_BOT_TOKEN not set.\n"
            "1. Message @BotFather on Telegram\n"
            "2. Send /newbot and follow the steps\n"
            "3. Paste the token into .env"
        )

    global _app
    _app = ApplicationBuilder().token(token).build()

    # Wire up reminder delivery to send Telegram messages
    # We need a user_id to send to — stored after first message
    _last_user: dict = {}

    original_handle = handle_message
    async def handle_and_track(update: Update, context: ContextTypes.DEFAULT_TYPE):
        _last_user["id"] = update.effective_user.id
        _last_user["chat_id"] = update.effective_chat.id
        await original_handle(update, context)

    def deliver_reminder(text: str):
        if "chat_id" in _last_user and _app:
            asyncio.run_coroutine_threadsafe(
                _app.bot.send_message(chat_id=_last_user["chat_id"], text=text),
                _app.bot.loop if hasattr(_app.bot, 'loop') else asyncio.get_event_loop()
            )
        else:
            print(text)  # fallback

    set_delivery(deliver_reminder)

    _app.add_handler(CommandHandler("start", handle_start))
    _app.add_handler(CommandHandler("tasks", handle_tasks))
    _app.add_handler(CommandHandler("done", handle_done))
    _app.add_handler(CommandHandler("memory", handle_memory))
    _app.add_handler(CommandHandler("forget", handle_forget))
    _app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND, handle_and_track
    ))

    print("Echo Telegram bot is running. Open Telegram and message your bot.")
    print("Press Ctrl+C to stop.\n")
    _app.run_polling(drop_pending_updates=True)
