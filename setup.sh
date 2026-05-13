#!/bin/bash
# Echo Agent — setup script
# Run from the echo-agent folder: bash setup.sh

set -e  # stop on any error

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR"

echo ""
echo "══════════════════════════════════════"
echo "  Echo Agent — setup"
echo "══════════════════════════════════════"
echo ""

# ── 1. Python check ───────────────────────────────────────────────────────────
echo "▸ Checking Python..."
if ! command -v python3 &>/dev/null; then
    echo "  ERROR: python3 not found. Install it from https://python.org"
    exit 1
fi
PYTHON_VERSION=$(python3 --version 2>&1)
echo "  Found: $PYTHON_VERSION"

# ── 2. Virtual environment ────────────────────────────────────────────────────
echo ""
echo "▸ Creating virtual environment..."
if [ -d "venv" ]; then
    echo "  Already exists — skipping"
else
    python3 -m venv venv
    echo "  Created venv/"
fi

# Activate
source venv/bin/activate
echo "  Activated"

# ── 3. Dependencies ───────────────────────────────────────────────────────────
echo ""
echo "▸ Installing dependencies..."
pip install --upgrade pip --quiet
pip install -r requirements.txt --quiet
echo "  All packages installed"

# ── 4. .env file ─────────────────────────────────────────────────────────────
echo ""
echo "▸ Setting up .env..."
if [ -f ".env" ]; then
    echo "  .env already exists — skipping"
else
    cp .env.example .env
    echo "  Created .env from template"
fi

# ── 5. data/ directory ────────────────────────────────────────────────────────
echo ""
echo "▸ Creating data directory..."
mkdir -p data
echo "  data/ ready"

# ── 6. LLM check ─────────────────────────────────────────────────────────────
echo ""
echo "▸ Checking LLM configuration..."

GROQ_KEY=$(grep "^GROQ_API_KEY=" .env | cut -d'=' -f2 | tr -d '[:space:]')
GEMINI_KEY=$(grep "^GEMINI_API_KEY=" .env | cut -d'=' -f2 | tr -d '[:space:]')
OLLAMA_OK=false

if command -v ollama &>/dev/null; then
    OLLAMA_OK=true
fi

if [ -n "$GROQ_KEY" ]; then
    echo "  Groq API key found — will use Groq (fast, free)"
elif [ -n "$GEMINI_KEY" ]; then
    echo "  Gemini API key found — will use Gemini"
elif [ "$OLLAMA_OK" = true ]; then
    echo "  Ollama found — will use local model"
    OLLAMA_MODEL=$(grep "^OLLAMA_MODEL=" .env | cut -d'=' -f2 | tr -d '[:space:]')
    OLLAMA_MODEL=${OLLAMA_MODEL:-llama3.2}
    echo "  Pulling model: $OLLAMA_MODEL (this may take a few minutes first time)..."
    ollama pull "$OLLAMA_MODEL"
else
    echo ""
    echo "  ┌─────────────────────────────────────────────────────┐"
    echo "  │  No LLM configured yet. Do ONE of these:            │"
    echo "  │                                                     │"
    echo "  │  Option A — Groq (free, fast, recommended):         │"
    echo "  │    1. Go to https://console.groq.com                │"
    echo "  │    2. Sign up and create an API key                 │"
    echo "  │    3. Edit .env and set GROQ_API_KEY=your_key       │"
    echo "  │                                                     │"
    echo "  │  Option B — Ollama (free, local, private):          │"
    echo "  │    1. Install from https://ollama.com               │"
    echo "  │    2. Run: ollama pull llama3.2                     │"
    echo "  │                                                     │"
    echo "  │  Then run this script again.                        │"
    echo "  └─────────────────────────────────────────────────────┘"
    echo ""
    echo "  Setup complete — add an LLM key to .env then run:"
    echo "  source venv/bin/activate && python main.py --cli"
    exit 0
fi

# ── 7. Launch ─────────────────────────────────────────────────────────────────
echo ""
echo "══════════════════════════════════════"
echo "  Setup complete. Starting Echo..."
echo "  (Type 'quit' to exit)"
echo "══════════════════════════════════════"
echo ""

python main.py --cli
