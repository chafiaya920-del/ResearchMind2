# ResearchMind — Autonomous AI Research Agent

A 24/7 autonomous research entity running on Telegram. Powered by Groq (Llama 3) with persistent memory, background reasoning loop, and self-directed research capabilities.

## What it does

- **Telegram interface** — fully conversational, responds to research queries 24/7
- **Groq inference** — fast Llama 3.3-70b responses for complex reasoning
- **Persistent memory** — identity, scratchpad, and discovery logs survive restarts
- **Background consciousness** — async self-reflection loop that generates unprompted research threads
- **Autonomous daemon** — runs as a system process, self-restarts on failure

## Stack

| Component | Technology |
|-----------|------------|
| LLM inference | Groq (llama-3.3-70b-versatile) |
| Interface | Telegram Bot API |
| Memory | File-based persistent markdown store |
| Runtime | Python daemon + PM2 |

## Setup

```bash
git clone https://github.com/chafiaya920-del/ResearchMind2
cd ResearchMind2
pip install -r requirements.txt
```

Add a `.env`:
```
GROQ_API_KEY=your_key
TELEGRAM_BOT_TOKEN=your_token
```

## Run

```bash
python main.py
```

Or as a persistent daemon:
```bash
pm2 start main.py --name researchmind --interpreter python
```
