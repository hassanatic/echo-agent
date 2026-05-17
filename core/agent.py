"""
agent.py — Echo Agent core loop with tool calling.

The agent uses a ReAct-style loop:
  1. User sends message
  2. LLM decides: reply directly OR call a tool
  3. If tool called: run it, feed result back to LLM
  4. LLM produces final reply
"""

import os
import json
import re
from core.memory import ShortTermMemory, save_message, init_db, save_fact, get_all_facts
from core.personality import build_system_prompt, get_next_onboarding_question
from core.extractor import extract_facts


# ── Tool definitions (what the LLM can call) ──────────────────────────────────

TOOLS = [
    {
        "name": "add_task",
        "description": "Add a task or to-do item for the user",
        "parameters": {"title": "The task description", "due": "Optional due date"}
    },
    {
        "name": "list_tasks",
        "description": "Show the user's current open tasks",
        "parameters": {}
    },
    {
        "name": "complete_task",
        "description": "Mark a task as done by its ID number",
        "parameters": {"task_id": "The numeric ID of the task"}
    },
    {
        "name": "web_search",
        "description": "Search the web for current information",
        "parameters": {"query": "The search query"}
    },
    {
        "name": "set_reminder",
        "description": "Set a reminder at a specific time",
        "parameters": {"message": "What to remind about", "when": "When (e.g. '5 minutes', '2pm')"}
    },
    {
        "name": "save_fact",
        "description": "Save something important learned about the user to long-term memory",
        "parameters": {"key": "Short identifier e.g. 'job'", "value": "The value"}
    },
    {
        "name": "get_calendar",
        "description": "Get today's calendar events from Apple Calendar",
        "parameters": {}
    },
    {
        "name": "get_week_calendar",
        "description": "Get this week's calendar events",
        "parameters": {}
    },
    {
        "name": "get_emails",
        "description": "Get unread emails from all configured inboxes (Gmail, Outlook, iCloud)",
        "parameters": {}
    },
    {
        "name": "search_emails",
        "description": "Search emails by keyword across all accounts",
        "parameters": {"query": "search term", "days_back": "how many days back to search (default 30)"}
    },
    {
        "name": "get_bills",
        "description": "Show unpaid bills detected from emails",
        "parameters": {}
    },
    {
        "name": "scan_bills",
        "description": "Scan all inboxes for new bills and save them",
        "parameters": {}
    },
    {
        "name": "mark_bill_paid",
        "description": "Mark a bill as paid",
        "parameters": {"name": "partial name of the bill to mark paid"}
    },
    {
        "name": "get_notifications",
        "description": "Show unread phone notifications (WhatsApp, Instagram, missed calls etc)",
        "parameters": {}
    },
    {
        "name": "morning_brief",
        "description": "Generate a full morning summary: calendar, notifications, bills, tasks",
        "parameters": {}
    },
]


def _tools_prompt() -> str:
    """Render tool list into the system prompt."""
    lines = ["You have access to these tools. Call them by responding with JSON in this exact format:",
             '{"tool": "tool_name", "params": {"param": "value"}}',
             "Only use a tool when the user is clearly asking you to do something actionable.",
             "If you don't need a tool, just reply normally in plain text.",
             "NEVER mix tool JSON with plain text in the same response.",
             "",
             "Available tools:"]
    for t in TOOLS:
        params = ", ".join(t["parameters"].keys()) if t["parameters"] else "none"
        lines.append(f'  {t["name"]}({params}) — {t["description"]}')
    return "\n".join(lines)


def _run_tool(name: str, params: dict) -> str:
    """Execute a tool and return its string result."""
    try:
        if name == "add_task":
            from tools.tasks import add_task
            return add_task(params.get("title", ""), params.get("due"))
        elif name == "list_tasks":
            from tools.tasks import list_tasks
            return list_tasks()
        elif name == "complete_task":
            from tools.tasks import complete_task
            return complete_task(int(params.get("task_id", 0)))
        elif name == "web_search":
            from tools.web_search import search
            return search(params.get("query", ""))
        elif name == "set_reminder":
            from tools.reminders import add_reminder, parse_when
            when = parse_when(params.get("when", ""))
            if when:
                return add_reminder(params.get("message", ""), when)
            return "Couldn't understand that time. Try '5 minutes', '2pm', 'tomorrow 9am'."
        elif name == "save_fact":
            save_fact(params.get("key", ""), params.get("value", ""))
            return "Got it — I'll remember that."
        elif name == "get_calendar":
            from tools.calendar import get_todays_events
            return get_todays_events()
        elif name == "get_week_calendar":
            from tools.calendar import get_week_events
            return get_week_events()
        elif name == "get_emails":
            from tools.email_manager import get_unread_emails
            return get_unread_emails()
        elif name == "search_emails":
            from tools.email_manager import search_emails
            return search_emails(params.get("query", ""), int(params.get("days_back", 30)))
        elif name == "get_bills":
            from tools.email_manager import get_unpaid_bills
            return get_unpaid_bills()
        elif name == "scan_bills":
            from tools.email_manager import scan_emails_for_bills
            return scan_emails_for_bills()
        elif name == "mark_bill_paid":
            from tools.email_manager import mark_bill_paid
            return mark_bill_paid(params.get("name", ""))
        elif name == "get_notifications":
            from tools.notifications import get_notification_summary
            return get_notification_summary()
        elif name == "morning_brief":
            from tools.morning_brief import get_morning_brief
            return get_morning_brief()
        else:
            return f"Unknown tool: {name}"
    except Exception as e:
        return f"Tool error: {e}"


def _parse_tool_call(text: str):
    """
    Try to extract a tool call JSON from LLM response.
    Returns (tool_name, params) or (None, None).
    """
    text = text.strip()
    # Look for JSON block
    start = text.find("{")
    end = text.rfind("}") + 1
    if start == -1 or end == 0:
        return None, None
    try:
        obj = json.loads(text[start:end])
        if "tool" in obj and "params" in obj:
            return obj["tool"], obj["params"]
    except json.JSONDecodeError:
        pass
    return None, None


# ── LLM setup ─────────────────────────────────────────────────────────────────

def _get_llm():
    """
    Returns a callable: llm(messages) -> str
    Priority: DeepSeek → Groq → Gemini → Ollama (local)
    """
    deepseek_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    groq_key     = os.getenv("GROQ_API_KEY",     "").strip()
    gemini_key   = os.getenv("GEMINI_API_KEY",   "").strip()
    ollama_model = os.getenv("OLLAMA_MODEL", "llama3.1:8b")

    if deepseek_key:
        from openai import OpenAI
        client = OpenAI(api_key=deepseek_key, base_url="https://api.deepseek.com")
        def call_deepseek(messages):
            resp = client.chat.completions.create(
                model="deepseek-chat",
                messages=messages,
                max_tokens=1024,
            )
            return resp.choices[0].message.content
        print("LLM: DeepSeek V3")
        return call_deepseek

    if groq_key:
        from groq import Groq
        client = Groq(api_key=groq_key)
        def call_groq(messages):
            resp = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=messages,
                max_tokens=1024,
            )
            return resp.choices[0].message.content
        print("LLM: Groq Llama 3.3 70B")
        return call_groq

    if gemini_key:
        from google import genai as google_genai
        client = google_genai.Client(api_key=gemini_key)
        GEMINI_MODELS = ["gemini-2.0-flash-lite", "gemini-2.0-flash", "gemini-2.5-flash"]
        def call_gemini(messages):
            system_msg = next((m["content"] for m in messages if m["role"] == "system"), "")
            history = []
            for m in messages:
                if m["role"] == "system":
                    continue
                role = "user" if m["role"] == "user" else "model"
                history.append({"role": role, "parts": [{"text": m["content"]}]})
            if system_msg and history and history[0]["role"] == "user":
                history[0]["parts"][0]["text"] = f"{system_msg}\n\n{history[0]['parts'][0]['text']}"
            last  = history[-1]["parts"][0]["text"]
            prior = history[:-1]
            for model_name in GEMINI_MODELS:
                try:
                    chat = client.chats.create(model=model_name, history=prior)
                    return chat.send_message(last).text
                except Exception as e:
                    if any(x in str(e).lower() for x in ["quota", "rate", "unavailable", "503", "429"]):
                        continue
                    raise
            # Gemini all failed — fall back to Ollama
            import ollama as _ollama
            return _ollama.chat(model=ollama_model, messages=messages)["message"]["content"]
        print("LLM: Gemini (with Ollama fallback)")
        return call_gemini

    # Default: Ollama local
    try:
        import ollama
        def call_ollama(messages):
            return ollama.chat(model=ollama_model, messages=messages)["message"]["content"]
        print(f"LLM: Ollama {ollama_model}")
        return call_ollama
    except Exception:
        raise RuntimeError(
            "No LLM configured. Add DEEPSEEK_API_KEY, GROQ_API_KEY, or GEMINI_API_KEY to .env\n"
            "Or install Ollama: https://ollama.com"
        )


# ── Direct intent interceptors (bypass LLM for time-sensitive actions) ────────

_REMINDER_RE = re.compile(
    r"(?:remind\s+(?:me\s+)?|set\s+a?\s*reminder\s+(?:for\s+)?)(?:in\s+)?(.+?)(?:\s+to\s+(.+))?$",
    re.IGNORECASE
)

def _try_direct_reminder(user_message: str):
    """
    Directly parse and set a reminder without relying on the LLM.
    Returns a response string if handled, None otherwise.
    """
    msg = user_message.strip().lower()
    if not any(w in msg for w in ["remind", "reminder", "alert me", "notify me"]):
        return None

    from tools.reminders import parse_when, add_reminder

    # Extract time expression and optional task
    m = _REMINDER_RE.search(user_message)
    if not m:
        return None

    time_str = m.group(1).strip() if m.group(1) else ""
    task_str = m.group(2).strip() if m.group(2) else "reminder"

    # Clean up common filler words from time_str
    for filler in ["in", "after", "about", "at", "for"]:
        time_str = re.sub(rf"^\s*{filler}\s+", "", time_str, flags=re.IGNORECASE)

    when = parse_when(time_str)
    if not when:
        return None

    result = add_reminder(task_str, when)
    return f"Done — {result}"


# ── Agent class ────────────────────────────────────────────────────────────────

class EchoAgent:
    def __init__(self):
        init_db()
        self.stm = ShortTermMemory(max_messages=20)
        self.llm = _get_llm()
        self._onboarding_key = None

    def chat(self, user_message: str) -> str:
        """
        Main entry point. Handles onboarding, tool calling, and normal chat.
        Returns the final response string.
        """
        # ── Onboarding: save previous answer, ask next question ──
        if self._onboarding_key:
            save_fact(self._onboarding_key, user_message.strip())
            self._onboarding_key = None

        next_q = get_next_onboarding_question()
        if next_q:
            key, question = next_q
            self._onboarding_key = key
            return question

        # ── Direct interceptors (bypass LLM for these) ───────────
        direct = _try_direct_reminder(user_message)
        if direct:
            self.stm.add("user", user_message)
            self.stm.add("assistant", direct)
            save_message("user", user_message)
            save_message("assistant", direct)
            return direct

        # ── Build messages ────────────────────────────────────────
        system = build_system_prompt() + "\n\n" + _tools_prompt()
        messages = [{"role": "system", "content": system}]
        messages += self.stm.get()
        messages.append({"role": "user", "content": user_message})

        # ── LLM call (with tool loop, max 3 iterations) ───────────
        final_response = ""
        for _ in range(3):
            raw = self.llm(messages)
            tool_name, params = _parse_tool_call(raw)

            if tool_name:
                # Run the tool
                tool_result = _run_tool(tool_name, params)
                # Feed result back so LLM can form a natural reply
                messages.append({"role": "assistant", "content": raw})
                messages.append({
                    "role": "user",
                    "content": f"Tool result for {tool_name}: {tool_result}\n\nNow reply to the user naturally based on this result."
                })
            else:
                # Plain text response — we're done
                final_response = raw
                break
        else:
            final_response = "Done."

        # ── Save to memory ────────────────────────────────────────
        self.stm.add("user", user_message)
        self.stm.add("assistant", final_response)
        save_message("user", user_message)
        save_message("assistant", final_response)

        # ── Auto-extract facts from this exchange ─────────────────
        new_facts = extract_facts(
            user_message, final_response,
            self.llm, get_all_facts()
        )
        for key, value in new_facts:
            save_fact(key, value)

        return final_response
