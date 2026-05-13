"""
web_search.py — free web search using DuckDuckGo (no API key needed).
"""

import requests


def search(query: str, max_results: int = 3) -> str:
    """Search DuckDuckGo and return top results as text."""
    try:
        resp = requests.get(
            "https://api.duckduckgo.com/",
            params={"q": query, "format": "json", "no_html": 1, "skip_disambig": 1},
            timeout=8
        )
        data = resp.json()
        results = []

        if data.get("AbstractText"):
            results.append(data["AbstractText"])

        for topic in data.get("RelatedTopics", [])[:max_results]:
            if isinstance(topic, dict) and topic.get("Text"):
                results.append(topic["Text"])

        if not results:
            return f"No results found for: {query}"

        return "\n\n".join(results[:max_results])
    except Exception as e:
        return f"Search failed: {e}"
