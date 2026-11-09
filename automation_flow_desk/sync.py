"""Sync: your orders and your SSH key, encrypted, in the automation-flow-desk-data branch. Each order is one encrypted zip
(orders/<order>.bin) plus its last-change time in index.json; the newer side wins, order by order."""
import io
import json
import zipfile
from datetime import datetime, timezone

from . import config, github, vault
from .system import lock_down


def _index() -> dict:
    p = config.DATA / "index.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _save_index(ix: dict):
    (config.DATA / "index.json").write_text(json.dumps(ix, indent=2, sort_keys=True), encoding="utf-8")


def _zip(folder) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(folder.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(folder).as_posix())
    return buf.getvalue()


def _unzip(data: bytes, folder):
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            target = (folder / name).resolve()
            if not str(target).startswith(str(folder.resolve())):  # never outside the order's folder
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(name))
    for secret in ("secrets.json",):
        if (folder / secret).exists():
            lock_down(folder / secret)


def _updated(order_dir) -> str:
    p = order_dir / "order.json"
    if not p.exists():
        return ""
    data = json.loads(p.read_text(encoding="utf-8"))
    return data.get("updated") or data.get("created", "")


def run(master: bytes, log=print, push: bool = True) -> dict:
    """Pull, merge newest-wins, push. Returns counts."""
    github.pull_data()
    ix = _index()
    (config.DATA / "orders").mkdir(parents=True, exist_ok=True)
    config.ORDERS.mkdir(parents=True, exist_ok=True)
    got = sent = 0
    remote = ix.get("orders", {})
    local = {p.name: _updated(p) for p in config.ORDERS.iterdir() if (p / "order.json").exists()}
    for slug, stamp in remote.items():
        if stamp > local.get(slug, ""):
            blob = (config.DATA / "orders" / f"{slug}.bin").read_bytes()
            _unzip(vault.decrypt(master, blob, f"order:{slug}"), config.ORDERS / slug)
            got += 1
    for slug, stamp in local.items():
        if stamp > remote.get(slug, ""):
            data = _zip(config.ORDERS / slug)
            (config.DATA / "orders" / f"{slug}.bin").write_bytes(vault.encrypt(master, data, f"order:{slug}"))
            remote[slug] = stamp
            sent += 1
    ix["orders"] = remote
    # the SSH key the clients' servers trust
    key_blob = config.DATA / "ssh" / "id_ed25519.bin"
    if config.SSH_KEY.exists() and not key_blob.exists():
        key_blob.parent.mkdir(parents=True, exist_ok=True)
        key_blob.write_bytes(vault.encrypt(master, config.SSH_KEY.read_bytes(), "ssh"))
        (config.DATA / "ssh" / "id_ed25519.pub").write_text(config.pubkey() + "\n", encoding="utf-8")
        sent += 1
    elif key_blob.exists() and not config.SSH_KEY.exists():
        config.SSH_DIR.mkdir(parents=True, exist_ok=True)
        config.SSH_KEY.write_bytes(vault.decrypt(master, key_blob.read_bytes(), "ssh"))
        lock_down(config.SSH_KEY)
        pub = config.DATA / "ssh" / "id_ed25519.pub"
        if pub.exists():
            (config.SSH_DIR / "id_ed25519.pub").write_text(pub.read_text(encoding="utf-8"), encoding="utf-8")
        log("✓ Your SSH key is back on this laptop: your clients' servers will let you in.")
        got += 1
    ix["synced"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    _save_index(ix)
    pushed = github.push_data(f"Sync: {sent} sent, {got} received") if push and sent else False
    if got or sent:
        log(f"✓ Sync: {sent} sent, {got} received" + ("" if pushed or not sent else " (push pending)"))
    return {"sent": sent, "got": got}
