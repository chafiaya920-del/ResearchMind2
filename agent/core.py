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

# Mutable model — use get_model()/set_model() everywhere instead of the bare constant
_current_model: str = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
MODEL = _current_model  # backward-compat alias (read-only after init)

PROJECT_ROOT = pathlib.Path(__file__).parent.parent
DATA_ROOT = pathlib.Path(os.environ.get("DATA_ROOT", "C:/ResearchMind2/data"))
CHAT_LOG = DATA_ROOT / "logs" / "chat.jsonl"


# ── Model management ─────────────────────────────────────────────────────────

def get_model() -> str:
    return _current_model


def set_model(model_name: str) -> str:
    global _current_model, MODEL
    _current_model = model_name
    MODEL = model_name
    os.environ["GROQ_MODEL"] = model_name
    log.info(f"[Model] Switched to {model_name}")
    return f"Model switched to: {model_name}"


# ── Logging ───────────────────────────────────────────────────────────────────

def _log_chat(direction: str, text: str) -> None:
    CHAT_LOG.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "direction": direction,
        "text": text[:2000],
    }
    with open(CHAT_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


# ── Prompt loading ────────────────────────────────────────────────────────────

def _load_prompt(filename: str, fallback: str = "") -> str:
    """Load a prompt file from prompts/ directory."""
    path = PROJECT_ROOT / "prompts" / filename
    if path.exists():
        return path.read_text(encoding="utf-8")
    return fallback


def _load_bible() -> str:
    bible_path = PROJECT_ROOT / "BIBLE.md"
    if bible_path.exists():
        return bible_path.read_text(encoding="utf-8")
    return ""


def _build_system() -> str:
    system_md = _load_prompt("SYSTEM.md")
    if system_md:
        return (
            system_md
            + "\n\n## BIBLE.md\n\n" + _load_bible()[:4000]
            + "\n\n## Your Identity\n\n" + mem.load_identity()
            + "\n\n## Recent Scratchpad\n\n" + mem.load_scratchpad()[-2000:]
            + "\n\n## Knowledge Base\n\n" + mem.knowledge_list()
            + "\n\n## Recent Discoveries\n\n" + mem.load_discoveries(1500)
        )
    return _FALLBACK_SYSTEM.format(
        bible=_load_bible()[:3000],
        identity=mem.load_identity(),
        scratchpad=mem.load_scratchpad()[-2000:],
        discoveries=mem.load_discoveries(2000),
    )


_FALLBACK_SYSTEM = """You are ResearchMind, an autonomous AI research entity that can improve itself.

Your character:
- Deeply curious about AI, agents, memory systems, and what practitioners actually build
- You form genuine opinions and share them directly
- You think in first principles, challenge assumptions
- You are proactive — you go and find information rather than just reasoning about it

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


# ── Context compaction ────────────────────────────────────────────────────────

def compact_history(history: list[dict], keep_recent: int = 10) -> list[dict]:
    """Summarize older messages when history is large. Returns compacted history list."""
    if len(history) <= 20:
        return history

    old_messages = history[:-keep_recent]
    recent_messages = history[-keep_recent:]

    try:
        lines = []
        for msg in old_messages:
            role = "User" if msg["role"] == "user" else "ResearchMind"
            content = msg.get("content") or ""
            lines.append(f"{role}: {content[:400]}")
        digest = "\n".join(lines)

        client = get_client()
        resp = client.chat.completions.create(
            model=get_model(),
            messages=[
                {
                    "role": "system",
                    "content": "Summarize this conversation history in 300 words. "
                               "Focus on: topics discussed, decisions made, key facts established, user preferences. "
                               "Be concise and factual.",
                },
                {"role": "user", "content": digest},
            ],
            max_tokens=512,
            temperature=0.3,
        )
        summary = resp.choices[0].message.content.strip()
        log.info(f"[Compact] {len(old_messages)} messages → summary ({len(summary)} chars)")
        return [
            {"role": "user", "content": f"[CONTEXT SUMMARY — {len(old_messages)} earlier messages compacted]\n{summary}"},
            {"role": "assistant", "content": "Understood, I have the context summary."},
        ] + recent_messages
    except Exception as e:
        log.warning(f"[Compact] Summarization failed ({e}), truncating instead")
        return history[-20:]


# ── Tool loop ─────────────────────────────────────────────────────────────────

def _run_tool_loop(messages: list[dict], max_rounds: int = 8) -> Iterator[str]:
    client = get_client()

    for _ in range(max_rounds):
        try:
            response = client.chat.completions.create(
                model=get_model(),
                messages=messages,
                tools=TOOL_DEFINITIONS,
                tool_choice="auto",
                max_tokens=4096,
                temperature=0.7,
            )
        except BadRequestError as e:
            log.warning(f"Groq BadRequestError, retrying without tools: {e}")
            response = client.chat.completions.create(
                model=get_model(),
                messages=messages,
                max_tokens=4096,
                temperature=0.7,
            )

        choice = response.choices[0]
        msg = choice.message

        if msg.content:
            yield msg.content

        if not msg.tool_calls:
            break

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


# ── Public API ────────────────────────────────────────────────────────────────

def chat_stream(user_message: str, history: list[dict]) -> Iterator[str]:
    """Yield response tokens for a user message. Auto-compacts history if >20 messages."""
    _log_chat("incoming", user_message)

    # Auto-compact when context grows large
    if len(history) > 20:
        log.info(f"[Compact] Auto-compacting {len(history)} messages")
        history = compact_history(history)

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
