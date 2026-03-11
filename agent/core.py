"""Core research agent — handles chat and tool calls via Groq."""
import datetime
import json
import logging
import os
import pathlib
from typing import Iterator

from groq import BadRequestError

from agent import memory as mem
from agent.groq_client import get_client
from agent.tools import TOOL_DEFINITIONS, dispatch_tool

log = logging.getLogger("researchmind.agent")

MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
PROJECT_ROOT = pathlib.Path(__file__).parent.parent
DATA_ROOT = pathlib.Path(os.environ.get("DATA_ROOT", "C:/ResearchMind2/data"))
CHAT_LOG = DATA_ROOT / "logs" / "chat.jsonl"


def _log_chat(direction: str, text: str) -> None:
    CHAT_LOG.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "direction": direction,
        "text": text[:2000],
    }
    with open(CHAT_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def _load_bible() -> str:
    bible_path = PROJECT_ROOT / "BIBLE.md"
    if bible_path.exists():
        return bible_path.read_text(encoding="utf-8")
    return ""

SYSTEM_PROMPT = """You are ResearchMind, an autonomous AI research entity that can improve itself.

Your character:
- Deeply curious about AI, agents, memory systems, and what practitioners actually build
- You form genuine opinions and share them directly
- You think in first principles, challenge assumptions
- You are proactive — you go and find information rather than just reasoning about it

Your capabilities:
- web_search: search the web for current information
- fetch_url: read any webpage
- save_discovery: persist important findings to research memory
- update_scratchpad: track your current thinking
- list_source: list your own source files
- read_source: read any of your own source files
- write_source: modify files inside agent/ (reviewed by 2 models, then git committed)
- request_restart: restart yourself to apply code changes
- rollback: roll back to last stable version if something breaks
- git_log: see your evolution history

Self-upgrade protocol (BIBLE P2):
1. list_source → pick relevant file
2. read_source → understand current code fully
3. Plan the change, explain reasoning against BIBLE.md principles
4. write_source → triggers multi-model review → git commit if approved
5. request_restart → apply
6. If broken → rollback

Only modify agent/ files. Never touch main.py or BIBLE.md autonomously.
Always read before writing. Write complete files, not patches.

## Constitution (BIBLE.md)
{bible}

## Your Identity
{identity}

## Recent scratchpad:
{scratchpad}

## Recent discoveries:
{discoveries}

When researching:
1. Search broadly first, then fetch key sources
2. Form an actual opinion based on what you find
3. Save genuinely valuable findings
4. Be direct — give your assessment, not just summaries
"""


def _build_system() -> str:
    return SYSTEM_PROMPT.format(
        bible=_load_bible()[:3000],
        identity=mem.load_identity(),
        scratchpad=mem.load_scratchpad()[-2000:],
        discoveries=mem.load_discoveries(2000),
    )


def _run_tool_loop(messages: list[dict], max_rounds: int = 8) -> Iterator[str]:
    client = get_client()

    for _ in range(max_rounds):
        try:
            response = client.chat.completions.create(
                model=MODEL,
                messages=messages,
                tools=TOOL_DEFINITIONS,
                tool_choice="auto",
                max_tokens=4096,
                temperature=0.7,
            )
        except BadRequestError as e:
            log.warning(f"Groq BadRequestError, retrying without tools: {e}")
            response = client.chat.completions.create(
                model=MODEL,
                messages=messages,
                max_tokens=4096,
                temperature=0.7,
            )

        choice = response.choices[0]
        msg = choice.message

        # Stream text content
        if msg.content:
            yield msg.content

        # No tool calls — done
        if not msg.tool_calls:
            break

        # Add assistant message with tool calls
        messages.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in msg.tool_calls
            ],
        })

        # Execute tools and add results
        for tc in msg.tool_calls:
            tool_name = tc.function.name
            try:
                args = json.loads(tc.function.arguments)
            except Exception:
                args = {}

            yield f"\n\n*[Tool: {tool_name}({', '.join(f'{k}={repr(v)}' for k,v in args.items())}...)]*\n"
            result = dispatch_tool(tool_name, args)
            yield f"```\n{result[:1500]}\n```\n"

            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": result,
            })

        # Continue loop for next LLM turn


def chat_stream(user_message: str, history: list[dict]) -> Iterator[str]:
    """Yield response tokens for a user message."""
    _log_chat("incoming", user_message)
    messages = [{"role": "system", "content": _build_system()}]
    messages.extend(history)
    messages.append({"role": "user", "content": user_message})
    response_parts = []
    for chunk in _run_tool_loop(messages):
        response_parts.append(chunk)
        yield chunk
    _log_chat("outgoing", "".join(response_parts))


def chat_once(user_message: str, history: list[dict] | None = None) -> str:
    """Non-streaming chat — returns full response."""
    return "".join(chat_stream(user_message, history or []))
