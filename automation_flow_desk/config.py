"""Where everything lives, on macOS, Linux and Windows.

- HOME: Automation-Flow Desk's own folder on this laptop (~/.automation-flow-desk, or %LOCALAPPDATA%\\AutomationFlowDesk
  on Windows; AUTOMATION_FLOW_DESK_HOME wins). It holds the working copy of your orders and the checkout of the encrypted
  data branch.
- KIT: what the app sends and runs (the server tool n8n-host with its Ansible playbook, every message, the runbook),
  inside the app's own repo, so it updates with the app; AUTOMATION_FLOW_DESK_KIT points at another copy (tests).
"""
import os
import sys
from pathlib import Path


def _home() -> Path:
    if os.environ.get("AUTOMATION_FLOW_DESK_HOME"):
        return Path(os.environ["AUTOMATION_FLOW_DESK_HOME"])
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "AutomationFlowDesk"
    return Path.home() / ".automation-flow-desk"


HOME = _home()
ORDERS = HOME / "orders"          # plain working copy (this laptop only)
DATA = HOME / "data"              # checkout of the automation-flow-desk-data branch (encrypted)
SETTINGS = HOME / "settings.json"  # GitHub user, device id and name; never a secret

GITHUB_OWNER = os.environ.get("AUTOMATION_FLOW_DESK_OWNER", "furkanpeker485")
APP_REPO = "automation-flow-desk"
DATA_BRANCH = "automation-flow-desk-data"

APP_DIR = Path(__file__).resolve().parents[1]
KIT = Path(os.environ.get("AUTOMATION_FLOW_DESK_KIT") or APP_DIR / "kit")
TOOL_DIR = KIT / "n8n-host"         # the server tool and its Ansible playbook
MESSAGES = KIT / "messages.md"
RUNBOOK = KIT / "runbook.md"
RUNBOOK_CSS = KIT / "runbook.css"
DELIVERY_NOTE = KIT / "delivery-note.md"
OFFERS = KIT / "offers.md"

SSH_DIR = Path.home() / ".ssh"
SSH_KEY = SSH_DIR / "id_ed25519"


def pubkey() -> str:
    for name in ("id_ed25519.pub", "id_ecdsa.pub", "id_rsa.pub"):
        p = SSH_DIR / name
        if p.exists():
            return p.read_text(encoding="utf-8").strip()
    return ""
