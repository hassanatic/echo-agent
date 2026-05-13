"""
extractor.py — automatically pulls facts from conversation and saves them.

Runs a lightweight LLM call after each user message to extract anything
worth remembering. Facts are saved to long-term memory silently.
"""

EXTRACTION_PROMPT = """You are a fact extractor. Read this conversation exchange and extract any personal facts about the USER (not the assistant).

Only extract facts that are:
- Explicitly stated by the user (not guessed or implied)
- Worth remembering long-term (name, job, family, preferences, schedule, location, deadlines)
- New information not already in the known facts list

Return a JSON array of {"key": "...", "value": "..."} objects.
Return an empty array [] if nothing new is worth saving.
Keep keys short and lowercase with underscores: e.g. "job", "partner_name", "works_from_home"

Known facts already saved (do NOT re-extract these):
{known_facts}

Conversation:
User: {user_message}
Assistant: {assistant_message}

JSON array only, no explanation:"""


def extract_facts(user_message: str, assistant_message: str, llm_fn, known_facts: dict) -> list:
    """
    Run fact extraction. Returns list of (key, value) tuples to save.
    Safe to call — never raises, returns [] on any error.
    """
    try:
        known_str = ", ".join(f"{k}={v}" for k, v in known_facts.items()) or "none"
        prompt = EXTRACTION_PROMPT.format(
            known_facts=known_str,
            user_message=user_message,
            assistant_message=assistant_message
        )
        raw = llm_fn([{"role": "user", "content": prompt}])

        # Parse JSON from response
        import json
        start = raw.find("[")
        end = raw.rfind("]") + 1
        if start == -1 or end == 0:
            return []

        items = json.loads(raw[start:end])
        results = []
        for item in items:
            if isinstance(item, dict) and "key" in item and "value" in item:
                key = str(item["key"]).strip().lower().replace(" ", "_")
                value = str(item["value"]).strip()
                if key and value and key not in known_facts:
                    results.append((key, value))
        return results
    except Exception:
        return []
