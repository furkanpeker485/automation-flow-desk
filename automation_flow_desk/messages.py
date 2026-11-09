"""Client messages, read from the kit (messages.md M1–M10, offers.md) and filled for an order."""
import re

from . import config

# Placeholders that are instructions *to the client*, never filled.
LITERAL = set()


def _blocks(text: str):
    """Fenced blocks in a Markdown text, in order."""
    return re.findall(r"```[a-z]*\n(.*?)```", text, re.S)


def library() -> dict:
    """{'M1': text, ...} from messages.md: each section's first fenced block."""
    text = config.MESSAGES.read_text(encoding="utf-8")
    out = {}
    for m in re.finditer(r"^## (M\d+)\.[^\n]*\n(.*?)(?=^## M\d+\.|\Z)", text, re.S | re.M):
        blocks = _blocks(m.group(2))
        if blocks:
            out[m.group(1)] = blocks[0].rstrip()
    return out


def first_block(path) -> str:
    blocks = _blocks(path.read_text(encoding="utf-8"))
    return blocks[0].rstrip() if blocks else ""


def block_after(path, heading: str) -> str:
    """The first fenced block after a heading (a line starting with `heading`)."""
    text = path.read_text(encoding="utf-8")
    i = text.find(heading)
    blocks = _blocks(text[i:]) if i >= 0 else []
    return blocks[0].rstrip() if blocks else ""


def fill(text: str, values: dict):
    """Replace <placeholders> (case-insensitive keys); returns (text, [placeholders left])."""
    for key, val in values.items():
        if val:
            text = re.sub(re.escape(key), lambda _m, v=str(val): v, text, flags=re.I)
    left = sorted({p for p in re.findall(r"<[^<>\n]{1,60}>", text)} - LITERAL)
    return text, left


def values(order) -> dict:
    """Every placeholder an order can fill."""
    pub = config.pubkey()
    return {
        "<name>": order.get("client"),
        "<SSH public key>": pub,
        "<key comment>": (pub.split() + ["", "", ""])[2],
        "<n8n host>": order.host,
        "<n8n domain>": order.domain,
        "<IP>": order.get("server_ip"),
        "<alerts>": ", and health alerts" if order.get("tier") == "premium" else "",
        "<backups>": " and backups" if order.tier_rank >= 2 else "",
    }


def render(msg_id: str, order, extra: dict = None):
    v = values(order)
    v.update(extra or {})
    return fill(library()[msg_id], v)
