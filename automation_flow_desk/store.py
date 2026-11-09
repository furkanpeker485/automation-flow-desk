"""Orders on disk: <HOME>/orders/<slug>/order.json, secrets.json (0600), log.txt, workflows/, handoff/, delivery/."""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from . import config

STEPS = ("screen", "check", "build", "handover", "aftercare")
STEP_TITLES = {
    "screen": "Screen the order",
    "check": "Check the server",
    "build": "Build n8n",
    "handover": "Hand over",
    "aftercare": "Aftercare",
}
TIERS = {  # the packages each platform sells, and their prices
    "upwork": {"basic": 110, "standard": 240, "premium": 390},  # Project Catalog 2 (Upwork/katalog/02_n8n.md)
    "fiverr": {"basic": 110},  # the self-host custom offer: Basic only, offered at $100-120 (Fiverr/ozel_teklif_self_host.md)
}
INCLUDED_WORKFLOWS = {"basic": 0, "standard": 1, "premium": 1}  # moved and tested; each more is an add-on
ADDON = {"workflow": 40, "oauth": 30}

FIELDS = {
    # name: (label, default)
    "platform": ("Platform", "upwork"),
    "tier": ("Package", "standard"),
    "client": ("Client's first name", ""),
    "company": ("Company", ""),
    "provider": ("Hosting provider (and plan)", ""),
    "server_ip": ("Server's public IPv4", ""),
    "ssh_user": ("SSH user", "root"),
    "ssh_port": ("SSH port", "22"),
    "ssh_allow": ("Who may reach SSH (CIDR or 'any')", "any"),
    "n8n_host": ("n8n's address (e.g. n8n.example.com)", ""),
    "dns_owner": ("Who manages that domain's DNS", ""),
    "owner_email": ("E-mail of n8n's owner account", ""),
    "owner_first": ("Owner's first name", ""),
    "owner_last": ("Owner's last name", ""),
    "timezone": ("Time zone for schedules (e.g. Europe/Istanbul)", "UTC"),
    "source": ("Moving workflows from", "none"),
    "source_url": ("n8n Cloud / old n8n address", ""),
    "workflows_count": ("How many workflows to move", "0"),
    "services": ("Services the workflows connect to", ""),
    "smtp_host": ("SMTP server for n8n's e-mails (Standard+)", ""),
    "smtp_port": ("SMTP port", "587"),
    "smtp_user": ("SMTP user", ""),
    "smtp_sender": ("Sender address", ""),
    "alert_email": ("E-mail for health alerts (Premium)", ""),
    "workers": ("Workers (Premium queue mode)", "1"),
    "test_to": ("Your test inbox (for the SMTP test e-mail)", ""),
    "lab": ("Lab mode (test VM: no DNS, Caddy's own certificate)", "no"),
}
SECRETS = {
    # name: label (kept only in the order's secrets.json, never shown)
    "smtp_pass": "SMTP password",
    "source_api_key": "n8n Cloud / old n8n API key (to move the workflows)",
    "alert_webhook": "Chat webhook for health alerts: Slack, Discord or Teams (Premium)",
}


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:40] or "order"


class Order:
    def __init__(self, slug: str, data: dict):
        self.slug = slug
        self.data = data

    # -- paths
    @property
    def dir(self) -> Path:
        return config.ORDERS / self.slug

    def path(self, *parts) -> Path:
        return self.dir.joinpath(*parts)

    # -- fields
    def get(self, key, default=""):
        v = self.data.get(key)
        return default if v in (None, "") else v

    def __getitem__(self, key):
        return self.get(key)

    @property
    def host(self) -> str:
        return str(self.get("n8n_host")).strip().lower().removeprefix("https://").removeprefix("http://").rstrip("/")

    @property
    def domain(self) -> str:
        """The zone n8n's address lives in (n8n.example.com → example.com)."""
        parts = self.host.split(".")
        return ".".join(parts[1:]) if len(parts) > 2 else self.host

    @property
    def tier_rank(self) -> int:
        return {"basic": 1, "standard": 2, "premium": 3}.get(self.get("tier"), 1)

    @property
    def included_workflows(self) -> int:
        return INCLUDED_WORKFLOWS.get(self.get("tier"), 0)

    @property
    def workflows_dir(self) -> Path:
        """Drop the client's exported workflow files here (Open folder); the build imports every one."""
        return self.path("workflows")

    def workflow_files(self):
        d = self.workflows_dir
        return sorted(d.glob("*.json")) if d.exists() else []

    @property
    def price(self) -> int:
        return TIERS.get(self.get("platform"), {}).get(self.get("tier"), 0)

    @property
    def title(self) -> str:
        return self.get("company") or self.get("client") or self.slug

    @property
    def lab(self) -> bool:
        return str(self.get("lab")).lower() in ("yes", "true", "1")

    # -- step state
    def step(self, name) -> dict:
        return self.data.setdefault("steps", {}).setdefault(name, {"state": "todo"})

    def set_step(self, name, state, note=""):
        self.data.setdefault("steps", {})[name] = {"state": state, "at": now(), "note": note}

    @property
    def current_step(self) -> str:
        for s in STEPS:
            if self.step(s)["state"] != "done":
                return s
        return "aftercare"

    # -- persistence
    def save(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            os.chmod(self.dir, 0o700)
        # sync: the newer copy of an order wins (microseconds: two saves in one second still order correctly)
        self.data["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        tmp = self.path("order.json.tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path("order.json"))

    def secrets(self) -> dict:
        p = self.path("secrets.json")
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    def set_secret(self, key, value):
        s = self.secrets()
        if value:
            s[key] = value
        else:
            s.pop(key, None)
        self.dir.mkdir(parents=True, exist_ok=True)
        p = self.path("secrets.json")
        p.write_text(json.dumps(s), encoding="utf-8")
        from .system import lock_down
        lock_down(p)

    def log(self, line: str):
        self.dir.mkdir(parents=True, exist_ok=True)
        p = self.path("log.txt")
        if not p.exists():
            p.touch(mode=0o600)
        with p.open("a", encoding="utf-8") as f:
            f.write(line.rstrip("\n") + "\n")


def new_order(fields: dict) -> Order:
    data = {k: fields.get(k, d) for k, (_, d) in FIELDS.items()}
    data["created"] = now()
    base = slugify(f"{data.get('company') or data.get('client') or 'order'}-{data['platform']}")
    slug, n = base, 2
    while (config.ORDERS / slug).exists():
        slug, n = f"{base}-{n}", n + 1
    o = Order(slug, data)
    o.save()
    return o


def load(slug: str) -> Order:
    return Order(slug, json.loads((config.ORDERS / slug / "order.json").read_text(encoding="utf-8")))


def all_orders():
    if not config.ORDERS.exists():
        return []
    out = [load(p.name) for p in config.ORDERS.iterdir() if (p / "order.json").exists()]
    return sorted(out, key=lambda o: o.get("created"), reverse=True)
