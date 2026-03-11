"""Telegram Bot API MCP Server for ResearchMind."""
import os
import pathlib
import requests
from mcp.server.fastmcp import FastMCP

# Load .env
_ENV = pathlib.Path(__file__).parent / ".env"
if _ENV.exists():
    for _line in _ENV.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if not _line or _line.startswith("#") or "=" not in _line:
            continue
        _k, _, _v = _line.partition("=")
        if _k.strip() not in os.environ:
            os.environ[_k.strip()] = _v.strip()

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
BASE = f"https://api.telegram.org/bot{TOKEN}"

mcp = FastMCP("telegram-bot")


@mcp.tool()
def get_me() -> dict:
    """Get bot info."""
    r = requests.get(f"{BASE}/getMe", timeout=10)
    return r.json().get("result", {})


@mcp.tool()
def send_message(chat_id: int, text: str) -> dict:
    """Send a message to a Telegram chat."""
    r = requests.post(
        f"{BASE}/sendMessage",
        json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
        timeout=15,
    )
    return r.json()


@mcp.tool()
def get_updates(limit: int = 10) -> list:
    """Get recent messages sent to the bot (last N updates)."""
    r = requests.get(
        f"{BASE}/getUpdates",
        params={"limit": limit, "allowed_updates": ["message"]},
        timeout=15,
    )
    data = r.json()
    if not data.get("ok"):
        return []
    results = []
    for upd in data.get("result", []):
        msg = upd.get("message", {})
        if msg:
            results.append({
                "update_id": upd["update_id"],
                "chat_id": msg.get("chat", {}).get("id"),
                "from": msg.get("from", {}).get("username"),
                "text": msg.get("text", ""),
                "date": msg.get("date"),
            })
    return results


@mcp.tool()
def get_chat(chat_id: int) -> dict:
    """Get info about a chat."""
    r = requests.get(f"{BASE}/getChat", params={"chat_id": chat_id}, timeout=10)
    return r.json().get("result", {})


if __name__ == "__main__":
    mcp.run()
