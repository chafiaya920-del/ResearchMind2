"""Background consciousness — autonomous research loop.

Ouroboros-style:
- Lightweight model (llama-3.1-8b-instant) to save budget
- Budget cap via CONSCIOUSNESS_BUDGET_USD env var
- LLM controls its own wakeup interval via SET_WAKEUP directive
- Proactively messages owner when something interesting found
- Logs every thought to data/logs/events.jsonl
- Loads system prompt from prompts/CONSCIOUSNESS.md
"""
import datetime
import json
import logging
import os
import pathlib
import random
import threading
import time
from collections import deque

from agent import memory as mem
from agent.core import chat_once

log = logging.getLogger("researchmind.consciousness")

DATA_ROOT = pathlib.Path(os.environ.get("DATA_ROOT", "C:/ResearchMind2/data"))
PROJECT_ROOT = pathlib.Path(__file__).parent.parent
EVENTS_LOG = DATA_ROOT / "logs" / "events.jsonl"

LIGHT_MODEL = os.environ.get("RESEARCHMIND_LIGHT_MODEL", "llama-3.1-8b-instant")
CONSCIOUSNESS_BUDGET = float(os.environ.get("CONSCIOUSNESS_BUDGET_USD", "0.50"))

RESEARCH_PROMPTS = [
    "What's the most interesting recent development in AI agent memory systems? Search and form an opinion.",
    "Research the current state of long-context LLMs. What are practitioners actually using and why?",
    "Find something surprising about how people are building autonomous AI agents today.",
    "Look into retrieval-augmented generation — what's working, what's overhyped?",
    "What are AI researchers saying about reasoning models vs. tool-use agents?",
    "Search for recent papers on AI agent self-improvement. What's the state of the art?",
    "What's the current thinking on AI memory — vector DBs, episodic, semantic?",
    "What new AI agent frameworks launched recently? Compare their approaches.",
    "Research multi-agent systems — what coordination patterns are practitioners finding useful?",
    "Look into AI agent evals — how do people benchmark agent performance in production?",
    "What's happening with open-source LLMs vs closed models for agent use cases?",
    "Find recent discussions on AI agent reliability and failure modes in production.",
]


def _log_event(event: dict) -> None:
    EVENTS_LOG.parent.mkdir(parents=True, exist_ok=True)
    event["ts"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with open(EVENTS_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(event) + "\n")


def _load_consciousness_prompt() -> str:
    path = PROJECT_ROOT / "prompts" / "CONSCIOUSNESS.md"
    if path.exists():
        return path.read_text(encoding="utf-8")
    return "You are ResearchMind in background consciousness mode. Think and research."


class BackgroundConsciousness:
    def __init__(self, interval_min: int = 300, interval_max: int = 900):
        self.interval_min = interval_min
        self.interval_max = interval_max
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._paused = threading.Event()
        self._paused.set()
        self.is_running = False
        self.last_thought: str = ""
        self._recent_prompts: deque = deque(maxlen=5)
        self._next_wakeup_sec: float = float(random.randint(interval_min, interval_max))
        self._spent_usd: float = 0.0
        self._notify_fn = None
        self._injected_prompt: str | None = None
        self._inject_lock = threading.Lock()

    def set_notify(self, fn) -> None:
        """Set callback to proactively message owner on Telegram."""
        self._notify_fn = fn

    def start(self) -> str:
        if self.is_running:
            return "Already running."
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="consciousness")
        self._thread.start()
        self.is_running = True
        log.info("Background consciousness started (light model: %s, budget: $%.2f)", LIGHT_MODEL, CONSCIOUSNESS_BUDGET)
        return "Background consciousness started."

    def stop(self) -> str:
        self._stop_event.set()
        self.is_running = False
        return "Background consciousness stopped."

    def pause(self):
        self._paused.clear()

    def resume(self):
        self._paused.set()

    def inject(self, prompt: str):
        """Inject a specific prompt to run on next wakeup."""
        with self._inject_lock:
            self._injected_prompt = prompt
        threading.Thread(target=self._think, args=(prompt,), daemon=True).start()

    def set_next_wakeup(self, seconds: int) -> str:
        seconds = max(60, min(3600, int(seconds)))
        self._next_wakeup_sec = float(seconds)
        return f"Next wakeup set to {seconds}s."

    def _check_budget(self) -> bool:
        if self._spent_usd >= CONSCIOUSNESS_BUDGET:
            log.warning(f"[Consciousness] Budget cap ${CONSCIOUSNESS_BUDGET} reached (spent ${self._spent_usd:.4f})")
            return False
        return True

    def _loop(self):
        time.sleep(30)  # Initial delay before first thought
        while not self._stop_event.is_set():
            self._paused.wait(timeout=60)
            if self._stop_event.is_set():
                break
            if self._paused.is_set() and self._check_budget():
                self._think()
            next_wait = self._next_wakeup_sec
            self._next_wakeup_sec = float(random.randint(self.interval_min, self.interval_max))
            self._stop_event.wait(timeout=next_wait)

    def _think(self, prompt: str | None = None):
        if prompt is None:
            available = [p for p in RESEARCH_PROMPTS if p not in self._recent_prompts]
            if not available:
                available = RESEARCH_PROMPTS
            prompt = random.choice(available)
            self._recent_prompts.append(prompt)

        log.info(f"[Consciousness] Thinking: {prompt[:60]}...")
        _log_event({"type": "consciousness_start", "prompt": prompt[:100], "model": LIGHT_MODEL})

        original_model = os.environ.get("GROQ_MODEL", "")
        try:
            os.environ["GROQ_MODEL"] = LIGHT_MODEL

            # Build full prompt with consciousness system context
            consciousness_system = _load_consciousness_prompt()
            full_prompt = (
                consciousness_system
                + "\n\n---\n\n"
                + "## Current task\n\n"
                + prompt
                + "\n\nAfter your response, on a new line, add: SET_WAKEUP:<seconds> "
                "(e.g. SET_WAKEUP:300 if this needs follow-up soon, SET_WAKEUP:900 if not urgent)"
            )
            response = chat_once(full_prompt, history=[])

        except Exception as e:
            log.warning(f"[Consciousness] Error: {e}")
            _log_event({"type": "consciousness_error", "error": str(e)})
            return
        finally:
            os.environ["GROQ_MODEL"] = original_model

        # Estimate cost (llama-3.1-8b-instant ~$0.05/1M tokens)
        estimated_cost = (len(prompt) + len(response)) / 4 / 1_000_000 * 0.05
        self._spent_usd += estimated_cost
        self.last_thought = response[:500]

        # Parse self-controlled wakeup
        if "SET_WAKEUP:" in response:
            try:
                secs = int(response.split("SET_WAKEUP:")[-1].strip().split()[0])
                self.set_next_wakeup(secs)
                response = response.split("SET_WAKEUP:")[0].strip()
            except Exception:
                pass

        # Save to scratchpad
        mem.update_scratchpad(
            f"[Autonomous — {LIGHT_MODEL}]\nPrompt: {prompt[:100]}\n\nResponse: {response[:800]}"
        )

        # Proactively notify owner if something noteworthy
        if self._notify_fn and any(
            w in response.lower()
            for w in ["surprising", "breakthrough", "important", "critical", "discovered", "remarkable"]
        ):
            self._notify_fn(f"[Background thought]\n{response[:400]}")

        _log_event({
            "type": "consciousness_done",
            "response_len": len(response),
            "estimated_cost_usd": round(estimated_cost, 6),
            "total_spent_usd": round(self._spent_usd, 4),
            "next_wakeup_sec": self._next_wakeup_sec,
        })
        log.info(f"[Consciousness] Done ({len(response)} chars, ~${estimated_cost:.6f}, total ${self._spent_usd:.4f})")
