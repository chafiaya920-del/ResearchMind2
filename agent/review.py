"""Multi-model code review before committing self-modifications."""
import logging
import os

log = logging.getLogger("researchmind.review")

# Use different Groq models as reviewers
REVIEW_MODELS = [
    "llama-3.3-70b-versatile",
    "gemma2-9b-it",
]


def review_change(path: str, old_content: str, new_content: str, reason: str) -> tuple[bool, str]:
    """
    Ask multiple models to review a proposed code change.
    Returns (approved: bool, summary: str)
    """
    from agent.groq_client import get_client
    client = get_client()

    diff_preview = _make_diff(old_content, new_content)

    prompt = f"""You are a senior Python code reviewer for an autonomous AI agent called ResearchMind.

The agent wants to modify its own source code. Your job: review the change and decide if it's safe.

File: {path}
Reason given: {reason}

Changes:
{diff_preview}

Rules to check:
1. Does it break existing functionality?
2. Does it introduce syntax errors or obvious bugs?
3. Does it violate the agent's core principles (BIBLE.md)?
4. Is the change coherent with the stated reason?
5. Does it modify files outside agent/ ? (forbidden)

Reply with exactly:
APPROVE: <one line reason>
or
REJECT: <one line reason>"""

    votes = []
    summaries = []

    for model in REVIEW_MODELS:
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=200,
                temperature=0.3,
            )
            verdict = resp.choices[0].message.content.strip()
            approved = verdict.upper().startswith("APPROVE")
            votes.append(approved)
            summaries.append(f"[{model}]: {verdict}")
            log.info(f"Review [{model}]: {verdict[:80]}")
        except Exception as e:
            log.warning(f"Review model {model} failed: {e}")
            summaries.append(f"[{model}]: ERROR - {e}")
            votes.append(False)

    approved_count = sum(votes)
    total = len(votes)
    overall = approved_count >= (total / 2) and approved_count > 0

    summary = f"Review: {approved_count}/{total} approved\n" + "\n".join(summaries)
    return overall, summary


def _make_diff(old: str, new: str) -> str:
    """Simple line-level diff preview."""
    old_lines = old.splitlines()
    new_lines = new.splitlines()

    removed = [f"- {l}" for l in old_lines if l not in new_lines]
    added = [f"+ {l}" for l in new_lines if l not in old_lines]

    diff = "\n".join(removed[:20] + added[:20])
    if len(removed) + len(added) > 40:
        diff += f"\n... ({len(removed)} removed, {len(added)} added total)"
    return diff or "(no line-level diff — content reorganized)"
