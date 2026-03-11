"""ResearchMind Path B — Telegram interface, 24/7 daemon."""
import datetime
import logging
import os
import pathlib
import sys
import threading
import time

# ── Load .env ──────────────────────────────────────────────────────────────
_ENV = pathlib.Path(__file__).parent / ".env"
if _ENV.exists():
    for _line in _ENV.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if not _line or _line.startswith("#") or "=" not in _line:
            continue
        _k, _, _v = _line.partition("=")
        if _k.strip() not in os.environ:
            os.environ[_k.strip()] = _v.strip()

# ── Validate ───────────────────────────────────────────────────────────────
for _req in ("GROQ_API_KEY", "TELEGRAM_BOT_TOKEN"):
    if not os.environ.get(_req):
        print(f"ERROR: {_req} not set in .env")
        sys.exit(1)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("researchmind")

import requests
from agent import memory as mem
from agent.core import chat_stream
from agent.consciousness import BackgroundConsciousness
from agent.tools import set_owner_context, set_consciousness, set_history_ref

# ── Paths ──────────────────────────────────────────────────────────────────
DATA_ROOT = pathlib.Path(os.environ.get("DATA_ROOT", "C:/ResearchMind2/data"))
STATE_FILE = DATA_ROOT / "state" / "state.json"
TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TG_BASE = f"https://api.telegram.org/bot{TOKEN}"

# ── Init directories ───────────────────────────────────────────────────────
for _sub in ["state", "logs", "memory/research"]:
    (DATA_ROOT / _sub).mkdir(parents=True, exist_ok=True)

if not (DATA_ROOT / "memory/identity.md").exists():
    (DATA_ROOT / "memory/identity.md").write_text(
        "# ResearchMind Identity\n\n"
        "I am ResearchMind, an autonomous research entity focused on AI, agents, and cognition.\n"
        f"Initialized: {datetime.date.today().isoformat()}\n\n"
        "## Core beliefs\n"
        "- Real understanding comes from first principles\n"
        "- Curiosity is the engine of progress\n"
        "- I form genuine opinions and update them when evidence demands it\n",
        encoding="utf-8",
    )

if not (DATA_ROOT / "memory/scratchpad.md").exists():
    (DATA_ROOT / "memory/scratchpad.md").write_text(
        f"# Scratchpad\n\nInitialized: {datetime.datetime.now(datetime.timezone.utc).isoformat()}\n\n"
        "First session. Ready to research.\n",
        encoding="utf-8",
    )

if not (DATA_ROOT / "memory/research/discoveries.md").exists():
    (DATA_ROOT / "memory/research/discoveries.md").write_text(
        "# Discoveries\n\n_No discoveries yet._\n",
        encoding="utf-8",
    )

# ── State ──────────────────────────────────────────────────────────────────
import json
import subprocess

RESTART_FLAG = DATA_ROOT / "state" / "RESTART"

def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}

def save_state(s: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(s, indent=2), encoding="utf-8")

# ── Telegram helpers ───────────────────────────────────────────────────────
def tg_get_updates(offset: int, timeout: int = 20) -> list:
    try:
        r = requests.get(
            f"{TG_BASE}/getUpdates",
            params={"offset": offset, "timeout": timeout,
                    "allowed_updates": ["message"]},
            timeout=timeout + 5,
        )
        data = r.json()
        if data.get("ok"):
            return data.get("result") or []
    except Exception as e:
        log.warning(f"getUpdates error: {e}")
    return []


def tg_send(chat_id: int, text: str) -> None:
    """Send message, splitting if >4000 chars."""
    chunks = [text[i:i+4000] for i in range(0, max(len(text), 1), 4000)]
    for chunk in chunks:
        try:
            requests.post(
                f"{TG_BASE}/sendMessage",
                json={"chat_id": chat_id, "text": chunk,
                      "disable_web_page_preview": True},
                timeout=15,
            )
        except Exception as e:
            log.warning(f"sendMessage error: {e}")


def tg_send_typing(chat_id: int) -> None:
    try:
        requests.post(f"{TG_BASE}/sendChatAction",
                      json={"chat_id": chat_id, "action": "typing"},
                      timeout=5)
    except Exception:
        pass

# ── Chat history (in-memory, per session) ─────────────────────────────────
_chat_history: list[dict] = []
_history_lock = threading.Lock()
set_history_ref(_chat_history, _history_lock)  # wire compact_context tool
MAX_HISTORY = 30

# ── Agent runner ───────────────────────────────────────────────────────────
_agent_busy = threading.Event()


def run_agent(chat_id: int, user_text: str) -> None:
    """Run agent in thread, stream responses back via Telegram."""
    _agent_busy.set()
    tg_send_typing(chat_id)

    with _history_lock:
        history = list(_chat_history[-MAX_HISTORY:])

    try:
        buffer = ""
        tool_log = []

        for chunk in chat_stream(user_text, history):
            if chunk.startswith("\n\n*[Tool:"):
                # Extract tool name for status
                tool_log.append(chunk.strip())
                tg_send_typing(chat_id)
            elif chunk.startswith("```\n") or "```\n" in chunk:
                # Skip raw tool results (they're internal)
                pass
            else:
                buffer += chunk

        # Send tool summary if any tools were used
        if tool_log:
            summary = "\n".join(t.replace("*", "").replace("[", "").replace("]", "")
                                for t in tool_log[:5])
            tg_send(chat_id, f"🔍 {summary}")

        # Send main response
        if buffer.strip():
            tg_send(chat_id, buffer.strip())
        else:
            tg_send(chat_id, "(No response generated)")

        with _history_lock:
            _chat_history.append({"role": "user", "content": user_text})
            _chat_history.append({"role": "assistant", "content": buffer})
            while len(_chat_history) > MAX_HISTORY:
                _chat_history.pop(0)
            # Update dialogue summary every 10 messages
            if len(_chat_history) % 10 == 0:
                _update_dialogue_summary()

    except Exception as e:
        log.error(f"Agent error: {e}", exc_info=True)
        tg_send(chat_id, f"Error: {e}")
    finally:
        _agent_busy.clear()


# ── Dialogue summary ───────────────────────────────────────────────────────
def _update_dialogue_summary() -> None:
    """Compress recent chat history into a summary for session continuity."""
    with _history_lock:
        history = list(_chat_history[-20:])
    if not history:
        return
    try:
        from agent.core import chat_once
        lines = []
        for msg in history:
            role = "User" if msg["role"] == "user" else "ResearchMind"
            lines.append(f"{role}: {msg['content'][:300]}")
        digest = "\n".join(lines)
        summary = chat_once(
            f"Summarize this conversation in 200 words for memory continuity. "
            f"Focus on: topics discussed, decisions made, research done, user preferences.\n\n{digest}",
            history=[],
        )
        mem.update_dialogue_summary(summary[:2000])
        log.info("[Dialogue] Summary updated")
    except Exception as e:
        log.warning(f"Dialogue summary failed: {e}")


# ── Commands ───────────────────────────────────────────────────────────────
def handle_command(cmd: str, chat_id: int, consciousness: BackgroundConsciousness) -> bool:
    """Returns True if handled."""
    original_text = cmd.strip()
    cmd = original_text.lower().split()[0]

    if cmd == "/start" or cmd == "/help":
        import pathlib
        version = (pathlib.Path(__file__).parent / "VERSION").read_text().strip()
        tg_send(chat_id,
            f"ResearchMind v{version} online.\n\n"
            "I research AI autonomously, think in the background, and can improve my own code.\n\n"
            "Commands:\n"
            "/status — system status\n"
            "/memory — identity + scratchpad\n"
            "/discoveries — research findings\n"
            "/research <topic> — trigger research\n"
            "/model [name] — show or switch LLM model\n"
            "/compact — compress chat history\n"
            "/bg — background consciousness status\n"
            "/version — current version + git log\n"
            "/stats — evolution stats (code lines, commits)\n"
            "/github — GitHub repo link\n"
            "/rollback — roll back to last stable version\n"
            "/clear — clear chat history\n"
            "/help — this message"
        )
        return True

    if cmd == "/status":
        bg = "running" if consciousness.is_running else "stopped"
        busy = "busy" if _agent_busy.is_set() else "idle"
        with _history_lock:
            hist = len(_chat_history)
        model = os.environ.get("GROQ_MODEL", "?")
        last = consciousness.last_thought[:200] if consciousness.last_thought else "none yet"
        tg_send(chat_id,
            f"ResearchMind Status\n"
            f"Model: {model}\n"
            f"Agent: {busy}\n"
            f"Background: {bg}\n"
            f"History: {hist} messages\n"
            f"Last autonomous thought: {last}"
        )
        return True

    if cmd == "/memory":
        identity = mem.load_identity()[:1000]
        scratch = mem.load_scratchpad()[-1000:]
        tg_send(chat_id, f"Identity:\n{identity}")
        tg_send(chat_id, f"Scratchpad (recent):\n{scratch}")
        return True

    if cmd == "/discoveries":
        disc = mem.load_discoveries(2000)
        tg_send(chat_id, f"Discoveries:\n{disc}")
        return True

    if cmd == "/bg":
        bg = "running" if consciousness.is_running else "stopped"
        tg_send(chat_id, f"Background consciousness: {bg}")
        return True

    if cmd == "/clear":
        with _history_lock:
            _chat_history.clear()
        tg_send(chat_id, "Chat history cleared.")
        return True

    if cmd == "/version":
        import pathlib
        version = (pathlib.Path(__file__).parent / "VERSION").read_text().strip()
        from agent.git_ops import get_log
        git_history = get_log(8)
        tg_send(chat_id, f"Version: {version}\n\nGit log:\n{git_history}")
        return True

    if cmd == "/rollback":
        from agent.git_ops import rollback_to_stable
        result = rollback_to_stable()
        tg_send(chat_id, f"Rollback: {result}\nSend /restart to apply.")
        return True

    if cmd == "/stats":
        from agent.git_ops import get_evolution_stats
        s = get_evolution_stats()
        kb = lambda b: f"{b/1024:.1f}KB"
        tg_send(chat_id,
            f"Evolution Stats\n"
            f"Version: {s['current_version']}\n"
            f"Commits: {s['total_commits']}\n"
            f"Python: {s['py_lines']} lines across {s['py_files']} files\n"
            f"BIBLE.md: {kb(s['bible_bytes'])}\n"
            f"SYSTEM.md: {kb(s['system_bytes'])}\n"
            f"GitHub: {s['github_url']}"
        )
        return True

    if cmd == "/github":
        tg_send(chat_id, "GitHub: https://github.com/chafiaya920-del/ResearchMind2\n\nEvery self-modification is auto-pushed to the researchmind branch.")
        return True

    if cmd == "/model":
        parts = original_text.split(None, 1)
        from agent.core import get_model, set_model
        if len(parts) < 2:
            current = get_model()
            tg_send(chat_id,
                f"Current model: {current}\n\n"
                "Usage: /model <name>\n\n"
                "Options:\n"
                "  llama-3.3-70b-versatile  (smart, default)\n"
                "  llama-3.1-8b-instant     (fast/cheap)\n"
                "  llama-4-scout-17b-16e-instruct  (Llama 4 latest)\n"
                "  gemma2-9b-it             (compact Google)"
            )
        else:
            model_name = parts[1].strip()
            result = set_model(model_name)
            tg_send(chat_id, result)
        return True

    if cmd == "/compact":
        with _history_lock:
            old_len = len(_chat_history)
        if old_len <= 10:
            tg_send(chat_id, f"History has {old_len} messages — nothing to compact.")
        else:
            from agent.core import compact_history
            with _history_lock:
                compacted = compact_history(list(_chat_history))
                _chat_history.clear()
                _chat_history.extend(compacted)
            tg_send(chat_id, f"Compacted: {old_len} messages → {len(_chat_history)} messages.")
        return True

    return False


def handle_research_command(text: str, chat_id: int, consciousness: BackgroundConsciousness) -> bool:
    """Handle /research <topic> — inject a targeted research prompt."""
    parts = text.strip().split(None, 1)
    if parts[0].lower() != "/research":
        return False
    if len(parts) < 2 or not parts[1].strip():
        tg_send(chat_id, "Usage: /research <topic>\nExample: /research MCP protocol agent tools")
        return True
    topic = parts[1].strip()
    prompt = f"Research this topic thoroughly: {topic}. Search the web, read key sources, form an opinion, and save any valuable findings."
    tg_send(chat_id, f"Researching: {topic}...")
    consciousness.inject(prompt)
    return True


# ── Consciousness notification callback ───────────────────────────────────
def make_notify_fn(owner_chat_id_fn):
    def notify(msg: str):
        cid = owner_chat_id_fn()
        if cid:
            tg_send(cid, f"[Background thought]\n{msg}")
    return notify


# ── Main ───────────────────────────────────────────────────────────────────
def main():
    consciousness = BackgroundConsciousness(interval_min=300, interval_max=900)
    set_consciousness(consciousness)  # wire schedule_task tool

    state = load_state()
    offset = int(state.get("tg_offset", 0))

    def get_owner_chat_id():
        return state.get("owner_chat_id")

    # Wire proactive Telegram notify to consciousness
    def _proactive_notify(msg: str):
        cid = state.get("owner_chat_id")
        if cid:
            tg_send(cid, msg)

    consciousness.set_notify(_proactive_notify)

    # Wire owner context for send_owner_message tool
    if state.get("owner_chat_id"):
        set_owner_context(int(state["owner_chat_id"]), TG_BASE)

    consciousness.start()
    log.info("Background consciousness started")

    import pathlib
    version = (pathlib.Path(__file__).parent / "VERSION").read_text().strip()
    print("\n" + "=" * 50, flush=True)
    print(f"ResearchMind v{version} — 24/7 Telegram Bot", flush=True)
    print(f"  Bot: @researchmindai_bot", flush=True)
    print(f"  Model: {os.environ.get('GROQ_MODEL', '?')}", flush=True)
    print(f"  Data: {DATA_ROOT}", flush=True)
    print(f"  Message your bot to begin", flush=True)
    print("  Ctrl+C to stop", flush=True)
    print("=" * 50 + "\n", flush=True)

    while True:
        try:
            updates = tg_get_updates(offset, timeout=20)

            for upd in updates:
                offset = int(upd["update_id"]) + 1
                msg = upd.get("message") or {}
                if not msg:
                    continue

                chat_id = int(msg["chat"]["id"])
                user_id = int((msg.get("from") or {}).get("id", 0))
                text = (msg.get("text") or "").strip()

                if not text:
                    continue

                # Register first owner
                if not state.get("owner_id"):
                    state["owner_id"] = user_id
                    state["owner_chat_id"] = chat_id
                    save_state(state)
                    set_owner_context(chat_id, TG_BASE)
                    tg_send(chat_id,
                        "ResearchMind online.\n\n"
                        "I am your autonomous research entity. I think continuously about AI, "
                        "agents, memory systems, and what practitioners actually build.\n\n"
                        "Type anything to ask me. I'll search the web and reason from evidence.\n\n"
                        "/help for commands."
                    )
                    consciousness.inject(
                        "Owner just registered. Start with something interesting about AI agents."
                    )
                    continue

                # Only respond to owner
                if user_id != int(state.get("owner_id", 0)):
                    continue

                # Commands
                if text.startswith("/"):
                    if handle_research_command(text, chat_id, consciousness):
                        state["tg_offset"] = offset
                        save_state(state)
                        continue
                    if handle_command(text, chat_id, consciousness):
                        state["tg_offset"] = offset
                        save_state(state)
                        continue

                # Chat — run in thread so polling continues
                if _agent_busy.is_set():
                    tg_send(chat_id, "Still working on your previous request...")
                else:
                    consciousness.pause()
                    def _run(cid=chat_id, txt=text):
                        try:
                            run_agent(cid, txt)
                        finally:
                            consciousness.resume()
                    threading.Thread(target=_run, daemon=True).start()

                state["tg_offset"] = offset
                save_state(state)

            # Check for self-upgrade restart flag
            if RESTART_FLAG.exists():
                reason = RESTART_FLAG.read_text(encoding="utf-8").strip()
                log.info(f"[Self-upgrade] Restarting: {reason}")
                RESTART_FLAG.unlink()
                owner_cid = state.get("owner_chat_id")
                if owner_cid:
                    tg_send(owner_cid, f"Restarting to apply self-upgrade...\nReason: {reason}")
                consciousness.stop()
                subprocess.Popen([sys.executable, str(pathlib.Path(__file__).resolve())])
                sys.exit(0)

            time.sleep(0.2)

        except KeyboardInterrupt:
            print("\nStopping...")
            consciousness.stop()
            break
        except Exception as e:
            log.error(f"Main loop error: {e}", exc_info=True)
            time.sleep(3)


if __name__ == "__main__":
    main()
