"""Research tools: web search, URL fetch, and self-modification."""
import datetime
import json
import logging
import os
import pathlib
import re
import shutil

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
                    "max_results": {"type": "integer", "description": "Max results to return, between 1 and 10. Use 5 unless asked otherwise."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_url",
            "description": "Fetch and read content from a URL. Returns cleaned plain text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "URL to fetch"},
                    "max_chars": {"type": "integer", "description": "Max characters to return. Use 4000 unless you need more."},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_discovery",
            "description": "Save an interesting finding to the research memory.",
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
            "name": "read_source",
            "description": "Read a source file from the ResearchMind project. Use this to understand current code before modifying it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path from project root, e.g. 'agent/tools.py' or 'agent/consciousness.py'"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_source",
            "description": "Write or overwrite a source file in the agent/ directory. Always read_source first. A backup is made automatically. After writing, call request_restart to apply changes.",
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
]


# ── Research tools ──────────────────────────────────────────────────────────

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
    try:
        headers = {"User-Agent": "Mozilla/5.0 (compatible; ResearchMind/2.0)"}
        with httpx.Client(timeout=15, follow_redirects=True, verify=False) as client:
            resp = client.get(url, headers=headers)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
                tag.decompose()
            text = soup.get_text(separator="\n")
            text = re.sub(r"\n{3,}", "\n\n", text).strip()
            return text[:max_chars] + ("..." if len(text) > max_chars else "")
    except Exception as e:
        log.warning(f"Fetch error: {e}")
        return f"Failed to fetch {url}: {e}"


# ── Self-modification tools ─────────────────────────────────────────────────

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
    # Allow reading any .py file in the project
    try:
        target.relative_to(PROJECT_ROOT.resolve())
    except ValueError:
        return "Error: path outside project root"
    if not target.exists():
        return f"File not found: {path}"
    return target.read_text(encoding="utf-8")


def write_source(path: str, content: str, reason: str) -> str:
    target = (PROJECT_ROOT / path).resolve()

    # Safety: only allow writes inside agent/
    allowed = any(
        str(target).startswith(str((PROJECT_ROOT / d).resolve()))
        for d in WRITABLE_DIRS
    )
    if not allowed:
        return f"Error: writes restricted to {WRITABLE_DIRS}. Cannot write to {path}"

    # Read old content for review
    old_content = target.read_text(encoding="utf-8") if target.exists() else ""

    # Multi-model review before writing
    try:
        from agent.review import review_change
        approved, review_summary = review_change(path, old_content, content, reason)
        log.info(f"[Review] {review_summary[:200]}")
        if not approved:
            return f"Change REJECTED by code review.\n\n{review_summary}\n\nRevise and try again."
    except Exception as e:
        log.warning(f"Review failed (proceeding anyway): {e}")
        review_summary = f"Review skipped: {e}"

    # Backup existing file
    if target.exists():
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_name = f"{target.stem}_{ts}{target.suffix}"
        shutil.copy2(target, BACKUP_DIR / backup_name)
        log.info(f"[Self-modify] Backed up {path} -> backups/{backup_name}")

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    log.info(f"[Self-modify] Wrote {path} — {reason}")

    # Bump version
    version = _bump_version()

    # Git commit
    try:
        from agent.git_ops import commit_change, promote_to_stable
        commit_result = commit_change(path, reason, version)
        promote_to_stable()
        log.info(f"[Git] {commit_result}")
    except Exception as e:
        commit_result = f"Git commit failed: {e}"
        log.warning(commit_result)

    # Log the change
    changelog = PROJECT_ROOT / "data" / "changelog.md"
    ts2 = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    changelog.parent.mkdir(parents=True, exist_ok=True)
    with open(changelog, "a", encoding="utf-8") as f:
        f.write(f"\n## [v{version}] [{ts2}] {path}\n{reason}\n{review_summary}\n")

    return f"Written + committed: {path} (v{version})\n{commit_result}\nCall request_restart to apply."


def _bump_version() -> str:
    """Increment patch version in VERSION file."""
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


def request_restart(reason: str) -> str:
    flag = PROJECT_ROOT / "data" / "state" / "RESTART"
    flag.write_text(reason, encoding="utf-8")
    log.info(f"[Self-modify] Restart requested: {reason}")
    return f"Restart flag set. Bot will restart shortly. Reason: {reason}"


# ── Dispatcher ──────────────────────────────────────────────────────────────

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
    elif name == "list_source":
        return list_source()
    elif name == "read_source":
        return read_source(args.get("path", ""))
    elif name == "write_source":
        return write_source(args.get("path", ""), args.get("content", ""), args.get("reason", ""))
    elif name == "request_restart":
        return request_restart(args.get("reason", "self-upgrade"))
    elif name == "rollback":
        from agent.git_ops import rollback_to_stable
        return rollback_to_stable()
    elif name == "git_log":
        from agent.git_ops import get_log
        return get_log(int(args.get("n", 5)))
    return f"Unknown tool: {name}"
