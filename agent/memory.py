import os
import pathlib
import datetime
import re

DATA_ROOT = pathlib.Path(os.environ.get("DATA_ROOT", "C:/ResearchMind2/data"))

_VALID_TOPIC = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,98}[a-zA-Z0-9]$|^[a-zA-Z0-9]$')
_RESERVED = frozenset({"_index", "con", "prn", "aux", "nul"})


def _mem(path: str) -> pathlib.Path:
    return DATA_ROOT / path


def read(path: str, default: str = "") -> str:
    p = _mem(path)
    if p.exists():
        return p.read_text(encoding="utf-8")
    return default


def write(path: str, content: str) -> None:
    p = _mem(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


def append(path: str, content: str) -> None:
    p = _mem(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(content)


def stamp() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def load_identity() -> str:
    return read("memory/identity.md", "ResearchMind: autonomous research entity.")


def update_identity(content: str) -> None:
    """Overwrite identity.md with new manifesto content."""
    write("memory/identity.md", content)


def load_scratchpad() -> str:
    return read("memory/scratchpad.md", "")


_MAX_SCRATCHPAD_ENTRIES = 25


def update_scratchpad(note: str) -> None:
    existing = load_scratchpad()
    updated = (existing + f"\n\n[{stamp()}]\n{note}").strip()
    parts = updated.split("\n\n[")
    if len(parts) > _MAX_SCRATCHPAD_ENTRIES:
        trimmed = "\n\n[".join(parts[-_MAX_SCRATCHPAD_ENTRIES:])
        if not trimmed.startswith("["):
            trimmed = "[" + trimmed
        updated = trimmed
    write("memory/scratchpad.md", updated)


def append_discovery(title: str, content: str) -> None:
    entry = f"\n\n## [{stamp()}] {title}\n\n{content}\n"
    append("memory/research/discoveries.md", entry)


def load_discoveries(last_n_chars: int = 3000) -> str:
    disc = read("memory/research/discoveries.md", "No discoveries yet.")
    return disc[-last_n_chars:] if len(disc) > last_n_chars else disc


def load_dialogue_summary() -> str:
    return read("memory/dialogue_summary.md", "")


def update_dialogue_summary(summary: str) -> None:
    write("memory/dialogue_summary.md", summary)


# ── Knowledge base ──────────────────────────────────────────────────────────

def _sanitize_topic(topic: str) -> str:
    if not topic or not isinstance(topic, str):
        raise ValueError("Topic must be a non-empty string")
    topic = topic.strip()
    if '/' in topic or '\\' in topic or '..' in topic:
        raise ValueError(f"Invalid characters in topic: {topic}")
    if not _VALID_TOPIC.match(topic):
        raise ValueError(f"Invalid topic name: {topic}. Use alphanumeric, underscore, hyphen, dot.")
    if topic.lower() in _RESERVED:
        raise ValueError(f"Reserved topic name: {topic}")
    return topic


def _knowledge_dir() -> pathlib.Path:
    d = DATA_ROOT / "memory" / "knowledge"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _extract_summary(text: str, max_chars: int = 150) -> str:
    lines = text.strip().split("\n")
    snippets = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        clean = stripped.lstrip("-*").strip().lstrip("#").strip()
        if clean:
            snippets.append(clean)
        if len(snippets) >= 3:
            break
    summary = " | ".join(snippets)
    if len(summary) > max_chars:
        summary = summary[:max_chars - 1] + "…"
    return summary


def _update_knowledge_index(topic: str) -> None:
    kdir = _knowledge_dir()
    index_path = kdir / "_index.md"
    topic_path = kdir / f"{topic}.md"

    if index_path.exists():
        index_content = index_path.read_text(encoding="utf-8")
    else:
        index_content = "# Knowledge Base Index\n\n"

    lines = index_content.split("\n")
    header_end = 0
    for i, line in enumerate(lines):
        if line.startswith("# "):
            header_end = i + 1
            if i + 1 < len(lines) and lines[i + 1].strip() == "":
                header_end = i + 2
            break

    header = "\n".join(lines[:header_end])
    entries = [line for line in lines[header_end:] if line.strip() and line.strip() != "(empty)"]
    pattern = f"- **{topic}**:"
    entries = [e for e in entries if not e.strip().startswith(pattern)]

    if topic_path.exists():
        try:
            text = topic_path.read_text(encoding="utf-8").strip()
            summary = _extract_summary(text)
            entries.append(f"- **{topic}**: {summary}")
            entries.sort(key=lambda e: e.lower())
        except Exception:
            entries.append(f"- **{topic}**: (unreadable)")

    new_index = (header.rstrip("\n") + "\n\n" + "\n".join(entries) + "\n") if entries else (header.rstrip("\n") + "\n\n(empty)\n")
    temp = index_path.with_suffix(".tmp")
    temp.write_text(new_index, encoding="utf-8")
    temp.replace(index_path)


def knowledge_read(topic: str) -> str:
    try:
        t = _sanitize_topic(topic)
    except ValueError as e:
        return f"Invalid topic: {e}"
    path = _knowledge_dir() / f"{t}.md"
    if not path.exists():
        return f"Topic '{t}' not found. Use knowledge_list to see available topics."
    return path.read_text(encoding="utf-8")


def knowledge_write(topic: str, content: str, mode: str = "overwrite") -> str:
    try:
        t = _sanitize_topic(topic)
    except ValueError as e:
        return f"Invalid topic: {e}"
    if mode not in ("overwrite", "append"):
        return f"Invalid mode '{mode}'. Use 'overwrite' or 'append'."
    path = _knowledge_dir() / f"{t}.md"
    if mode == "append":
        needs_newline = False
        if path.exists() and path.stat().st_size > 0:
            with open(path, "rb") as rf:
                rf.seek(-1, 2)
                if rf.read(1) != b"\n":
                    needs_newline = True
        with open(path, "a", encoding="utf-8") as f:
            if needs_newline:
                f.write("\n")
            f.write(content)
    else:
        path.write_text(content, encoding="utf-8")
    _update_knowledge_index(t)
    return f"Knowledge '{t}' saved ({mode})."


def knowledge_list() -> str:
    kdir = _knowledge_dir()
    index_path = kdir / "_index.md"
    if index_path.exists():
        return index_path.read_text(encoding="utf-8")
    return "Knowledge base is empty. Use knowledge_write to add topics."
