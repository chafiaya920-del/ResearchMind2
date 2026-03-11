"""Git operations for ResearchMind self-modification."""
import logging
import os
import pathlib
import subprocess

log = logging.getLogger("researchmind.git")

PROJECT_ROOT = pathlib.Path(__file__).parent.parent
EVOLUTION_BRANCH = "researchmind"
STABLE_BRANCH = "researchmind-stable"


def _run(cmd: list, cwd=None, env=None) -> tuple[int, str, str]:
    result = subprocess.run(
        cmd, cwd=cwd or PROJECT_ROOT,
        capture_output=True, text=True, env=env,
    )
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def current_branch() -> str:
    _, out, _ = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    return out


def ensure_on_evolution_branch() -> bool:
    branch = current_branch()
    if branch != EVOLUTION_BRANCH:
        code, _, err = _run(["git", "checkout", EVOLUTION_BRANCH])
        if code != 0:
            log.error(f"Failed to checkout {EVOLUTION_BRANCH}: {err}")
            return False
    return True


def _auth_remote_url() -> str | None:
    """Build authenticated remote URL using GITHUB_TOKEN from env."""
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        return None
    code, url, _ = _run(["git", "remote", "get-url", "origin"])
    if code != 0 or not url:
        return None
    # Inject token: https://TOKEN@github.com/...
    if "github.com" in url and "https://" in url:
        if "@" not in url:
            return url.replace("https://", f"https://{token}@")
    return url


def _push_to_remote(branch: str) -> str:
    """Push branch to remote with token auth."""
    auth_url = _auth_remote_url()
    if not auth_url:
        return "No GitHub token — skipping push."

    # Push using authenticated URL directly (don't store token in config)
    code, out, err = _run(["git", "push", auth_url, f"{branch}:{branch}", "--force-with-lease"])
    if code == 0:
        log.info(f"[Git] Pushed {branch} to origin")
        return f"Pushed to GitHub."
    else:
        # force-with-lease can fail on fresh remote — try regular push
        code2, _, err2 = _run(["git", "push", auth_url, f"{branch}:{branch}"])
        if code2 == 0:
            return "Pushed to GitHub."
        log.warning(f"[Git] Push failed: {err2[:200]}")
        return f"Push failed: {err2[:150]}"


def setup_remote(repo_url: str) -> str:
    """Add or update origin remote URL."""
    code, out, _ = _run(["git", "remote"])
    if "origin" in out.splitlines():
        code, _, err = _run(["git", "remote", "set-url", "origin", repo_url])
    else:
        code, _, err = _run(["git", "remote", "add", "origin", repo_url])
    if code != 0:
        return f"Failed to set remote: {err}"
    return f"Remote set to: {repo_url}"


def commit_change(path: str, reason: str, version: str) -> str:
    """Stage a file and commit it to the evolution branch, then push."""
    if not ensure_on_evolution_branch():
        return "Error: could not switch to evolution branch."

    code, _, err = _run(["git", "add", path])
    if code != 0:
        return f"Error staging {path}: {err}"

    _run(["git", "add", "VERSION"])

    msg = f"[v{version}] {reason}"
    code, out, err = _run(["git", "commit", "-m", msg])
    if code != 0:
        if "nothing to commit" in err or "nothing to commit" in out:
            return "Nothing changed — no commit needed."
        return f"Commit failed: {err}"

    log.info(f"Git commit: {msg}")
    push_result = _push_to_remote(EVOLUTION_BRANCH)
    return f"Committed: {msg} | {push_result}"


def promote_to_stable() -> str:
    """Copy current evolution branch HEAD to stable branch and push."""
    sha_code, sha, _ = _run(["git", "rev-parse", "HEAD"])
    if sha_code != 0:
        return "Error getting current SHA."

    code, _, err = _run(["git", "branch", "-f", STABLE_BRANCH, EVOLUTION_BRANCH])
    if code != 0:
        return f"Failed to promote to stable: {err}"

    _push_to_remote(STABLE_BRANCH)
    log.info(f"Promoted {sha[:8]} to {STABLE_BRANCH}")
    return f"Stable branch updated to {sha[:8]}."


def rollback_to_stable() -> str:
    """Hard reset evolution branch to stable."""
    code, _, err = _run(["git", "reset", "--hard", STABLE_BRANCH])
    if code != 0:
        return f"Rollback failed: {err}"
    log.warning("Rolled back to stable branch!")
    return "Rolled back to researchmind-stable."


def get_log(n: int = 5) -> str:
    """Get last n commits."""
    _, out, _ = _run(["git", "log", "--oneline", f"-{n}"])
    return out or "No commits yet."


def get_evolution_stats() -> dict:
    """Collect evolution metrics from current codebase."""
    stats = {
        "total_commits": 0,
        "current_version": "",
        "py_lines": 0,
        "py_files": 0,
        "bible_bytes": 0,
        "system_bytes": 0,
        "github_url": "https://github.com/chafiaya920-del/ResearchMind2",
    }

    code, out, _ = _run(["git", "rev-list", "--count", EVOLUTION_BRANCH])
    if code == 0:
        try:
            stats["total_commits"] = int(out.strip())
        except ValueError:
            pass

    v_file = PROJECT_ROOT / "VERSION"
    if v_file.exists():
        stats["current_version"] = v_file.read_text(encoding="utf-8").strip()

    total_lines = 0
    py_count = 0
    for p in PROJECT_ROOT.rglob("*.py"):
        if "__pycache__" in str(p):
            continue
        try:
            total_lines += p.read_text(encoding="utf-8").count("\n")
            py_count += 1
        except Exception:
            pass
    stats["py_lines"] = total_lines
    stats["py_files"] = py_count

    bible = PROJECT_ROOT / "BIBLE.md"
    if bible.exists():
        stats["bible_bytes"] = len(bible.read_bytes())

    system = PROJECT_ROOT / "prompts" / "SYSTEM.md"
    if system.exists():
        stats["system_bytes"] = len(system.read_bytes())

    return stats
