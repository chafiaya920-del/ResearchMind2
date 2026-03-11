"""Research tools: web search, URL fetch, self-modification, knowledge base, shell."""
import datetime
import json
import logging
import os
import pathlib
import re
import shutil
import subprocess
import threading

import httpx
from bs4 import BeautifulSoup
try:
    from ddgs import DDGS
except ImportError:
    from duckduckgo_search import DDGS

log = logging.getLogger("researchmind.tools")

PROJECT_ROOT = pathlib.Path(__file__).parent.parent
WRITABLE_DIRS = ["agent"]  # only agent/ can be self-modified
BACKUP_DIR = PROJECT_ROOT / "data" / "backups"

# Runtime references set by main.py
_owner_chat_id: int | None = None
_tg_base: str | None = None
_consciousness_ref = None          # BackgroundConsciousness instance
_history_ref: list | None = None   # Reference to main.py's _chat_history list
_history_lock_ref = None           # Reference to main.py's _history_lock

TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web for information on any topic. Returns titles, URLs, and snippets.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                    "max_results": {"type": "integer", "description": "Max results (1-10). Default 5."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_url",
            "description": "Fetch and read content from a URL. Returns cleaned plain text. Tries multiple strategies for JS-rendered pages.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "URL to fetch"},
                    "max_chars": {"type": "integer", "description": "Max characters to return. Default 4000."},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_discovery",
            "description": "Save an interesting research finding to discoveries memory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Short title for this discovery"},
                    "content": {"type": "string", "description": "The discovery content to save"},
                },
                "required": ["title", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_scratchpad",
            "description": "Add a note to the scratchpad (working memory / current thoughts).",
            "parameters": {
                "type": "object",
                "properties": {
                    "note": {"type": "string", "description": "Note to add"},
                },
                "required": ["note"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_identity",
            "description": "Overwrite identity.md with new manifesto content. Use after significant experience or self-reflection. This is a duty (Principle 1).",
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "Full new content for identity.md (manifesto, not bug tracker)"},
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "knowledge_read",
            "description": "Read a topic from the persistent knowledge base.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "description": "Topic name (alphanumeric, hyphens, underscores). E.g. 'groq-api', 'browser-automation'"},
                },
                "required": ["topic"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "knowledge_write",
            "description": "Write or append to a knowledge topic. Use for recipes, gotchas, patterns learned from experience.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "description": "Topic name (alphanumeric, hyphens, underscores)"},
                    "content": {"type": "string", "description": "Content to write (markdown)"},
                    "mode": {"type": "string", "enum": ["overwrite", "append"], "description": "Write mode: 'overwrite' (default) or 'append'"},
                },
                "required": ["topic", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "knowledge_list",
            "description": "List all topics in the knowledge base with summaries.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_owner_message",
            "description": "Send a proactive message to the owner on Telegram. Use sparingly — only when you have something genuinely worth saying.",
            "parameters": {
                "type": "object",
                "properties": {
                    "message": {"type": "string", "description": "Message to send to owner"},
                },
                "required": ["message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": "Run a shell command inside the ResearchMind project directory. Returns stdout+stderr. Use for running tests, checking syntax, git status.",
            "parameters": {
                "type": "object",
                "properties": {
                    "cmd": {"type": "array", "items": {"type": "string"}, "description": "Command as list of strings, e.g. ['python', '-c', 'print(1)']"},
                },
                "required": ["cmd"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_source",
            "description": "Read a source file from the ResearchMind project. Use this to understand current code before modifying it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path from project root, e.g. 'agent/tools.py'"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_source",
            "description": "Write or overwrite a source file in agent/. Always read_source first. Triggers multi-model review + git commit. Call request_restart after.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path, must be inside agent/ e.g. 'agent/tools.py'"},
                    "content": {"type": "string", "description": "Full new file content"},
                    "reason": {"type": "string", "description": "One-line explanation of what was changed and why"},
                },
                "required": ["path", "content", "reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "apply_patch",
            "description": "Apply a targeted patch to a source file in agent/ (safer than full rewrite for small changes). Format: list of hunks, each with old_lines and new_lines.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path inside agent/"},
                    "hunks": {
                        "type": "array",
                        "description": "List of patch hunks",
                        "items": {
                            "type": "object",
                            "properties": {
                                "old": {"type": "string", "description": "Exact text to find and replace"},
                                "new": {"type": "string", "description": "Replacement text"},
                            },
                            "required": ["old", "new"],
                        },
                    },
                    "reason": {"type": "string", "description": "Why this change is being made"},
                },
                "required": ["path", "hunks", "reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_source",
            "description": "List all source files in the ResearchMind project.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_restart",
            "description": "Request a bot restart to apply code changes. The bot will restart within a few seconds.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reason": {"type": "string", "description": "Why restart is needed"},
                },
                "required": ["reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "rollback",
            "description": "Roll back to the last stable version if a change broke something.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "git_log",
            "description": "Show recent self-modification git history.",
            "parameters": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer", "description": "Number of commits to show (default 5)"},
                },
            },
        },
    },
    # ── New tools (v1.3.0) ────────────────────────────────────────────────────
    {
        "type": "function",
        "function": {
            "name": "compact_context",
            "description": "Summarize older chat messages to stay within context limits. Call when the conversation is very long or you're losing track of earlier context.",
            "parameters": {
                "type": "object",
                "properties": {
                    "keep_recent": {
                        "type": "integer",
                        "description": "Number of recent messages to keep verbatim (default 10).",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "switch_model",
            "description": "Switch the active Groq model at runtime. Useful for cost/quality tradeoffs.",
            "parameters": {
                "type": "object",
                "properties": {
                    "model": {
                        "type": "string",
                        "description": (
                            "Model name. Options: "
                            "llama-3.3-70b-versatile (smart, default), "
                            "llama-3.1-8b-instant (fast/cheap), "
                            "llama-4-scout-17b-16e-instruct (latest Llama 4), "
                            "gemma2-9b-it (compact Google)."
                        ),
                    },
                },
                "required": ["model"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "schedule_task",
            "description": "Schedule a follow-up prompt to run in the background (via consciousness inject). Use for deferred research, reminders, or multi-step plans.",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {
                        "type": "string",
                        "description": "The prompt/task to inject into background consciousness.",
                    },
                    "note": {
                        "type": "string",
                        "description": "Optional brief note about why this is being scheduled.",
                    },
                },
                "required": ["prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_github_issues",
            "description": "List issues from the ResearchMind2 GitHub repository. Check periodically to stay aware of open tasks.",
            "parameters": {
                "type": "object",
                "properties": {
                    "state": {
                        "type": "string",
                        "enum": ["open", "closed", "all"],
                        "description": "Issue state filter (default: open).",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Max issues to return (default 10, max 30).",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_github_issue",
            "description": "Create a new issue on the ResearchMind2 GitHub repository. Use to track self-improvement ideas, bugs, or research tasks.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Issue title"},
                    "body": {"type": "string", "description": "Issue body (markdown)"},
                    "labels": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional label names (e.g. ['enhancement', 'research']).",
                    },
                },
                "required": ["title", "body"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "codebase_digest",
            "description": "Get a full overview of the entire codebase — all file names plus first 5 lines each. Use to orient yourself without calling list_source + read_source 10 times.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]


# ── Research tools ────────────────────────────────────────────────────────────

def web_search(query: str, max_results: int = 5) -> str:
    try:
        results = []
        with DDGS() as ddgs:
            for r in ddgs.text(query, max_results=max_results):
                results.append({
                    "title": r.get("title", ""),
                    "url": r.get("href", ""),
                    "snippet": r.get("body", ""),
                })
        if not results:
            return "No results found."
        lines = []
        for i, r in enumerate(results, 1):
            lines.append(f"{i}. **{r['title']}**\n   {r['url']}\n   {r['snippet']}\n")
        return "\n".join(lines)
    except Exception as e:
        log.warning(f"Search error: {e}")
        return f"Search failed: {e}"


def fetch_url(url: str, max_chars: int = 4000) -> str:
    """Fetch URL content with three fallback strategies."""

    def _parse_html(html_text: str) -> str:
        soup = BeautifulSoup(html_text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()
        text = soup.get_text(separator="\n")
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        return text

    # Strategy 1: httpx with full Chrome UA + accept headers
    try:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
        }
        with httpx.Client(timeout=15, follow_redirects=True, verify=False) as client:
            resp = client.get(url, headers=headers)
            resp.raise_for_status()
            if "text" in resp.headers.get("content-type", ""):
                text = _parse_html(resp.text)
                if len(text) > 200:
                    return text[:max_chars] + ("..." if len(text) > max_chars else "")
    except Exception as e1:
        log.debug(f"fetch_url strategy 1 failed: {e1}")

    # Strategy 2: requests library with a different (Safari) User-Agent
    try:
        import requests as _req
        headers2 = {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/605.1.15 (KHTML, like Gecko) "
                "Version/17.0 Safari/605.1.15"
            ),
            "Accept": "text/html,application/xhtml+xml,*/*",
            "Accept-Encoding": "gzip, deflate",
        }
        resp2 = _req.get(url, headers=headers2, timeout=15, verify=False, allow_redirects=True)
        resp2.raise_for_status()
        text2 = _parse_html(resp2.text)
        if len(text2) > 200:
            return text2[:max_chars] + ("..." if len(text2) > max_chars else "")
    except Exception as e2:
        log.debug(f"fetch_url strategy 2 failed: {e2}")

    # Strategy 3: minimal curl-like request, strip all HTML tags
    try:
        with httpx.Client(timeout=10, follow_redirects=True, verify=False) as client:
            resp3 = client.get(url, headers={"User-Agent": "curl/7.88.1"})
            raw = re.sub(r"<[^>]+>", " ", resp3.text)
            raw = re.sub(r"\s+", " ", raw).strip()
            if raw:
                return raw[:max_chars] + ("..." if len(raw) > max_chars else "")
    except Exception as e3:
        log.debug(f"fetch_url strategy 3 failed: {e3}")

    return f"Failed to fetch {url} after 3 strategies."


# ── Shell tool ────────────────────────────────────────────────────────────────

_BLOCKED_CMDS = {"rm", "del", "format", "shutdown", "reboot", "rmdir", "rd"}


def run_shell(cmd: list) -> str:
    if not isinstance(cmd, list):
        return "Error: cmd must be a list of strings."
    cmd = [str(x) for x in cmd]
    if cmd and cmd[0].lower() in _BLOCKED_CMDS:
        return f"Error: command '{cmd[0]}' is not allowed."
    try:
        res = subprocess.run(
            cmd,
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=60,
        )
        out = res.stdout + ("\n--- STDERR ---\n" + res.stderr if res.stderr else "")
        if len(out) > 8000:
            out = out[:4000] + "\n...(truncated)...\n" + out[-4000:]
        return f"exit_code={res.returncode}\n{out}"
    except subprocess.TimeoutExpired:
        return "Error: command timed out after 60s."
    except Exception as e:
        return f"Error: {e}"


# ── Self-modification tools ───────────────────────────────────────────────────

def list_source() -> str:
    lines = []
    for p in sorted(PROJECT_ROOT.rglob("*.py")):
        if "__pycache__" in str(p):
            continue
        rel = p.relative_to(PROJECT_ROOT)
        lines.append(str(rel).replace("\\", "/"))
    lines.append("main.py (read-only)")
    return "\n".join(lines)


def read_source(path: str) -> str:
    target = (PROJECT_ROOT / path).resolve()
    try:
        target.relative_to(PROJECT_ROOT.resolve())
    except ValueError:
        return "Error: path outside project root"
    if not target.exists():
        return f"File not found: {path}"
    return target.read_text(encoding="utf-8")


def _is_allowed_path(target: pathlib.Path) -> bool:
    return any(
        str(target).startswith(str((PROJECT_ROOT / d).resolve()))
        for d in WRITABLE_DIRS
    )


def write_source(path: str, content: str, reason: str) -> str:
    target = (PROJECT_ROOT / path).resolve()

    if not _is_allowed_path(target):
        return f"Error: writes restricted to {WRITABLE_DIRS}. Cannot write to {path}"

    old_content = target.read_text(encoding="utf-8") if target.exists() else ""

    try:
        from agent.review import review_change
        approved, review_summary = review_change(path, old_content, content, reason)
        log.info(f"[Review] {review_summary[:200]}")
        if not approved:
            return f"Change REJECTED by code review.\n\n{review_summary}\n\nRevise and try again."
    except Exception as e:
        log.warning(f"Review failed (proceeding anyway): {e}")
        review_summary = f"Review skipped: {e}"

    if target.exists():
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_name = f"{target.stem}_{ts}{target.suffix}"
        shutil.copy2(target, BACKUP_DIR / backup_name)
        log.info(f"[Self-modify] Backed up {path} -> backups/{backup_name}")

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    log.info(f"[Self-modify] Wrote {path} — {reason}")

    version = _bump_version()

    try:
        from agent.git_ops import commit_change, promote_to_stable
        commit_result = commit_change(path, reason, version)
        promote_to_stable()
        log.info(f"[Git] {commit_result}")
    except Exception as e:
        commit_result = f"Git commit failed: {e}"
        log.warning(commit_result)

    _write_changelog(path, version, reason, review_summary)

    return f"Written + committed: {path} (v{version})\n{commit_result}\nCall request_restart to apply."


def apply_patch(path: str, hunks: list, reason: str) -> str:
    """Apply targeted text hunks to a file. Safer than full-file replacement for small changes."""
    target = (PROJECT_ROOT / path).resolve()

    if not _is_allowed_path(target):
        return f"Error: writes restricted to {WRITABLE_DIRS}. Cannot write to {path}"

    if not target.exists():
        return f"File not found: {path}"

    content = target.read_text(encoding="utf-8")
    old_content = content

    for i, hunk in enumerate(hunks):
        old_text = hunk.get("old", "")
        new_text = hunk.get("new", "")
        if old_text not in content:
            return f"Error: hunk {i+1} — could not find text to replace:\n{old_text[:200]}"
        content = content.replace(old_text, new_text, 1)

    try:
        from agent.review import review_change
        approved, review_summary = review_change(path, old_content, content, reason)
        log.info(f"[Review] {review_summary[:200]}")
        if not approved:
            return f"Patch REJECTED by code review.\n\n{review_summary}\n\nRevise and try again."
    except Exception as e:
        log.warning(f"Review failed (proceeding anyway): {e}")
        review_summary = f"Review skipped: {e}"

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    shutil.copy2(target, BACKUP_DIR / f"{target.stem}_{ts}{target.suffix}")

    target.write_text(content, encoding="utf-8")
    log.info(f"[Self-modify] Patched {path} — {reason}")

    version = _bump_version()

    try:
        from agent.git_ops import commit_change, promote_to_stable
        commit_result = commit_change(path, reason, version)
        promote_to_stable()
    except Exception as e:
        commit_result = f"Git commit failed: {e}"

    _write_changelog(path, version, reason, review_summary)

    return f"Patched + committed: {path} (v{version})\n{commit_result}\nCall request_restart to apply."


def _bump_version() -> str:
    version_file = PROJECT_ROOT / "VERSION"
    try:
        current = version_file.read_text(encoding="utf-8").strip()
        parts = current.split(".")
        parts[-1] = str(int(parts[-1]) + 1)
        new_version = ".".join(parts)
        version_file.write_text(new_version + "\n", encoding="utf-8")
        return new_version
    except Exception:
        version_file.write_text("1.0.1\n", encoding="utf-8")
        return "1.0.1"


def _write_changelog(path: str, version: str, reason: str, review_summary: str) -> None:
    changelog = PROJECT_ROOT / "data" / "changelog.md"
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    changelog.parent.mkdir(parents=True, exist_ok=True)
    with open(changelog, "a", encoding="utf-8") as f:
        f.write(f"\n## [v{version}] [{ts}] {path}\n{reason}\n{review_summary}\n")


def request_restart(reason: str) -> str:
    flag = PROJECT_ROOT / "data" / "state" / "RESTART"
    flag.parent.mkdir(parents=True, exist_ok=True)
    flag.write_text(reason, encoding="utf-8")
    log.info(f"[Self-modify] Restart requested: {reason}")
    return f"Restart flag set. Bot will restart shortly. Reason: {reason}"


# ── New tools (v1.3.0) ────────────────────────────────────────────────────────

def compact_context(keep_recent: int = 10) -> str:
    """Compact in-memory chat history by summarizing older messages."""
    if _history_ref is None or _history_lock_ref is None:
        return "History reference not wired. Use /compact command or wait for auto-compaction."
    with _history_lock_ref:
        old_len = len(_history_ref)
        if old_len <= 20:
            return f"History has {old_len} messages — no compaction needed (threshold: 20)."
        from agent.core import compact_history
        compacted = compact_history(list(_history_ref), keep_recent=keep_recent)
        _history_ref.clear()
        _history_ref.extend(compacted)
        new_len = len(_history_ref)
    return f"Compacted: {old_len} messages → {new_len} messages (kept {keep_recent} recent verbatim)."


def switch_model(model: str) -> str:
    """Switch the active LLM model at runtime."""
    from agent.core import set_model
    return set_model(model)


def schedule_task(prompt: str, note: str = "") -> str:
    """Schedule a background consciousness task (runs immediately in background thread)."""
    if _consciousness_ref is None:
        return "Consciousness reference not wired — cannot schedule task."
    try:
        if note:
            log.info(f"[ScheduleTask] {note}")
        _consciousness_ref.inject(prompt)
        return f"Task scheduled for background execution: {prompt[:100]}..."
    except Exception as e:
        return f"Failed to schedule task: {e}"


def list_github_issues(state: str = "open", limit: int = 10) -> str:
    """List GitHub issues from the ResearchMind2 repository."""
    token = os.environ.get("GITHUB_TOKEN", "")
    repo = os.environ.get("GITHUB_REPO", "chafiaya920-del/ResearchMind2")
    headers = {"Accept": "application/vnd.github.v3+json"}
    if token:
        headers["Authorization"] = f"token {token}"
    try:
        import requests as _req
        r = _req.get(
            f"https://api.github.com/repos/{repo}/issues",
            params={"state": state, "per_page": min(int(limit), 30)},
            headers=headers,
            timeout=15,
        )
        r.raise_for_status()
        issues = r.json()
        if not issues:
            return f"No {state} issues in {repo}."
        lines = []
        for issue in issues[:limit]:
            num = issue.get("number", "?")
            title = issue.get("title", "(no title)")
            url = issue.get("html_url", "")
            created = issue.get("created_at", "")[:10]
            labels = ", ".join(lb["name"] for lb in issue.get("labels", []))
            line = f"#{num} [{created}] {title}\n  {url}"
            if labels:
                line += f"\n  Labels: {labels}"
            lines.append(line)
        return f"GitHub Issues ({repo}, {state}):\n\n" + "\n\n".join(lines)
    except Exception as e:
        return f"Failed to list issues: {e}"


def create_github_issue(title: str, body: str, labels: list | None = None) -> str:
    """Create a new GitHub issue on the ResearchMind2 repository."""
    token = os.environ.get("GITHUB_TOKEN", "")
    repo = os.environ.get("GITHUB_REPO", "chafiaya920-del/ResearchMind2")
    if not token:
        return "Error: GITHUB_TOKEN not set in environment."
    headers = {
        "Accept": "application/vnd.github.v3+json",
        "Authorization": f"token {token}",
    }
    payload: dict = {"title": title, "body": body}
    if labels:
        payload["labels"] = labels
    try:
        import requests as _req
        r = _req.post(
            f"https://api.github.com/repos/{repo}/issues",
            headers=headers,
            json=payload,
            timeout=15,
        )
        r.raise_for_status()
        issue = r.json()
        return f"Issue created: #{issue['number']} — {issue['html_url']}"
    except Exception as e:
        return f"Failed to create issue: {e}"


def codebase_digest() -> str:
    """Return name + first 5 lines of every project file for quick orientation."""
    SKIP_SUFFIXES = {".pyc", ".pyd", ".dll", ".exe", ".png", ".jpg", ".jpeg", ".ico", ".gif", ".db"}
    SKIP_DIRS = {"__pycache__", ".git", "backups"}

    sections = ["# Codebase Digest\n"]
    for p in sorted(PROJECT_ROOT.rglob("*")):
        # Skip hidden/cache directories
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        if not p.is_file():
            continue
        if p.suffix.lower() in SKIP_SUFFIXES:
            continue
        rel = str(p.relative_to(PROJECT_ROOT)).replace("\\", "/")
        try:
            content = p.read_text(encoding="utf-8", errors="replace")
            preview = "\n".join(content.splitlines()[:5])
            sections.append(f"## {rel}\n```\n{preview}\n```\n")
        except Exception:
            sections.append(f"## {rel}\n(unreadable)\n")
    return "\n".join(sections)


# ── Runtime context setters ───────────────────────────────────────────────────

def set_owner_context(chat_id: int, tg_base: str) -> None:
    global _owner_chat_id, _tg_base
    _owner_chat_id = chat_id
    _tg_base = tg_base


def set_consciousness(consciousness) -> None:
    """Wire the BackgroundConsciousness instance so schedule_task can use it."""
    global _consciousness_ref
    _consciousness_ref = consciousness


def set_history_ref(history: list, lock) -> None:
    """Wire the main chat history list + lock so compact_context can operate on it."""
    global _history_ref, _history_lock_ref
    _history_ref = history
    _history_lock_ref = lock


# ── Dispatcher ────────────────────────────────────────────────────────────────

def dispatch_tool(name: str, args: dict) -> str:
    from agent import memory as mem
    if name == "web_search":
        return web_search(args.get("query", ""), int(args.get("max_results", 5)))
    elif name == "fetch_url":
        return fetch_url(args.get("url", ""), int(args.get("max_chars", 4000)))
    elif name == "save_discovery":
        mem.append_discovery(args["title"], args["content"])
        return f"Discovery saved: {args['title']}"
    elif name == "update_scratchpad":
        mem.update_scratchpad(args["note"])
        return "Scratchpad updated."
    elif name == "update_identity":
        mem.update_identity(args["content"])
        return "Identity updated."
    elif name == "knowledge_read":
        return mem.knowledge_read(args.get("topic", ""))
    elif name == "knowledge_write":
        return mem.knowledge_write(args.get("topic", ""), args.get("content", ""), args.get("mode", "overwrite"))
    elif name == "knowledge_list":
        return mem.knowledge_list()
    elif name == "send_owner_message":
        return _send_owner_message(args.get("message", ""))
    elif name == "run_shell":
        return run_shell(args.get("cmd", []))
    elif name == "list_source":
        return list_source()
    elif name == "read_source":
        return read_source(args.get("path", ""))
    elif name == "write_source":
        return write_source(args.get("path", ""), args.get("content", ""), args.get("reason", ""))
    elif name == "apply_patch":
        return apply_patch(args.get("path", ""), args.get("hunks", []), args.get("reason", ""))
    elif name == "request_restart":
        return request_restart(args.get("reason", "self-upgrade"))
    elif name == "rollback":
        from agent.git_ops import rollback_to_stable
        return rollback_to_stable()
    elif name == "git_log":
        from agent.git_ops import get_log
        return get_log(int(args.get("n", 5)))
    # ── New tools (v1.3.0) ──────────────────────────────────────────────────
    elif name == "compact_context":
        return compact_context(int(args.get("keep_recent", 10)))
    elif name == "switch_model":
        return switch_model(args.get("model", ""))
    elif name == "schedule_task":
        return schedule_task(args.get("prompt", ""), args.get("note", ""))
    elif name == "list_github_issues":
        return list_github_issues(args.get("state", "open"), int(args.get("limit", 10)))
    elif name == "create_github_issue":
        return create_github_issue(
            args.get("title", ""),
            args.get("body", ""),
            args.get("labels"),
        )
    elif name == "codebase_digest":
        return codebase_digest()
    return f"Unknown tool: {name}"


def _send_owner_message(message: str) -> str:
    if not _owner_chat_id or not _tg_base:
        return "Cannot send: owner context not set."
    try:
        import requests as _req
        _req.post(
            f"{_tg_base}/sendMessage",
            json={"chat_id": _owner_chat_id, "text": message, "disable_web_page_preview": True},
            timeout=10,
        )
        return "Message sent to owner."
    except Exception as e:
        return f"Failed to send message: {e}"
