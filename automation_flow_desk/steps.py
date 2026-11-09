"""The five steps. Each takes an order and a log callback, saves its state, findings and ready-to-send messages on the
order, and returns them. States: done | waiting (the client must act) | blocked (decline or fix) | failed."""
import io
import json
import re
import socket
import ssl
import tarfile
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from . import config, handover, messages, screening, store, system
from .remote import Remote, exports


def _finish(order, step, state, findings, msgs, note=""):
    order.set_step(step, state, note)
    order.data.setdefault("results", {})[step] = {"findings": findings, "messages": msgs}
    order.save()
    return {"state": state, "findings": findings, "messages": msgs}


def _log_findings(findings, log):
    for level, text in findings:
        log(f"{'✓' if level == 'ok' else '!' if level == 'warn' else '✗'} {text}")


def _remote(order):
    system.ensure_ssh_key()  # made once if this laptop has none; synced, encrypted, to your other laptops
    if not order.get("server_ip"):
        raise ValueError("The server's IP isn't in the order yet (Edit order).")
    return Remote(order.get("server_ip"), order.get("ssh_user", "root"), order.get("ssh_port", "22"))


# --------------------------------------------------------------------------------------------- 1. screen
def screen(order, log=print):
    r = screening.screen(order)
    _log_findings(r.findings, log)
    state = {"go": "done", "ask": "waiting"}[r.verdict]
    return _finish(order, "screen", state, r.findings, r.messages, r.verdict)


# --------------------------------------------------------------------------------------------- 2. check
CHECK_SCRIPT = r"""
. /etc/os-release
echo "OS=$ID $VERSION_ID"
echo "ARCH=$(uname -m)"
echo "RAM_MB=$(free -m | awk '/^Mem:/{print $2}')"
echo "CPUS=$(nproc)"
echo "DISK_GB=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)"
echo "EGRESS=$(curl -4 -s --max-time 8 https://ifconfig.me || true)"
busy=$(ss -Htln '( sport = :80 or sport = :443 )' 2>/dev/null | wc -l); echo "PORTS_BUSY=$busy"
if [ -f /opt/n8n/host.conf ]; then echo STATE=installed; else echo STATE=clean; fi
if command -v dig >/dev/null; then echo "DNS_A=$(dig +short A "$HOST" @1.1.1.1 | tr '\n' ' ')"; else
  echo "DNS_A=$(getent ahostsv4 "$HOST" | awk '{print $1}' | sort -u | tr '\n' ' ')"; fi
if [ "$LISTEN" = 1 ] && [ "$busy" = 0 ]; then  # 40 s of listeners on 80 and 443: can the internet reach them?
  for p in 80 443; do nohup timeout 40 python3 -m http.server "$p" --bind 0.0.0.0 >/dev/null 2>&1 & done
  sleep 2; echo LISTENING=1
fi
echo "DONE=1"
"""


def _reachable(ip: str, port: int) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=6):
            return True
    except OSError:
        return False


def check(order, log=print):
    rem = _remote(order)
    log(f"→ ssh {rem.user}@{rem.host} (as root{'' if rem.user == 'root' else ' via sudo'})")
    rc, out = rem.run(exports({"HOST": order.host, "LISTEN": "1"}) + "\n" + CHECK_SCRIPT)
    facts = dict(l.split("=", 1) for l in out.splitlines() if "=" in l and l.split("=", 1)[0].isupper())
    findings, msgs = [], []
    if facts.get("DONE") != "1":
        hint = "add my SSH key (M1)" if "Permission denied" in out else (
            "passwordless sudo, or log in as root" if "sudo" in out else "check the IP and that SSH is reachable")
        findings.append(("stop", f"Couldn't run the checks on the server: {hint}."))
        if "Permission denied" in out:
            msgs.append(("M1 · Welcome, SSH key and the DNS record", messages.render("M1", order)[0]))
        log(out[-400:])
        return _finish(order, "check", "blocked", findings, msgs)
    ok = lambda c, good, bad, lvl="stop": findings.append(("ok", good) if c else (lvl, bad))
    osv = facts.get("OS", "")
    ok(osv in ("ubuntu 24.04", "ubuntu 22.04"), f"Ubuntu {osv.split()[-1]}", f"Server runs '{osv}': Ubuntu 24.04 needed.")
    ok(facts.get("ARCH") in ("x86_64", "aarch64"), facts.get("ARCH", ""), f"CPU {facts.get('ARCH')} isn't supported.")
    ram, disk, cpus = int(facts.get("RAM_MB") or 0), int(facts.get("DISK_GB") or 0), int(facts.get("CPUS") or 0)
    need = 3500 if order.get("tier") == "premium" else 1800
    ok(ram >= need, f"{ram} MB memory, {cpus} vCPU",
       f"{ram} MB memory: {need // 1000 + 1} GB recommended for {order.get('tier').title()}.", "warn")
    ok(disk >= 20, f"{disk} GB free disk", f"Only {disk} GB free disk: 20 GB recommended.", "warn" if disk >= 8 else "stop")
    egress = facts.get("EGRESS", "")
    if not order.lab:
        ok(egress == order.get("server_ip"), f"The server's public IP is {egress}, as in the order",
           f"The server says its public IP is '{egress or '?'}', not {order.get('server_ip')}: check the order.", "warn")
    a = facts.get("DNS_A", "").split()
    if order.lab:
        findings.append(("ok", "Lab: no DNS record needed (Caddy's own certificate)"))
    elif order.get("server_ip") in a:
        findings.append(("ok", f"DNS: {order.host} → {order.get('server_ip')}"))
    else:
        findings.append(("warn", f"DNS: {order.host} → '{' '.join(a) or 'nothing'}', must be {order.get('server_ip')}: "
                                 "send M2 (the build waits for it)."))
        msgs.append(("M2 · The DNS record for n8n", messages.render("M2", order)[0]))
    if facts.get("LISTENING") == "1":
        reach = {p: _reachable(order.get("server_ip"), p) for p in (80, 443)}
        rem.run("pkill -f 'python3 -m http.server (80|443) --bind' || true")  # the build needs the ports
        if all(reach.values()):
            findings.append(("ok", "Ports 80 and 443 reachable from the internet"))
        else:
            shut = " and ".join(str(p) for p, r in reach.items() if not r)
            findings.append(("stop", f"Port {shut} not reachable from outside: the provider's firewall (M7)."))
            msgs.append(("M7 · Open ports 80 and 443", messages.render("M7", order)[0]))
    elif facts.get("STATE") != "installed" and facts.get("PORTS_BUSY", "0") != "0":
        findings.append(("stop", "Something already listens on port 80 or 443 (another web server): ask the client."))
    if facts.get("STATE") == "installed":
        findings.append(("warn", "n8n-host is already installed: the build re-runs it (safe; keeps every key and password)."))
    _log_findings(findings, log)
    state = "blocked" if any(f[0] == "stop" for f in findings) else "done"
    return _finish(order, "check", state, findings, msgs)


# --------------------------------------------------------------------------------------------- 3. build
def fetch_workflows(order, log=print) -> int:
    """Every workflow from the client's n8n Cloud (or old n8n) through its public API, into the order's workflows folder."""
    url, key = order.get("source_url").rstrip("/"), order.secrets().get("source_api_key")
    if not (url and key):
        return 0
    order.workflows_dir.mkdir(parents=True, exist_ok=True)
    cursor, n = "", 0
    while True:
        q = f"{url}/api/v1/workflows?limit=100" + (f"&cursor={cursor}" if cursor else "")
        req = urllib.request.Request(q, headers={"X-N8N-API-KEY": key, "Accept": "application/json",
                                                 "User-Agent": "automation-flow-desk"})
        with urllib.request.urlopen(req, timeout=30) as r:
            page = json.loads(r.read().decode())
        for wf in page.get("data", []):
            keep = {k: wf[k] for k in ("name", "nodes", "connections", "settings", "staticData", "pinData") if k in wf}
            keep["active"] = False
            name = re.sub(r"[^A-Za-z0-9._-]+", "-", wf.get("name", "workflow")).strip("-")[:60] or "workflow"
            (order.workflows_dir / f"{name}-{wf.get('id', n)}.json").write_text(
                json.dumps(keep, indent=2, ensure_ascii=False), encoding="utf-8")
            n += 1
        cursor = page.get("nextCursor") or ""
        if not cursor:
            break
    log(f"✓ {n} workflow{'s' if n != 1 else ''} fetched from {url}")
    return n


def credentials_needed(order) -> list:
    """'Name (type)' of every credential the order's workflows use: they don't travel with workflows."""
    seen = {}
    for f in order.workflow_files():
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        for wf in data if isinstance(data, list) else [data]:
            for node in wf.get("nodes", []):
                for ctype, cred in (node.get("credentials") or {}).items():
                    name = cred.get("name") if isinstance(cred, dict) else str(cred)
                    seen[f"{name} ({ctype})"] = 1
    return sorted(seen)


def _clean(info):
    """Owned by root in the archive (tar as root keeps the owner it finds); never caches or macOS metadata."""
    if "__pycache__" in info.name or info.name.split("/")[-1] in (".DS_Store",) or "/._" in info.name:
        return None
    info.uid = info.gid = 0
    info.uname = info.gname = "root"
    return info


def _tar(files) -> bytes:
    """files: [(path on disk, name in the archive)]; directories recursively; never __pycache__."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for path, arc in files:
            t.add(str(path), arcname=arc, filter=_clean)
    return buf.getvalue()


def _env(order):
    s = order.secrets()
    env = {
        "TIER": order.get("tier"), "N8N_HOST": order.host, "PUBLIC_IP": order.get("server_ip"),
        "LE_EMAIL": order.get("owner_email"), "SERVER_TZ": order.get("timezone") or "UTC",
        "SSH_ALLOW": order.get("ssh_allow") or "any", "OWNER_EMAIL": order.get("owner_email"),
        "OWNER_FIRST": order.get("owner_first") or (order.get("client") or "Admin").split()[0],
        "OWNER_LAST": order.get("owner_last") or "n8n", "ASSUME_YES": "1",
        "TLS_MODE": "internal" if order.lab else "letsencrypt",
    }
    if order.tier_rank >= 2 and order.get("smtp_host"):
        env.update(SMTP_HOST=order.get("smtp_host"), SMTP_PORT=order.get("smtp_port") or "587",
                   SMTP_USER=order.get("smtp_user"), SMTP_PASS=s.get("smtp_pass"),
                   SMTP_SENDER=order.get("smtp_sender") or order.get("smtp_user"))
    if order.get("tier") == "premium":
        env.update(WORKERS=order.get("workers") or "1", ALERT_EMAIL=order.get("alert_email"),
                   ALERT_WEBHOOK=s.get("alert_webhook"))
    return env


def https_from_outside(order) -> tuple:
    """(ok, detail): n8n's /healthz over the internet, with a certificate this laptop trusts."""
    try:
        with urllib.request.urlopen(f"https://{order.host}/healthz", timeout=15,
                                    context=ssl.create_default_context()) as r:
            return r.status == 200, f"HTTP {r.status}"
    except (OSError, ssl.SSLError) as e:
        return False, str(getattr(e, "reason", e))[:120]


def build(order, log=print):
    findings, msgs = [], []
    if order.get("source") != "none" and order.secrets().get("source_api_key") and order.get("source_url"):
        try:
            fetch_workflows(order, log)
        except (OSError, ValueError) as e:
            findings.append(("warn", f"Couldn't fetch the workflows from {order.get('source_url')}: {e}. Drop their "
                                     "exported files in the order's workflows folder instead."))
    rem = _remote(order)
    log("→ copying n8n-host and its Ansible playbook to the server")
    kit = order.path("kit.tgz")
    kit.write_bytes(_tar([(config.TOOL_DIR, "n8n-host")]))
    rc, out = rem.put(kit, "/tmp/n8n-host.tgz")
    kit.unlink(missing_ok=True)
    if rc:
        return _finish(order, "build", "failed", [("stop", f"Couldn't copy the tool: {out}")], [])
    wfs = order.workflow_files()
    if wfs:
        log(f"→ copying {len(wfs)} workflow file{'s' if len(wfs) != 1 else ''} to import")
        w = order.path("workflows.tgz")
        w.write_bytes(_tar([(f, f.name) for f in wfs]))
        rc, out = rem.put(w, "/tmp/n8n-import.tgz")
        w.unlink(missing_ok=True)
        if rc:
            return _finish(order, "build", "failed", [("stop", f"Couldn't copy the workflows: {out}")], [])
    tests = []
    if order.get("test_to") and order.get("smtp_host") and order.tier_rank >= 2:
        tests.append(f"n8n-host smtp-test {order.get('test_to')} || true")
    if order.get("tier") == "premium" and (order.get("alert_email") or order.secrets().get("alert_webhook")):
        tests.append("n8n-host alert-test || true")
    script = f"""
{exports(_env(order))}
rm -rf /tmp/n8n-host-kit && mkdir -p /tmp/n8n-host-kit && tar -C /tmp/n8n-host-kit -xzf /tmp/n8n-host.tgz
install -d -m 711 /opt/n8n && install -d -m 750 -g 1000 /opt/n8n/import
if [ -f /tmp/n8n-import.tgz ]; then tar -C /opt/n8n/import -xzf /tmp/n8n-import.tgz && rm -f /tmp/n8n-import.tgz; fi
/tmp/n8n-host-kit/n8n-host/n8n-host deploy; rc=$?
echo "DEPLOY_RC=$rc"
[ $rc -eq 0 ] || exit $rc
{chr(10).join(tests)}
for f in /opt/n8n/handoff/*.md; do echo "=== FILE $(basename "$f")"; cat "$f"; done
echo "=== END"
"""
    log("→ deploy with the Ansible playbook, first boot, owner, import, backups, verify (unattended; 5–15 min)")
    files, cur = {}, None

    def on_line(line):
        nonlocal cur
        if line.startswith("=== FILE "):
            cur = line[9:].strip()
            files[cur] = []
            return
        if line == "=== END":
            cur = None
            return
        if cur:
            files[cur].append(line)
            return
        log(line)

    rc, out = rem.run(script, on_line=on_line)
    hd = order.path("handoff")
    hd.mkdir(parents=True, exist_ok=True)
    for name, lines in files.items():
        p = hd / name
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        system.lock_down(p)
    m = re.search(r"Result: (\d+)/(\d+) checks passed", out)
    ver = re.search(r"^\| n8n \| ([0-9.]+) \|", "\n".join(files.get("server-report.md", [])), re.M)
    order.data["checks"] = f"{m.group(1)}/{m.group(2)}" if m else ""
    order.data["n8n_version"] = ver.group(1) if ver else ""
    deploy_rc = re.search(r"DEPLOY_RC=(\d+)", out)
    if not deploy_rc or deploy_rc.group(1) != "0":
        if "DNS_MISSING=" in out:
            findings.append(("warn", f"The DNS record for {order.host} isn't there yet: send M2; Continue once it is."))
            msgs.append(("M2 · The DNS record for n8n", messages.render("M2", order)[0]))
            _log_findings(findings, log)
            return _finish(order, "build", "waiting", findings, msgs)
        why = re.findall(r"✗ (.*)", out)
        findings.append(("stop", "The deploy stopped: " + (why[-1] if why else "see the log") + "."))
        _log_findings(findings, log)
        return _finish(order, "build", "failed", findings, msgs)
    if m and m.group(1) == m.group(2):
        findings.append(("ok", f"All {m.group(2)} checks passed on the server"))
    elif m:
        failed = re.findall(r"✗ (.*)", out)
        findings.append(("warn", f"{m.group(1)}/{m.group(2)} checks passed. Not yet: " + "; ".join(failed[-6:])))
    if "owner-login.md" in files:
        findings.append(("ok", f"Owner account and encryption key saved (handoff/owner-login.md)"))
    imported = re.search(r"Workflows in n8n now: (\d+)", out)
    if imported:
        findings.append(("ok", f"Workflows in n8n: {imported.group(1)}"))
    if "test e-mail sent" in out:
        findings.append(("ok", f"SMTP works: test e-mail sent to {order.get('test_to')}"))
    elif order.get("test_to") and order.get("smtp_host") and order.tier_rank >= 2:
        findings.append(("warn", "The SMTP test e-mail failed: check the SMTP answers (Edit order), then Run again."))
    if "Test alert sent." in out:
        findings.append(("ok", "Health alerts work: a test alert was sent"))
    if not order.lab:
        good, detail = https_from_outside(order)
        findings.append(("ok", f"https://{order.host} answers from the internet with a trusted certificate") if good else
                        ("warn", f"https://{order.host} doesn't answer from here yet ({detail}): DNS or the provider's "
                                 "firewall (M2, M7). Recheck in a few minutes."))
    creds = credentials_needed(order)
    if creds:
        msgs.append(("M6 · Reconnect your credentials",
                     messages.render("M6", order, {"<credentials>": "\n".join(f"• {c}" for c in creds)})[0]))
        findings.append(("ok", f"{len(creds)} credential{'s' if len(creds) != 1 else ''} to reconnect in the new n8n (M6)"))
    _log_findings(findings, log)
    stops = [f for f in findings if f[0] == "stop"]
    warns = [f for f in findings if f[0] == "warn"]
    state = "failed" if stops else ("waiting" if warns or not (m and m.group(1) == m.group(2)) else "done")
    return _finish(order, "build", state, findings, msgs, order.data["checks"])


# --------------------------------------------------------------------------------------------- 4. hand over
def handover_step(order, log=print):
    hd = order.path("handoff")
    report = (hd / "server-report.md").read_text(encoding="utf-8") if (hd / "server-report.md").exists() else ""
    out = order.path("delivery")
    out.mkdir(parents=True, exist_ok=True)
    findings, msgs, files = [], [], []
    text, left = handover.runbook(order, report)
    rb = out / "runbook.md"
    rb.write_text(text, encoding="utf-8")
    ok, o = handover.pdf(rb)
    findings.append(("ok", "Runbook PDF made") if ok else ("warn", f"Runbook PDF not made: {o[-200:]}"))
    files.append((rb.with_suffix(".pdf") if ok else rb, None))
    for name in ("owner-login.md", "server-report.md"):
        if (hd / name).exists():
            files.append((hd / name, None))
    if not (hd / "owner-login.md").exists():
        findings.append(("warn", "No owner-login.md from the server: run the build again first."))
    if order.get("tier") == "premium":
        files.append((config.TOOL_DIR, "ansible-playbook"))
        conf = out / "host.conf.example"
        conf.write_text(handover.host_conf_example(order), encoding="utf-8")
        files.append((conf, "ansible-playbook/host.conf.example"))
        findings.append(("ok", "Ansible playbook included (ansible-playbook/, with this server's answers minus secrets)"))
    note, nleft = handover.delivery_note(order, report)
    left += nleft
    msgs.append(("Delivery message (paste with the zip)", note))
    end = (datetime.now(timezone.utc) + timedelta(days=14)).strftime("%Y-%m-%d")
    msgs.append(("M10 · Remove my access afterwards", messages.render("M10", order, {"<warranty end>": end})[0]))
    z = handover.bundle(order, files)
    findings.append(("ok", f"Package ready: {system.short(z)}"))
    left = sorted(set(left))
    if left:
        findings.append(("warn", "Fill these before sending (Edit order, or the files in delivery/): " + ", ".join(left)))
    _log_findings(findings, log)
    order.data["delivered_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return _finish(order, "handover", "waiting" if left else "done", findings, msgs)


# --------------------------------------------------------------------------------------------- 5. aftercare
def aftercare(order, log=print):
    findings, msgs = [], []
    delivered = order.get("delivered_at")
    if order.get("platform") == "upwork":  # the platform alone decides: never the other platform's texts
        if delivered:
            end = datetime.strptime(delivered, "%Y-%m-%d") + timedelta(days=14)
            days = (end - datetime.utcnow()).days
            findings.append(("ok" if days >= 0 else "warn",
                             f"Warranty ends {end:%Y-%m-%d} ({days} days left)" if days >= 0 else
                             f"Warranty ended {end:%Y-%m-%d}: further work is a separate contract"))
        else:
            findings.append(("warn", "Not handed over yet: the 14-day warranty starts at delivery."))
        msgs.append(("Monitoring retainer offer", messages.first_block(config.offer_file("upwork"))))
    else:
        findings.append(("ok", "Fiverr: every job after delivery is a custom offer (M9)."))
        msgs.append(("Monthly maintenance offer",
                     messages.fill(messages.first_block(config.offer_file("fiverr")), messages.values(order))[0]))
        msgs.append(("M9 · A question after delivery", messages.render("M9", order)[0]))
    if order.get("retainer") == "yes" and order.get("server_ip"):
        log("→ monthly check on the server")
        rem = _remote(order)
        rc, out = rem.run("n8n-host status; n8n-host verify", on_line=log)
        m = re.search(r"Result: (\d+)/(\d+)", out)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m")
        rp = order.path("delivery", f"monthly-check-{stamp}.txt")
        rp.write_text(out, encoding="utf-8")
        findings.append(("ok" if m and m.group(1) == m.group(2) else "warn",
                         f"Monthly check {stamp}: {m.group(0) if m else 'no result'} (saved {rp.name})"))
    _log_findings(findings, log)
    return _finish(order, "aftercare", "done", findings, msgs)


RUN = {"screen": screen, "check": check, "build": build, "handover": handover_step, "aftercare": aftercare}


# --------------------------------------------------------------------------------------------- recheck (any time)
RECHECK_SCRIPT = r"""
if command -v dig >/dev/null; then echo "DNS_A=$(dig +short A "$HOST" @1.1.1.1 | tr '\n' ' ')"; fi
if command -v n8n-host >/dev/null; then n8n-host verify 2>&1 | grep -E '✓|✗|Result:'; else echo "NOT_INSTALLED=1"; fi
"""


def recheck(order, log=print):
    """Any time: the DNS record, n8n from the internet, and every check on the server."""
    rem = _remote(order)
    log(f"→ recheck on {rem.host}: DNS, HTTPS from outside, every server check")
    rc, out = rem.run(exports({"HOST": order.host}) + "\n" + RECHECK_SCRIPT)
    findings, msgs = [], []
    a = (re.search(r"^DNS_A=(.*)$", out, re.M) or [None, ""])[1].split()
    if not order.lab:
        if order.get("server_ip") in a:
            findings.append(("ok", f"DNS: {order.host} → {order.get('server_ip')}"))
        else:
            findings.append(("warn", f"DNS: {order.host} → '{' '.join(a) or 'nothing'}': send M2."))
            msgs.append(("M2 · The DNS record for n8n", messages.render("M2", order)[0]))
        good, detail = https_from_outside(order)
        findings.append(("ok", f"https://{order.host} answers from the internet") if good else
                        ("warn", f"https://{order.host} doesn't answer from here ({detail})"))
    m = re.search(r"Result: (\d+)/(\d+)", out)
    if "NOT_INSTALLED=1" in out:
        findings.append(("warn", "n8n-host isn't installed yet: run the build."))
    elif m:
        failed = re.findall(r"✗ (.*)", out)
        findings.append(("ok", f"All {m.group(2)} server checks pass") if m.group(1) == m.group(2) else
                        ("warn", f"{m.group(1)}/{m.group(2)} server checks pass. Not yet: " + "; ".join(failed[-6:])))
        order.data["checks"] = f"{m.group(1)}/{m.group(2)}"
    _log_findings(findings, log)
    good = all(level == "ok" for level, _ in findings) and bool(m)
    order.data.setdefault("results", {})["recheck"] = {"findings": findings, "messages": msgs, "at": store.now()}
    if good and order.step("build")["state"] == "waiting":
        order.set_step("build", "done", "recheck: all in place")
        log("✓ Everything the build was waiting for is in place: the build is done.")
    order.save()
    return {"state": "done" if good else "waiting", "findings": findings, "messages": msgs}


RUN["recheck"] = recheck  # not one of the five steps: `automation-flow-desk run <order> recheck`, or the Recheck button
