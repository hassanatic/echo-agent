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
from core.memory import ShortTermMemory, save_message, init_db, save_fact, get_all_facts
from core.personality import build_system_prompt, get_next_onboarding_question
from core.extractor import extract_facts


# ── Tool definitions (what the LLM can call) ──────────────────────────────────

TOOLS = [
    {
        "name": "add_task",
        "description": "Add a task or to-do item for the user",
        "parameters": {
            "title": "The task description",
            "due": "Optional due date or time (e.g. 'today', 'tomorrow 3pm')"
        }
    },
    {
        "name": "list_tasks",
        "description": "Show the user's current open tasks",
        "parameters": {}
    },
    {
        "name": "complete_task",
        "description": "Mark a task as done by its ID number",
        "parameters": {
            "task_id": "The numeric ID of the task to mark complete"
        }
    },
    {
        "name": "web_search",
        "description": "Search the web for current information",
        "parameters": {
            "query": "The search query"
        }
    },
    {
        "name": "set_reminder",
        "description": "Set a reminder for the user at a specific time",
        "parameters": {
            "message": "What to remind the user about",
            "when": "When to send it (e.g. '5 minutes', '2pm', 'tomorrow 9am')"
        }
    },
    {
        "name": "save_fact",
        "description": "Save something important you learned about the user to long-term memory",
        "parameters": {
            "key": "Short identifier e.g. 'birthday', 'partner_name', 'work_hours'",
            "value": "The value to remember"
        }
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
            return f"Got it — I'll remember that."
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
    Priority: Groq → Gemini → Ollama (local)
    """
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    ollama_model = os.getenv("OLLAMA_MODEL", "llama3.2")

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
        return call_groq

    if gemini_key:
        import google.generativeai as genai
        genai.configure(api_key=gemini_key)
        model = genai.GenerativeModel("gemini-2.0-flash")
        def call_gemini(messages):
            history = []
            for m in messages[1:]:
                role = "user" if m["role"] == "user" else "model"
                history.append({"role": role, "parts": [m["content"]]})
            chat = model.start_chat(history=history[:-1])
            resp = chat.send_message(history[-1]["parts"][0])
            return resp.text
        return call_gemini

    # Default: Ollama local
    try:
        import ollama
        def call_ollama(messages):
            resp = ollama.chat(model=ollama_model, messages=messages)
            return resp["message"]["content"]
        return call_ollama
    except Exception:
        raise RuntimeError(
            "No LLM configured. Set GROQ_API_KEY or GEMINI_API_KEY in .env, "
            "or install Ollama and run: ollama pull llama3.2"
        )


# ── Agent class ───────────────────────────────────────────────────────────────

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
