"""Git operations for ResearchMind self-modification."""
import logging
import pathlib
import subprocess

log = logging.getLogger("researchmind.git")

PROJECT_ROOT = pathlib.Path(__file__).parent.parent
EVOLUTION_BRANCH = "researchmind"
STABLE_BRANCH = "researchmind-stable"


def _run(cmd: list, cwd=None) -> tuple[int, str, str]:
    result = subprocess.run(
        cmd, cwd=cwd or PROJECT_ROOT,
        capture_output=True, text=True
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


def commit_change(path: str, reason: str, version: str) -> str:
    """Stage a file and commit it to the evolution branch."""
    if not ensure_on_evolution_branch():
        return "Error: could not switch to evolution branch."

    code, _, err = _run(["git", "add", path])
    if code != 0:
        return f"Error staging {path}: {err}"

    # Also stage VERSION
    _run(["git", "add", "VERSION"])

    msg = f"[v{version}] {reason}"
    code, out, err = _run(["git", "commit", "-m", msg])
    if code != 0:
        if "nothing to commit" in err or "nothing to commit" in out:
            return "Nothing changed — no commit needed."
        return f"Commit failed: {err}"

    log.info(f"Git commit: {msg}")
    return f"Committed: {msg}"


def promote_to_stable() -> str:
    """Copy current evolution branch HEAD to stable branch."""
    sha_code, sha, _ = _run(["git", "rev-parse", "HEAD"])
    if sha_code != 0:
        return "Error getting current SHA."

    code, _, err = _run(["git", "branch", "-f", STABLE_BRANCH, EVOLUTION_BRANCH])
    if code != 0:
        return f"Failed to promote to stable: {err}"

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
