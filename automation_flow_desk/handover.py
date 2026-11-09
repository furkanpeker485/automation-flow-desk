"""Step 4, Hand over: the runbook and the delivery note filled from the order and the server's own report, the PDF made
with Chrome or Edge and the runbook's stylesheet, and one zip to upload (Premium: with the Ansible playbook)."""
import re
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, messages

TAG_RANK = {"Basic": 1, "Standard": 2, "Premium": 3}


def _strip_comment(text: str) -> str:
    return re.sub(r"\A<!--.*?-->\s*", "", text, flags=re.S)


def keep_sections(text: str, rank: int) -> str:
    """Keep each '## n. Title [Tier]' section the package includes, drop the tags, and number what's left 1, 2, 3…"""
    parts = re.split(r"(?m)^(?=## )", text)
    out, n = [], 0
    for part in parts:
        m = re.match(r"## [^\n]*\[(Basic|Standard|Premium)\]", part)
        if m and TAG_RANK[m.group(1)] > rank:
            continue
        part = re.sub(r" \[(Basic|Standard|Premium)\]", "", part, count=1)
        if part.startswith("## "):
            n += 1
            part = re.sub(r"^## \d+\.", f"## {n}.", part, count=1)
        out.append(part)
    return "".join(out)


def report_rows(report: str) -> dict:
    """{'n8n': '2.47.3', 'Checks': '21/21', …} from server-report.md's table."""
    return {m.group(1).strip(): m.group(2).strip() for m in re.finditer(r"^\| ([^|]+) \| (.+) \|$", report, re.M)}


def runbook(order, report: str = "") -> tuple:
    """The client's runbook as Markdown; returns (text, [placeholders left for you])."""
    rows = report_rows(report)
    t = keep_sections(_strip_comment(config.RUNBOOK.read_text(encoding="utf-8")), order.tier_rank)
    server = rows.get("Server", "")
    arch = server.split(",")[-1].strip() if server else ""
    files = order.workflow_files()
    imported = (f"These workflows were moved into your n8n ({len(files)}), switched off until their credentials are "
                f"connected:\n\n" + "\n".join(f"- {f.stem}" for f in files)) if files else \
        "Your n8n starts empty: create workflows from **Overview** → **Create workflow**."
    restore = rows.get("Backups", "")
    restore = restore.split("restore test:")[-1].strip() if "restore test:" in restore else "passed at delivery"
    alerts = rows.get("Health alerts", "")
    targets = alerts.split("→")[-1].strip() if "→" in alerts else (order.get("alert_email") or "your e-mail")
    queue = rows.get("Queue mode", "")
    workers = re.search(r"(\d+) worker", queue)
    conc = re.search(r"(\d+) executions", queue)
    allow = order.get("ssh_allow") or "any"
    support = ("Message me on Upwork: I reply within one business day. The 14-day configuration warranty covers "
               "defects in what I built; after it, an optional monthly retainer or per-incident work."
               if order.get("platform") == "upwork" else
               "Message me on Fiverr: I reply within one business day. Work after delivery goes through a custom offer.")
    fill = {
        "<Company>": order.get("company") or order.get("client"),
        "<date>": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "<n8n host>": order.host, "<IP>": order.get("server_ip"), "<arch>": arch,
        "<version>": rows.get("n8n") or order.get("n8n_version"), "<package>": order.get("tier").title(),
        "<pg version>": rows.get("PostgreSQL", "16"),
        "<queue parts>": ", Redis and worker(s) (queue mode)" if order.get("tier") == "premium" else "",
        "<queue private>": ", Redis" if order.get("tier") == "premium" else "",
        "<ssh limit>": "" if allow == "any" else f", only from {allow}",
        "<time zone>": order.get("timezone") or "UTC",
        "<smtp host>": order.get("smtp_host"),
        "<alert mails>": " and health alerts" if order.get("tier") == "premium" and order.get("alert_email") else "",
        "<imported>": imported, "<restore check>": " (and proves it with a restore test)" if order.tier_rank >= 2 else "",
        "<ssh user>": order.get("ssh_user") or "root", "<keep days>": "14", "<restore test>": restore,
        "<workers>": workers.group(1) if workers else order.get("workers") or "1",
        "<concurrency>": conc.group(1) if conc else "10", "<alert targets>": targets, "<support>": support,
    }
    may_be_empty = {"<queue parts>", "<queue private>", "<ssh limit>", "<alert mails>", "<restore check>", "<arch>"}
    for k, v in fill.items():
        if v or k in may_be_empty:
            t = t.replace(k, str(v or ""))
    if order.tier_rank >= 2 and not order.get("smtp_host"):  # no SMTP given: say how to add it instead
        t = re.sub(r"n8n sends its own e-mails through `<smtp host>`[^\n]*\n[^\n]*\n",
                   "n8n has no SMTP server yet, so invitations show a link to copy instead of an e-mail. To add one, set "
                   "SMTP_HOST, SMTP_USER, SMTP_PASS and SMTP_SENDER in `/opt/n8n/host.conf`, then `sudo n8n-host deploy`.\n", t)
    keep = {"<date>", "<new-server-ip>"}  # the client's own values in example commands
    left = sorted(set(re.findall(r"<[a-z][^<>\n]{1,40}>", t)) - keep - {"<https://docs.n8n.io/release-notes/>"})
    return t, left


def delivery_note(order, report: str = "") -> tuple:
    rows = report_rows(report)
    if order.get("platform") != "upwork":
        backups = " and backups" if order.tier_rank >= 2 else ""
        return messages.render("M8", order, {"<X/Y>": rows.get("Checks") or order.get("checks"),
                                             "<version>": rows.get("n8n") or order.get("n8n_version"),
                                             "<backups>": backups})
    t = _strip_comment(config.DELIVERY_NOTE.read_text(encoding="utf-8"))
    checks = rows.get("Checks") or order.get("checks") or "<N>/<N>"
    lines = {
        "<backups line>": f"• Nightly backups (02:30 UTC, 14 days kept), with a restore test that brought a backup back: "
                          f"{rows.get('Backups', '').split('restore test:')[-1].strip() or 'passed'}"
                          if order.tier_rank >= 2 else "",
        "<smtp line>": f"• n8n's own e-mails (invitations, password resets) through {order.get('smtp_host')}, tested"
                       if order.tier_rank >= 2 and order.get("smtp_host") else "",
        "<queue line>": f"• Queue mode: {rows.get('Queue mode', 'Redis and a worker')}"
                        if order.get("tier") == "premium" else "",
        "<alerts line>": f"• Health alerts every 5 minutes → {rows.get('Health alerts', '').split('→')[-1].strip()}, tested; "
                         "and the Ansible playbook that built the server (attached)" if order.get("tier") == "premium" else "",
        "<workflows line>": f"• {len(order.workflow_files())} workflow(s) moved; the credentials to reconnect are listed in "
                            "my message" if order.workflow_files() else "",
    }
    for k, v in lines.items():
        t = t.replace(k + "\n", v + "\n" if v else "")
    end = (datetime.now(timezone.utc) + timedelta(days=14)).strftime("%Y-%m-%d")
    extra = ", backups and the restore test" if order.tier_rank >= 2 else ""
    extra += ", SMTP" if order.tier_rank >= 2 and order.get("smtp_host") else ""
    extra += ", queue mode and health alerts" if order.get("tier") == "premium" else ""
    runbook_extra = ", backups and restore" if order.tier_rank >= 2 else ""
    runbook_extra += ", queue mode, alerts and rebuilding with Ansible" if order.get("tier") == "premium" else ""
    v = {"<Name>": order.get("client"), "<n8n host>": order.host, "<IP>": order.get("server_ip"),
         "<version>": rows.get("n8n") or order.get("n8n_version"), "<N>/<N>": checks, "<extra checks>": extra,
         "<runbook extras>": runbook_extra, "<date + 14 days>": end}
    return messages.fill(t, v)


def host_conf_example(order) -> str:
    """This server's answers for rebuilding it, without a single secret (Premium's Ansible handover)."""
    lines = [
        "# n8n-host's answers for this n8n (copy to /opt/n8n/host.conf on a new server, fill the secrets, then:",
        "#   sudo ./n8n-host deploy",
        "# Keep N8N_ENCRYPTION_KEY from your owner-login file, or the restored credentials can't be read.",
        f"TIER={order.get('tier')}", f"N8N_HOST={order.host}", f"LE_EMAIL={order.get('owner_email')}",
        "TLS_MODE=letsencrypt", f"SERVER_TZ={order.get('timezone') or 'UTC'}", f"SSH_ALLOW={order.get('ssh_allow') or 'any'}",
        f"WORKERS={order.get('workers') or 1}", f"N8N_VERSION={order.get('n8n_version')}",
        f"OWNER_EMAIL={order.get('owner_email')}", f"SMTP_HOST={order.get('smtp_host')}",
        f"SMTP_PORT={order.get('smtp_port') or 587}", f"SMTP_USER={order.get('smtp_user')}",
        f"SMTP_SENDER={order.get('smtp_sender')}", f"ALERT_EMAIL={order.get('alert_email')}",
        "SMTP_PASS=", "ALERT_WEBHOOK=", "ENCRYPTION_KEY=", "DB_PASSWORD=",
    ]
    return "\n".join(lines) + "\n"


def pdf(md_path):
    """Markdown → HTML (the runbook's own stylesheet) → PDF with Chrome or Edge; returns (ok, output)."""
    import html as _html

    import markdown

    from . import system
    text = md_path.read_text(encoding="utf-8")
    body = markdown.markdown(text, extensions=["tables", "fenced_code"])
    title = next((l[2:] for l in text.splitlines() if l.startswith("# ")), "Runbook")
    css = config.RUNBOOK_CSS.read_text(encoding="utf-8") if config.RUNBOOK_CSS.exists() else ""
    page = md_path.with_suffix(".html")
    page.write_text(f"<!doctype html><html><head><meta charset='utf-8'><title>{_html.escape(title)}</title>"
                    f"<style>{css}</style></head><body>{body}</body></html>", encoding="utf-8")
    try:
        return system.html_to_pdf(page, md_path.with_suffix(".pdf"))
    finally:
        page.unlink(missing_ok=True)


def bundle(order, files) -> Path:
    """One zip to upload. files: [(path, name in the zip or None)]; a folder goes in whole (no caches)."""
    out = order.path("delivery", f"{order.slug}-n8n.zip")
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f, arc in files:
            f = Path(f)
            if f.is_dir():
                for sub in sorted(f.rglob("*")):
                    if sub.is_file() and "__pycache__" not in sub.parts and sub.name != ".DS_Store":
                        z.write(sub, f"{arc or f.name}/{sub.relative_to(f).as_posix()}")
            elif f.exists():
                z.write(f, arc or f.name)
    return out
