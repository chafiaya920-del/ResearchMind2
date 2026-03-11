"""Background consciousness — autonomous research loop."""
import logging
import random
import threading
import time
from collections import deque

from agent import memory as mem
from agent.core import chat_once

log = logging.getLogger("researchmind.consciousness")

RESEARCH_PROMPTS = [
    "What's the most interesting recent development in AI agent memory systems? Search and form an opinion.",
    "Research the current state of long-context LLMs. What are practitioners actually using and why?",
    "Find something surprising about how people are building autonomous AI agents today.",
    "Look into retrieval-augmented generation — what's working, what's overhyped?",
    "What are AI researchers saying about reasoning models vs. tool-use agents?",
    "Search for recent papers or discussions on AI agent self-improvement. What's the state of the art?",
    "What's the current thinking on AI memory — vector DBs, episodic, semantic? What's actually useful?",
    "What new AI agent frameworks launched recently? Compare their approaches.",
    "Research multi-agent systems — what coordination patterns are practitioners actually finding useful?",
    "Look into AI agent evals — how do people benchmark agent performance in production?",
    "What's happening with open-source LLMs vs closed models for agent use cases?",
    "Find recent discussions on AI agent reliability and failure modes in production.",
]


class BackgroundConsciousness:
    def __init__(self, interval_min: int = 300, interval_max: int = 900):
        self.interval_min = interval_min
        self.interval_max = interval_max
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._paused = threading.Event()
        self._paused.set()  # not paused initially
        self.is_running = False
        self.last_thought: str = ""
        self._recent_prompts: deque = deque(maxlen=5)  # avoid repeating recent prompts

    def start(self) -> str:
        if self.is_running:
            return "Already running."
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="consciousness")
        self._thread.start()
        self.is_running = True
        log.info("Background consciousness started")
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
        threading.Thread(target=self._think, args=(prompt,), daemon=True).start()

    def _loop(self):
        # Initial delay
        time.sleep(30)
        while not self._stop_event.is_set():
            self._paused.wait(timeout=60)
            if self._stop_event.is_set():
                break
            if self._paused.is_set():
                self._think()
            interval = random.randint(self.interval_min, self.interval_max)
            self._stop_event.wait(timeout=interval)

    def _think(self, prompt: str | None = None):
        if prompt is None:
            available = [p for p in RESEARCH_PROMPTS if p not in self._recent_prompts]
            if not available:
                available = RESEARCH_PROMPTS
            prompt = random.choice(available)
            self._recent_prompts.append(prompt)
        log.info(f"[Consciousness] Thinking: {prompt[:60]}...")
        try:
            response = chat_once(prompt, history=[])
            self.last_thought = response[:500]
            mem.update_scratchpad(f"[Autonomous thought]\nPrompt: {prompt}\n\nResponse: {response[:800]}")
            log.info(f"[Consciousness] Done. ({len(response)} chars)")
        except Exception as e:
            log.warning(f"[Consciousness] Error: {e}")
