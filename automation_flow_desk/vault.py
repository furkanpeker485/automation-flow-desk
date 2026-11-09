"""The vault: everything synced to GitHub is encrypted with one random master key (AES-256-GCM).

The master key is stored only wrapped (encrypted) three ways, in vault.json on the data branch:
- by your passphrase (scrypt, slow on purpose, so guessing it is impractical),
- by the recovery key (shown once at setup; the way back if the passphrase is forgotten),
- by each enrolled laptop's device key, which lives only in that laptop's keychain (macOS Keychain, Windows Credential
  Manager, the Linux Secret Service). That is why an enrolled laptop opens without the passphrase, and a new one can't.
Nothing here ever leaves the laptop unencrypted; GitHub stores ciphertext only.
"""
import base64
import json
import os
import secrets
from datetime import datetime, timezone

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from . import config

KDF_N = int(os.environ.get("AUTOMATION_FLOW_DESK_KDF_N", 2 ** 17))  # tests lower it; real vaults use 2^17 (~128 MB, ~0.5 s)
KEYRING_SERVICE = "automation-flow-desk-device"
MIN_PASSPHRASE = 12


class Locked(Exception):
    """Wrong passphrase / recovery key, or this laptop isn't enrolled."""


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def _unb64(s: str) -> bytes:
    return base64.b64decode(s.encode())


def encrypt(key: bytes, data: bytes, aad: str = "") -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, data, aad.encode())


def decrypt(key: bytes, blob: bytes, aad: str = "") -> bytes:
    try:
        return AESGCM(key).decrypt(blob[:12], blob[12:], aad.encode())
    except InvalidTag as e:
        raise Locked("wrong key") from e


def _kdf(secret: str, salt: bytes, n: int) -> bytes:
    return Scrypt(salt=salt, length=32, n=n, r=8, p=1).derive(secret.encode())


def _wrap(kek: bytes, master: bytes, label: str) -> str:
    return _b64(encrypt(kek, master, label))


def _unwrap(kek: bytes, wrapped: str, label: str) -> bytes:
    return decrypt(kek, _unb64(wrapped), label)


def path():
    return config.DATA / "vault.json"


def exists() -> bool:
    return path().exists()


def _load() -> dict:
    return json.loads(path().read_text(encoding="utf-8"))


def _save(v: dict):
    path().parent.mkdir(parents=True, exist_ok=True)
    path().write_text(json.dumps(v, indent=2), encoding="utf-8")


def _recovery_code() -> str:
    raw = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
    return "-".join(raw[i:i + 4] for i in range(0, len(raw), 4))


def create(passphrase: str):
    """A new vault: returns (master key, recovery code). The recovery code is shown once, never stored in clear."""
    if len(passphrase) < MIN_PASSPHRASE:
        raise ValueError(f"The passphrase needs at least {MIN_PASSPHRASE} characters.")
    master, recovery = secrets.token_bytes(32), _recovery_code()
    salt, rsalt = os.urandom(16), os.urandom(16)
    v = {"v": 1, "kdf": {"n": KDF_N, "salt": _b64(salt), "rsalt": _b64(rsalt)},
         "pass": _wrap(_kdf(passphrase, salt, KDF_N), master, "pass"),
         "recovery": _wrap(_kdf(recovery.replace("-", "").upper(), rsalt, KDF_N), master, "recovery"),
         "devices": {}, "created": datetime.now(timezone.utc).strftime("%Y-%m-%d")}
    _save(v)
    return master, recovery


def unlock_passphrase(passphrase: str) -> bytes:
    v = _load()
    try:
        return _unwrap(_kdf(passphrase, _unb64(v["kdf"]["salt"]), v["kdf"]["n"]), v["pass"], "pass")
    except Locked:
        raise Locked("That passphrase doesn't open the vault.") from None


def unlock_recovery(code: str) -> bytes:
    v = _load()
    try:
        return _unwrap(_kdf(code.replace("-", "").replace(" ", "").upper(), _unb64(v["kdf"]["rsalt"]), v["kdf"]["n"]),
                       v["recovery"], "recovery")
    except Locked:
        raise Locked("That recovery key doesn't open the vault.") from None


def change_passphrase(master: bytes, new: str):
    if len(new) < MIN_PASSPHRASE:
        raise ValueError(f"The passphrase needs at least {MIN_PASSPHRASE} characters.")
    v = _load()
    salt = os.urandom(16)
    v["kdf"]["salt"], v["kdf"]["n"] = _b64(salt), KDF_N
    v["pass"] = _wrap(_kdf(new, salt, KDF_N), master, "pass")
    _save(v)


# ------------------------------------------------------------------ devices (this laptop's keychain)
def _keyring():
    try:
        import keyring
        from keyring.backends.fail import Keyring as Fail
        return None if isinstance(keyring.get_keyring(), Fail) else keyring
    except Exception:  # noqa: BLE001 — no keychain on this system: the passphrase is asked each time
        return None


def has_keychain() -> bool:
    return _keyring() is not None


def enroll(master: bytes, device_id: str, name: str) -> bool:
    """Record this laptop in the vault's device list; True if its key went into the keychain (opens by itself)."""
    v = _load()
    entry = {"name": name, "added": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
    kr = _keyring()
    if kr:
        dkey = secrets.token_bytes(32)
        kr.set_password(KEYRING_SERVICE, device_id, _b64(dkey))
        entry["wrapped"] = _wrap(dkey, master, f"device:{device_id}")
    v["devices"][device_id] = entry
    _save(v)
    return bool(kr)


def unlock_device(device_id: str) -> bytes:
    v = _load()
    kr = _keyring()
    entry = v.get("devices", {}).get(device_id)
    if not kr or not entry or "wrapped" not in entry:
        raise Locked("This laptop isn't enrolled.")
    stored = kr.get_password(KEYRING_SERVICE, device_id)
    if not stored:
        raise Locked("This laptop's key isn't in its keychain.")
    return _unwrap(_unb64(stored), entry["wrapped"], f"device:{device_id}")


def devices() -> dict:
    return _load().get("devices", {}) if exists() else {}


def remove_device(device_id: str):
    v = _load()
    v["devices"].pop(device_id, None)
    _save(v)
