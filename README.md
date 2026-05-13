# Echo Agent

A personal AI agent that learns about you and becomes your private Jarvis.
Each install is fully isolated — your data never leaves your machine.

## Features
- Learns your personality, habits, and preferences over time
- Connects to email, calendar, tasks, and more
- Works via Telegram on phone + laptop
- Runs locally (free, private) or via cloud APIs

## Quick start

```bash
# 1. Clone
git clone https://github.com/YOUR_NAME/echo-agent
cd echo-agent

# 2. Install dependencies
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt

# 3. Set up environment
cp .env.example .env
# Edit .env with your API keys

# 4. Run (CLI mode for testing)
python main.py --cli

# 5. Run (Telegram mode)
python main.py --telegram
```

## LLM options (pick one — both are free)

| Option | Cost | Privacy | Speed |
|--------|------|---------|-------|
| Ollama (local) | Free forever | 100% private | Depends on hardware |
| Groq API | Free tier | Data leaves device | Very fast |
| Gemini API | Free tier | Data leaves device | Fast |

## Project structure

```
echo-agent/
├── core/           # Agent brain
│   ├── agent.py        # Main loop
│   ├── memory.py       # Short + long-term memory
│   ├── planner.py      # Tool selection
│   └── personality.py  # User profile
├── tools/          # Integrations
│   ├── tasks.py
│   ├── calendar.py
│   ├── gmail.py
│   ├── reminders.py
│   └── web_search.py
├── interface/      # How you talk to it
│   ├── cli.py
│   ├── telegram_bot.py
│   └── voice.py
├── data/           # Your private data (gitignored)
└── main.py
```

## Privacy

All user data is stored in `data/` on your local machine and is gitignored.
Nothing is sent to any server unless you configure a cloud LLM API key.
