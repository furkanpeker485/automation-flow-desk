"""Tests run anywhere (macOS, Linux, Windows, CI): a throwaway home, the app's own kit, an in-memory keychain, no
GitHub, and a cheap passphrase stretch."""
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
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
