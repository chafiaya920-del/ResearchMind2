import os
import pathlib
import datetime

DATA_ROOT = pathlib.Path(os.environ.get("DATA_ROOT", "C:/ResearchMind2/data"))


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


def load_scratchpad() -> str:
    return read("memory/scratchpad.md", "")


_MAX_SCRATCHPAD_ENTRIES = 25


def update_scratchpad(note: str) -> None:
    existing = load_scratchpad()
    updated = (existing + f"\n\n[{stamp()}]\n{note}").strip()
    # Trim to last _MAX_SCRATCHPAD_ENTRIES entries (split on entry boundary)
    parts = updated.split("\n\n[")
    if len(parts) > _MAX_SCRATCHPAD_ENTRIES:
        trimmed = "\n\n[".join(parts[-_MAX_SCRATCHPAD_ENTRIES:])
        # Restore leading bracket if first part lost it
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
