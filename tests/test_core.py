"""The parts that decide things: messages, screening, intake, the runbook and delivery note, the zip, the build's
reading of the server's output, moving workflows, and the app."""
import asyncio
import io
import json
import os
import shutil
import subprocess
import tarfile
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from automation_flow_desk import config, handover, intake, messages, screening, steps, store

TOOLS = config.TOOLS


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ORDERS", tmp_path / "orders")
    monkeypatch.setattr(screening, "a_records", lambda h: [])  # no network in tests
    monkeypatch.setattr(screening, "dns_home", lambda d: "Cloudflare")
    yield tmp_path


def order(**kw):
    base = dict(platform="upwork", tier="standard", client="Ana", company="Kestrel Freight", provider="Hetzner CX22",
                server_ip="203.0.113.10", ssh_user="root", n8n_host="n8n.kestrel.example", owner_email="ana@kestrel.example",
                owner_first="Ana", owner_last="Silva", timezone="Europe/London", source="none", workflows_count="0",
                smtp_host="smtp.office365.com", smtp_port="587", smtp_user="n8n@kestrel.example",
                smtp_sender="n8n@kestrel.example")
    base.update(kw)
    o = store.new_order(base)
    o.set_secret("smtp_pass", "pw")
    return o


REPORT = """# n8n server report: n8n.kestrel.example

| | |
|---|---|
| Address | https://n8n.kestrel.example |
| Server | 203.0.113.10, Ubuntu 24.04.3 LTS, x86_64 |
| Package | {tier} |
| n8n | 2.47.3 |
| PostgreSQL | 16 |
| Queue mode | Redis 7, 2 worker(s), 10 executions each |
| Certificate | Let's Encrypt, renewed by Caddy |
| Checks | 21/21 |
| Backups | nightly 02:30 UTC, kept 14 days, /opt/n8n/backups; restore test: passed 2026-11-09 n8n-x.tar.gz (workflows/credentials/users 3/0/1) |
| Health alerts | every 5 min → ops@kestrel.example and a chat webhook |
"""


# ---------------------------------------------------------------- messages (kit/messages.md)
@pytest.mark.parametrize("platform", ["upwork", "fiverr"])
def test_every_message_is_read_from_its_own_platform(platform):
    assert {f"M{i}" for i in range(1, 11)} <= set(messages.library(platform))
    other = {"upwork": "fiverr", "fiverr": "upwork"}[platform]
    assert other not in config.messages_file(platform).read_text(encoding="utf-8").lower()


def test_m1_is_filled_with_the_address_the_ip_and_the_key(monkeypatch):
    monkeypatch.setattr(config, "pubkey", lambda: "ssh-ed25519 AAAAKEY me@laptop")
    text, left = messages.render("M1", order())
    assert "Hi Ana," in text and "https://n8n.kestrel.example" in text and "203.0.113.10" in text
    assert "ssh-ed25519 AAAAKEY me@laptop" in text and "kestrel.example's DNS" in text
    assert left == []


# ---------------------------------------------------------------- screening
def test_a_clean_order_goes_with_the_welcome():
    r = screening.screen(order())
    assert r.verdict == "go", r.findings
    assert [t for t, _ in r.messages] == ["M1 · Welcome, SSH key and the DNS record"]


def test_workflows_beyond_the_package_and_oauth_are_named_as_extras():
    r = screening.screen(order(source="cloud", workflows_count="3", services="Gmail, Google Sheets and Slack"))
    texts = " ".join(t for _, t in r.findings)
    assert "3 workflows to move, 1 included: 2 more are an add-on" in texts
    titles = [t for t, _ in r.messages]
    assert "M4 · Move your workflows from n8n Cloud" in titles
    m5 = dict(r.messages)["M5 · Extras outside the package"]
    assert "the other 2 are $40 each ($80 in all)" in m5 and "(Google, Slack)" in m5  # Google once, not per product


def test_one_extra_workflow_reads_right_and_files_on_hand_need_no_api_key():
    o = order(source="cloud", workflows_count="2")
    o.workflows_dir.mkdir(parents=True)
    (o.workflows_dir / "a.json").write_text("{}")
    r = screening.screen(o)
    assert any("1 more is an add-on" in t for _, t in r.findings)
    assert "M4 · Move your workflows from n8n Cloud" not in [t for t, _ in r.messages]


@pytest.mark.parametrize("kw,expect", [
    (dict(n8n_host="not a host"), "isn't a host name"),
    (dict(tier="premium"), "no destination for health alerts"),
    (dict(smtp_host=""), "SMTP for n8n's e-mails not complete"),
])
def test_what_needs_asking(kw, expect):
    r = screening.screen(order(**kw))
    assert r.verdict == "ask" and any(expect in t for _, t in r.findings), r.findings


def test_a_record_pointing_elsewhere_asks_for_m2(monkeypatch):
    monkeypatch.setattr(screening, "a_records", lambda h: ["198.51.100.7"])
    r = screening.screen(order())
    assert "M2 · The DNS record for n8n" in [t for t, _ in r.messages]


# ---------------------------------------------------------------- intake (paste the requirements page)
UPWORK_ANSWERS = """Your server: the hoster and plan name, its IP, and how you'll give me SSH access (root or a sudo user). Ubuntu 24.04, 2+ vCPU, 4 GB RAM (Advanced: 8 GB), 30 GB disk.
Hetzner CX32, IP 203.0.113.10, user deploy (sudo), your key is added
Which address should n8n use (e.g. n8n.yourcompany.com), and who controls that domain's DNS?
automations.kestrel.example, our agency Pixel & Co manages DNS
E-mail and name for n8n's owner account (your first login)?
Ana Silva, ana@kestrel.example
Are you moving from n8n Cloud or another n8n? If yes, how many workflows, and its address (like https://yourname.app.n8n.cloud)?
Yes, n8n Cloud, about 4 workflows at https://kestrel.app.n8n.cloud
Which services will your workflows connect to (Google, Microsoft, Slack, HubSpot...)?
HubSpot, Gmail, Slack
SMTP for n8n's own e-mails (Standard and Advanced): server, port, user and sender address? The password goes in our messages, never here. Or say none.
smtp.office365.com 587, user n8n@kestrel.example, sender n8n@kestrel.example
Time zone for your workflows' schedules (e.g. Europe/London)?
Europe/London
Advanced: where should health alerts go (an e-mail, and/or a Slack, Discord or Teams webhook)? Others: write n/a.
ops@kestrel.example and https://hooks.slack.com/services/T000/B000/XXXX
Who may reach SSH on the server: an IP range (e.g. your office 203.0.113.0/24), or anyone?
198.51.100.0/24
"""


def test_paste_fills_the_order():
    f = intake.parse(UPWORK_ANSWERS)
    assert f["server_ip"] == "203.0.113.10" and f["ssh_user"] == "deploy" and f["provider"].startswith("Hetzner CX32")
    assert f["n8n_host"] == "automations.kestrel.example" and "Pixel" in f["dns_owner"]
    assert (f["owner_email"], f["owner_first"], f["owner_last"]) == ("ana@kestrel.example", "Ana", "Silva")
    assert (f["source"], f["workflows_count"], f["source_url"]) == ("cloud", "4", "https://kestrel.app.n8n.cloud")
    assert f["services"].startswith("HubSpot")
    assert (f["smtp_host"], f["smtp_port"], f["smtp_user"], f["smtp_sender"]) == (
        "smtp.office365.com", "587", "n8n@kestrel.example", "n8n@kestrel.example")
    assert f["timezone"] == "Europe/London" and f["alert_email"] == "ops@kestrel.example"
    assert f["_alert_webhook"].startswith("https://hooks.slack.com/") and f["ssh_allow"] == "198.51.100.0/24"


def test_no_answers_stay_empty():
    f = intake.parse("Are you moving from n8n Cloud or another n8n? If yes, how many workflows, and its address?\n"
                     "No, starting fresh\nSMTP for n8n's own e-mails (Standard and Advanced): server, port, user and "
                     "sender address? The password goes in our messages, never here. Or say none.\nnone\n"
                     "Advanced: where should health alerts go (an e-mail, and/or a Slack, Discord or Teams webhook)? "
                     "Others: write n/a.\nn/a\n")
    assert f == {"source": "none"}


# ---------------------------------------------------------------- the runbook and the delivery note
def test_basic_runbook_keeps_only_its_sections_numbered_and_filled():
    o = order(tier="basic", smtp_host="")
    t, left = handover.runbook(o, REPORT.format(tier="basic"))
    heads = [l for l in t.splitlines() if l.startswith("## ")]
    assert heads == ["## 1. What you have", "## 2. Signing in", "## 3. Workflows and credentials",
                     "## 4. Everyday commands (on the server)", "## 5. Updates", "## 6. Support"]
    assert "[Basic]" not in t and "<!--" not in t and left == [], left
    assert "n8n 2.47.3" in t and "x86_64" in t and "Europe/London" in t and "Redis" not in t


def test_premium_runbook_has_queue_mode_alerts_and_the_ansible_rebuild():
    o = order(tier="premium", alert_email="ops@kestrel.example", ssh_allow="198.51.100.0/24")
    t, left = handover.runbook(o, REPORT.format(tier="premium"))
    assert "Queue mode" in t and "2 worker(s)" in t and "ops@kestrel.example and a chat webhook" in t
    assert "Rebuild the server yourself (Ansible)" in t and "only from 198.51.100.0/24" in t
    assert "passed 2026-11-09" in t and left == [], left


def test_standard_without_smtp_says_how_to_add_it():
    t, _ = handover.runbook(order(smtp_host=""), REPORT.format(tier="standard"))
    assert "n8n has no SMTP server yet" in t and "<smtp host>" not in t


def test_upwork_delivery_note_lists_what_the_package_has():
    note, left = handover.delivery_note(order(tier="premium", alert_email="ops@kestrel.example"),
                                        REPORT.format(tier="premium"))
    assert "Every check passed: 21/21" in note and "Queue mode: Redis 7, 2 worker(s)" in note
    assert "Health alerts every 5 minutes → ops@kestrel.example" in note and left == [], left
    basic, _ = handover.delivery_note(order(tier="basic", smtp_host=""), REPORT.format(tier="basic"))
    assert "Nightly backups" not in basic and "Queue mode" not in basic and "\n\n\n" not in basic


def test_fiverr_delivery_is_m8():
    note, left = handover.delivery_note(order(platform="fiverr", tier="basic", smtp_host=""), REPORT.format(tier="basic"))
    assert "Your n8n is ready: https://n8n.kestrel.example" in note and "21/21" in note and left == []


def test_the_premium_zip_carries_the_playbook_and_no_secret(home):
    o = order(tier="premium")
    conf = home / "host.conf.example"
    conf.write_text(handover.host_conf_example(o))
    assert "SMTP_PASS=\n" in conf.read_text() and "pw" not in conf.read_text().split("SMTP_PASS=")[1]
    (TOOLS / "n8n-host" / "__pycache__").mkdir(exist_ok=True)
    try:
        z = handover.bundle(o, [(conf, "ansible-playbook/host.conf.example"), (TOOLS / "n8n-host", "ansible-playbook")])
    finally:
        shutil.rmtree(TOOLS / "n8n-host" / "__pycache__", ignore_errors=True)
    names = zipfile.ZipFile(z).namelist()
    assert "ansible-playbook/n8n-host" in names and "ansible-playbook/playbook/site.yml" in names
    assert "ansible-playbook/host.conf.example" in names and not any("__pycache__" in n for n in names)


# ---------------------------------------------------------------- the build, read from the server's output
BUILD_OUT = """━━ 7/8 Verification ━━
  ✓ n8n running
  Result: 14/14 checks passed.
  ✓ Imported post-leads.json
  ✓ Workflows in n8n now: 1
DEPLOY_RC=0
  ✓ SMTP login works, test e-mail sent to me@example.com
=== FILE server-report.md
| n8n | 2.47.3 |
=== FILE owner-login.md
| Password | `Secret123Q7x` |
=== END"""


class FakeRemote:
    def __init__(self, out, rc=0):
        self.out, self.rc, self.scripts, self.puts, self.user, self.host = out, rc, [], [], "root", "203.0.113.10"

    def put(self, local, remote_path):
        self.puts.append((local.read_bytes(), remote_path))
        return 0, ""

    def run(self, script, on_line=None, root=True, timeout=None):
        self.scripts.append(script)
        for line in self.out.splitlines():
            if on_line:
                on_line(line)
        return self.rc, self.out


def _workflow(o):
    o.workflows_dir.mkdir(parents=True, exist_ok=True)
    (o.workflows_dir / "post-leads.json").write_text(json.dumps({"name": "Post leads", "nodes": [
        {"name": "Slack", "type": "n8n-nodes-base.slack", "credentials": {"slackApi": {"id": "7", "name": "Slack account"}}},
        {"name": "Sheet", "type": "n8n-nodes-base.googleSheets",
         "credentials": {"googleSheetsOAuth2Api": {"id": "8", "name": "Ana's Google"}}}]}))


def test_build_reads_the_result_keeps_the_handoff_and_lists_credentials(monkeypatch):
    o = order(test_to="me@example.com", lab="yes")
    _workflow(o)
    fake = FakeRemote(BUILD_OUT)
    monkeypatch.setattr(steps, "_remote", lambda order: fake)
    r = steps.build(o, log=lambda l: None)
    assert r["state"] == "done", r["findings"]
    assert store.load(o.slug).get("checks") == "14/14" and store.load(o.slug).get("n8n_version") == "2.47.3"
    p = o.path("handoff", "owner-login.md")
    assert "Secret123Q7x" in p.read_text()
    if os.name != "nt":
        assert oct(p.stat().st_mode)[-3:] == "600"
    m6 = dict(r["messages"])["M6 · Reconnect your credentials"]
    assert "• Ana's Google (googleSheetsOAuth2Api)" in m6 and "• Slack account (slackApi)" in m6
    script = fake.scripts[0]
    assert "export TLS_MODE=internal" in script and "export SMTP_PASS=pw" in script  # secrets on stdin, never argv
    assert "n8n-host smtp-test me@example.com" in script
    kit = tarfile.open(fileobj=io.BytesIO(fake.puts[0][0]))
    assert {m.uid for m in kit.getmembers()} == {0} and "n8n-host/playbook/site.yml" in kit.getnames()
    assert fake.puts[1][1] == "/tmp/n8n-import.tgz"


def test_build_waits_for_the_dns_record(monkeypatch):
    o = order()
    monkeypatch.setattr(steps, "_remote", lambda order: FakeRemote(
        "  ✗ DNS: n8n.kestrel.example points to 'nothing'\nDNS_MISSING=n8n.kestrel.example A 203.0.113.10\nDEPLOY_RC=1", rc=1))
    r = steps.build(o, log=lambda l: None)
    assert r["state"] == "waiting" and "M2 · The DNS record for n8n" in dict(r["messages"])


def test_a_failed_check_leaves_the_build_waiting(monkeypatch):
    o = order(lab="yes")
    monkeypatch.setattr(steps, "_remote", lambda order: FakeRemote(
        "  ✗ Restore test passed\n  Result: 13/14 checks passed.\nDEPLOY_RC=0\n=== FILE owner-login.md\nx\n=== END"))
    r = steps.build(o, log=lambda l: None)
    assert r["state"] == "waiting" and any("Not yet: Restore test passed" in t for _, t in r["findings"])


def test_recheck_marks_a_waiting_build_done(monkeypatch):
    o = order(lab="yes")
    o.set_step("build", "waiting")
    o.save()
    monkeypatch.setattr(steps, "_remote", lambda order: FakeRemote("DNS_A=\n  ✓ n8n running\n  Result: 21/21 checks passed."))
    r = steps.recheck(o, log=lambda l: None)
    assert r["state"] == "done" and store.load(o.slug).step("build")["state"] == "done"


# ---------------------------------------------------------------- moving workflows from n8n Cloud (its public API)
def test_workflows_come_from_the_cloud_api_page_by_page(home):
    pages = {"": {"data": [{"id": "a1", "name": "Leads → Slack", "nodes": [], "connections": {}, "active": True,
                            "createdAt": "x"}], "nextCursor": "p2"},
             "p2": {"data": [{"id": "b2", "name": "Invoices", "nodes": [], "connections": {}}], "nextCursor": None}}
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers.get("X-N8N-API-KEY"))
            cursor = self.path.split("cursor=")[1] if "cursor=" in self.path else ""
            body = json.dumps(pages[cursor]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        o = order(source="cloud", source_url=f"http://127.0.0.1:{srv.server_port}/")
        o.set_secret("source_api_key", "key-123")
        assert steps.fetch_workflows(o, log=lambda l: None) == 2
    finally:
        srv.shutdown()
    files = sorted(f.name for f in o.workflow_files())
    assert files == ["Invoices-b2.json", "Leads-Slack-a1.json"] and seen == ["key-123", "key-123"]
    wf = json.loads((o.workflows_dir / "Leads-Slack-a1.json").read_text())
    assert wf["active"] is False and "createdAt" not in wf


# ---------------------------------------------------------------- the server tool
def test_the_server_tool_is_valid_bash_and_lints_clean():
    tool = TOOLS / "n8n-host" / "n8n-host"
    assert os.access(tool, os.X_OK)
    if shutil.which("bash"):
        subprocess.run(["bash", "-n", str(tool)], check=True)
    if shutil.which("shellcheck"):
        r = subprocess.run(["shellcheck", "-S", "error", str(tool)], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout


def test_the_playbook_uses_only_builtin_modules():
    yaml = pytest.importorskip("yaml")
    play = yaml.safe_load((TOOLS / "n8n-host" / "playbook" / "site.yml").read_text())[0]
    modules = {k for t in play["tasks"] for k in t if "." in k}
    assert modules and all(m.startswith("ansible.builtin.") for m in modules), modules
    assert all(t.get("no_log") for t in play["tasks"] if "env" in t.get("name", "").lower() or ".env" in json.dumps(t))


# ---------------------------------------------------------------- the app
def test_the_app_starts_shows_orders_and_screens_one():
    from automation_flow_desk.app import AutomationFlowDesk
    order(company="Acme Logistics")

    async def go():
        app = AutomationFlowDesk()
        async with app.run_test(size=(160, 48)) as pilot:
            await pilot.pause()
            assert "Acme Logistics" in str(app.query_one("#order-title").render())
            assert "https://n8n.kestrel.example" in str(app.query_one("#order-sub").render())
            await pilot.press("r")
            for _ in range(50):
                await pilot.pause(0.1)
                if not app.busy:
                    break
            o = store.load(app.order.slug)
            assert o.step("screen")["state"] == "done"
            assert "M1" in str(app.query_one("#msg-title").render())
            assert "Run: Check the server" in str(app.query_one("#run").label)
    asyncio.run(go())


def test_form_fill_from_paste_keeps_the_webhook_secret():
    from automation_flow_desk.app import AutomationFlowDesk, OrderForm

    async def go():
        app = AutomationFlowDesk()
        async with app.run_test(size=(160, 60)) as pilot:
            form = OrderForm()
            app.push_screen(form)
            await pilot.pause()
            form.query_one("#paste").text = UPWORK_ANSWERS
            form.fill()
            await pilot.pause()
            assert form.query_one("#f-n8n_host").value == "automations.kestrel.example"
            assert form.query_one("#s-alert_webhook").value.startswith("https://hooks.slack.com/")
            assert form.query_one("#f-source").value == "cloud"
    asyncio.run(go())


# ---------------------------------------------------------------- Upwork and Fiverr never mix
@pytest.mark.parametrize("platform", ["upwork", "fiverr"])
def test_an_order_reads_only_its_own_platform_folder(platform, monkeypatch):
    """Every step of an order, from screening to aftercare: no file of the other platform is ever opened."""
    import sys
    other = config.SERVICE / config.PLATFORMS[{"upwork": "fiverr", "fiverr": "upwork"}[platform]]
    mine = config.SERVICE / config.PLATFORMS[platform]
    opened = []

    def hook(event, args):
        if event == "open" and args and isinstance(args[0], (str, os.PathLike)):
            opened.append(os.path.abspath(os.fspath(args[0])))
    sys.addaudithook(hook)
    tier = {"upwork": "premium", "fiverr": "basic"}[platform]  # the most each platform sells
    o = order(platform=platform, tier=tier, alert_email="ops@kestrel.example", lab="yes")
    _workflow(o)
    monkeypatch.setattr(steps, "_remote", lambda order: FakeRemote(BUILD_OUT))
    monkeypatch.setattr(handover, "pdf", lambda md: (False, "no browser in tests"))
    start = len(opened)
    steps.screen(o, log=lambda l: None)
    steps.build(o, log=lambda l: None)
    r = steps.handover_step(store.load(o.slug), log=lambda l: None)
    a = steps.aftercare(store.load(o.slug), log=lambda l: None)
    seen = opened[start:]
    assert not [p for p in seen if p.startswith(str(other))], "opened the other platform's files"
    assert any(p.startswith(str(mine)) for p in seen), "read nothing from its own platform"
    note = dict(r["messages"])["Delivery message (paste with the zip)"]
    assert ("Upwork" in note) == (platform == "upwork")
    assert (("custom offer" in " ".join(t for _, t in a["messages"])) == (platform == "fiverr"))


# ---------------------------------------------------------------- a Fiverr reply, answered by number (M0)
FIVERR_REPLY = """1. Hetzner CX32, 203.0.113.10, root with your key
2) automations.kestrel.example - our agency Pixel & Co does DNS
3 - Ana Silva, ana@kestrel.example
4. Yes, n8n Cloud, 3 workflows at https://kestrel.app.n8n.cloud
5. Gmail and Slack
6. Europe/London
7. anyone
"""


def test_a_fiverr_reply_by_number_fills_the_order():
    asked = intake.numbered_questions(messages.library("fiverr")["M0"])
    assert sorted(asked) == list(range(1, 8))
    f = intake.parse(FIVERR_REPLY, asked)
    assert (f["server_ip"], f["ssh_user"], f["provider"][:12]) == ("203.0.113.10", "root", "Hetzner CX32")
    assert f["n8n_host"] == "automations.kestrel.example" and f["owner_email"] == "ana@kestrel.example"
    assert (f["source"], f["workflows_count"]) == ("cloud", "3") and "smtp_host" not in f
    assert f["timezone"] == "Europe/London" and f["ssh_allow"] == "any" and "alert_email" not in f


def test_our_own_questions_pasted_with_the_reply_are_skipped():
    asked = intake.numbered_questions(messages.library("fiverr")["M0"])
    pasted = messages.library("fiverr")["M0"] + "\n\n" + FIVERR_REPLY
    assert intake.parse(pasted, asked)["n8n_host"] == "automations.kestrel.example"


def test_the_form_reads_a_fiverr_reply_when_fiverr_is_picked():
    from automation_flow_desk.app import AutomationFlowDesk, OrderForm

    async def go():
        app = AutomationFlowDesk()
        async with app.run_test(size=(160, 60)) as pilot:
            form = OrderForm()
            app.push_screen(form)
            await pilot.pause()
            form.query_one("#f-platform").value = "fiverr"
            form.query_one("#paste").text = FIVERR_REPLY
            form.fill()
            await pilot.pause()
            assert form.query_one("#f-n8n_host").value == "automations.kestrel.example"
            assert form.query_one("#f-server_ip").value == "203.0.113.10"
            assert form.query_one("#f-tier").value == "basic"  # Fiverr's custom offer is Basic only
    asyncio.run(go())


@pytest.mark.parametrize("answer,host,port", [
    ("smtp.office365.com 587, user n8n@kestrel.example", "smtp.office365.com", "587"),
    ("192.168.252.15 1025, user lab, sender n8n@example.com", "192.168.252.15", "1025"),
    ("mail.kestrel.example:465 as n8n@kestrel.example", "mail.kestrel.example", "465"),
])
def test_the_smtp_answer_gives_its_server_and_port(answer, host, port):
    f = intake.parse("SMTP for n8n's own e-mails: server, port, user and sender address?\n" + answer + "\n")
    assert (f["smtp_host"], f["smtp_port"]) == (host, port)


# ---------------------------------------------------------------- what each platform sells
@pytest.mark.parametrize("platform,tier,stopped", [
    ("fiverr", "basic", False), ("fiverr", "standard", True), ("fiverr", "premium", True),
    ("upwork", "basic", False), ("upwork", "premium", False),
])
def test_an_order_for_a_package_its_platform_doesnt_sell_stops(platform, tier, stopped):
    r = screening.screen(order(platform=platform, tier=tier, alert_email="ops@kestrel.example"))
    said = [t for lvl, t in r.findings if lvl == "stop" and "sells" in t]
    assert bool(said) == stopped, r.findings
    if stopped:
        assert said == ["Fiverr sells Basic only: set Package to Basic"] and r.verdict == "ask"
    assert store.TIERS["fiverr"] == {"basic": 110}
