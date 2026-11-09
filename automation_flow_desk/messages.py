"""Client messages, read from the order's own platform folder (Upwork/ or Fiverr/: Musteri_Mesajlari.md M1–M10,
ozel_teklif_bakim.md) and filled for the order."""
import re

from . import config

# Placeholders that are instructions *to the client*, never filled.
LITERAL = set()


def _blocks(text: str):
    """Fenced blocks in a Markdown text, in order."""
    return re.findall(r"```[a-z]*\n(.*?)```", text, re.S)


def library(platform: str) -> dict:
    """{'M1': text, ...} from the platform's Musteri_Mesajlari.md: each section's first fenced block."""
    text = config.messages_file(platform).read_text(encoding="utf-8")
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


# Phrases a smaller package leaves out (" and backups", ", and health alerts"): empty is their right value.
MAY_BE_EMPTY = {"<backups>", "<alerts>"}


def fill(text: str, values: dict):
    """Replace <placeholders> (case-insensitive keys); returns (text, [placeholders left])."""
    for key, val in values.items():
        if val or (val == "" and key.lower() in MAY_BE_EMPTY):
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
    return fill(library(order.get("platform"))[msg_id], v)


def support_line(platform: str) -> str:
    """The runbook's support section, in the platform's own words."""
    return block_after(config.messages_file(platform), "## Runbook support line")
