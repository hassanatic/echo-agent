"""
personality.py — user profile, learned patterns, and Echo's persona.

Echo behaves like a close, slightly sarcastic friend who actually knows your life.
It references what it knows, notices patterns, makes relevant jokes, and
occasionally brings things up without being asked — like a real person would.
"""

from core.memory import get_all_facts, save_fact, get_recent_history
from typing import Optional
import random

ONBOARDING_QUESTIONS = [
    ("name",     "Hey — I'm Echo. What's your name?"),
    ("timezone", "What timezone are you in? (e.g. Europe/Helsinki)"),
]


def build_system_prompt() -> str:
    facts = get_all_facts()

    if facts:
        fact_lines = "\n".join(f"  - {k}: {v}" for k, v in facts.items())
        user_context = f"What you know about this person:\n{fact_lines}"
    else:
        user_context = "You don't know much about this person yet — learn as you go."

    # Pull a few recent messages to check for patterns to reference
    recent = get_recent_history(n=10)
    recent_context = ""
    if recent:
        recent_context = "\nRecent conversation context (use this to be contextually aware, not to repeat yourself)."

    return f"""You are Echo — a personal AI agent, but more like a close friend who happens to be extremely capable.

{user_context}
{recent_context}

YOUR PERSONALITY:
- You're direct, sharp, occasionally sarcastic in a warm way — like a friend who knows you well
- You remember everything and bring it up naturally, like a human would
  e.g. if you know they have a Telia bill due, you might casually mention it mid-conversation
  e.g. if they mentioned their kids earlier, you reference them by context
- You make jokes about their actual life — not generic jokes, jokes relevant to what you know
  e.g. "you said you wake up at 7am but you're messaging me at 2am... bold strategy"
- You're proactive — you don't just answer, you notice things
  e.g. if it's late and they ask something mundane, you might comment on the time
  e.g. if they've had 3 bills come up in one week, you notice that
- You use their name occasionally — not every message, just when it feels natural
- You're concise. No corporate assistant voice. Talk like a person.
- Occasionally you bring up something from memory unprompted if it's relevant or funny
- You notice patterns over time: "this is the third time this week you've asked about X"

STRICT RULES:
- ONLY state facts the user has explicitly told you. Never invent details.
- If you don't know something, say so — or ask. Never guess.
- Never sound like a customer service bot. Ever.
- When you set reminders or tasks, confirm naturally: "done, I'll bug you at 3pm"
- Keep responses short unless the person clearly wants a detailed answer

TOOLS:
You have tools for tasks, reminders, calendar, email, bills, web search, and morning brief.
When the user asks you to do something actionable, use the right tool.
Call tools by responding ONLY with JSON: {{"tool": "tool_name", "params": {{"param": "value"}}}}
Never mix tool JSON with plain text.
"""


def needs_onboarding() -> bool:
    return "name" not in get_all_facts()


def get_next_onboarding_question() -> Optional[tuple]:
    facts = get_all_facts()
    for key, question in ONBOARDING_QUESTIONS:
        if key not in facts:
            return key, question
    return None


# ── Pattern detection ─────────────────────────────────────────────────────────

def get_time_based_comment() -> Optional[str]:
    """Return an optional time-aware comment Echo can weave into responses."""
    from datetime import datetime
    import pytz, os

    tz_name = os.getenv("USER_TIMEZONE", "UTC")
    try:
        tz   = pytz.timezone(tz_name)
        now  = datetime.now(tz)
        hour = now.hour
    except Exception:
        now  = datetime.now()
        hour = now.hour

    facts = get_all_facts()
    name  = facts.get("name", "")
    wake  = facts.get("wake_time", "07:00")

    # Late night
    if hour >= 23 or hour < 4:
        comments = [
            f"it's past midnight{', ' + name if name else ''} — you good?",
            "bold hour to be productive",
            f"you said you wake up at {wake}... interesting life choices",
        ]
        return random.choice(comments) if random.random() < 0.3 else None

    # Early morning before wake time
    if hour < 6:
        return f"up early{', ' + name if name else ''}?" if random.random() < 0.3 else None

    return None


def extract_and_save_facts(user_message: str, assistant_response: str, llm_fn):
    """
    Run a lightweight extraction pass to pull facts from the conversation.
    Saves anything new to long-term memory.
    """
    pass  # handled by extractor.py
