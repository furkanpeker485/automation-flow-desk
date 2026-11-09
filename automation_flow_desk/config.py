"""Where everything lives, on macOS, Linux and Windows.

- HOME: Automation-Flow Desk's own folder on this laptop (~/.automation-flow-desk, or %LOCALAPPDATA%\\AutomationFlowDesk
  on Windows; AUTOMATION_FLOW_DESK_HOME wins). It holds the working copy of your orders and the checkout of the encrypted
  data branch.
- GIG: the gig repo (smtp-relay-gig: every service of the freelance work, Upwork and Fiverr kept apart), fetched by the
  app itself; AUTOMATION_FLOW_DESK_GIG points at another checkout (development, tests). This app reads only its service's
  folder, "2. Automation-Flow (n8n & Ansible)": Tools/ (what every order uses: n8n-host and its Ansible playbook, the
  runbook template) and, for each order, its own platform's folder, Upwork/ or Fiverr/, never the other.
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
GIG_REPO = "smtp-relay-gig"
REPO = Path(os.environ.get("AUTOMATION_FLOW_DESK_GIG") or HOME / "gig")
SERVICE = REPO / "2. Automation-Flow (n8n & Ansible)"
TOOLS = SERVICE / "Tools"
TOOL_DIR = TOOLS / "n8n-host"         # the server tool and its Ansible playbook
RUNBOOK = TOOLS / "Rehberler" / "Runbook_Sablonu.md"
RUNBOOK_CSS = TOOLS / "Rehberler" / "kaynak" / "runbook.css"
PLATFORMS = {"upwork": "Upwork", "fiverr": "Fiverr"}


def platform_dir(platform: str) -> Path:
    """The order's own platform folder: Upwork/ for an Upwork order, Fiverr/ for a Fiverr one, nothing else."""
    if platform not in PLATFORMS:
        raise ValueError(f"Unknown platform '{platform}': upwork or fiverr.")
    return SERVICE / PLATFORMS[platform]


def messages_file(platform: str) -> Path:
    return platform_dir(platform) / "Musteri_Mesajlari.md"


def offer_file(platform: str) -> Path:
    return platform_dir(platform) / "ozel_teklif_bakim.md"


def delivery_note_file() -> Path:
    """Upwork's delivery note (a Fiverr order is delivered with its M8 message)."""
    return platform_dir("upwork") / "teslim_notu.md"


SSH_DIR = Path.home() / ".ssh"
SSH_KEY = SSH_DIR / "id_ed25519"


def pubkey() -> str:
    for name in ("id_ed25519.pub", "id_ecdsa.pub", "id_rsa.pub"):
        p = SSH_DIR / name
        if p.exists():
            return p.read_text(encoding="utf-8").strip()
    return ""
