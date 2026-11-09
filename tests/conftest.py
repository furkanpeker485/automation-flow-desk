"""Tests run on a laptop with the gig repo: a throwaway home, the real gig (the checkout this app sits in, the one the
app fetched, or AUTOMATION_FLOW_DESK_GIG), an in-memory keychain, no GitHub, and a cheap passphrase stretch."""
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
SERVICE = "2. Automation-Flow (n8n & Ansible)"
if not os.environ.get("AUTOMATION_FLOW_DESK_GIG"):
    # the app lives in <gig>/2. Automation-Flow (n8n & Ansible)/Tools/automation-flow-desk; else the copy it fetched
    for gig in (HERE.parents[3], Path.home() / ".automation-flow-desk" / "gig"):
        if (gig / SERVICE / "Tools" / "n8n-host").exists():
            os.environ["AUTOMATION_FLOW_DESK_GIG"] = str(gig)
            break
os.environ["AUTOMATION_FLOW_DESK_HOME"] = tempfile.mkdtemp(prefix="automation-flow-desk-test-")
os.environ["AUTOMATION_FLOW_DESK_NO_SYNC"] = "1"
os.environ["AUTOMATION_FLOW_DESK_KDF_N"] = str(2 ** 10)

import keyring  # noqa: E402
from keyring.backend import KeyringBackend  # noqa: E402


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.store = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        self.store.pop((service, username), None)


keyring.set_keyring(MemoryKeyring())
