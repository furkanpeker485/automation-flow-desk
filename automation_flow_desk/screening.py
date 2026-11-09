"""Step 1, Screen the order: every answer the build needs, n8n's address and where its DNS lives, and what's outside
the package (workflows beyond the included one, OAuth apps). Returns a verdict, findings and the messages to send."""
import json
import re
import urllib.parse
import urllib.request

from . import messages, store

HOST_RE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")
OAUTH = {  # provider: words that name it (each provider is one OAuth app, however many of its services)
    "Google": ("google", "gmail", "sheets", "drive", "calendar", "youtube"),
    "Microsoft": ("microsoft", "outlook", "office 365", "office365", "teams", "sharepoint", "onedrive", "excel"),
    "Slack": ("slack",), "HubSpot": ("hubspot",), "Salesforce": ("salesforce",), "Zoom": ("zoom",),
    "LinkedIn": ("linkedin",), "Meta": ("facebook", "instagram", "whatsapp"), "X": ("twitter", "x.com"),
    "Notion": ("notion",), "Dropbox": ("dropbox",), "QuickBooks": ("quickbooks",), "Xero": ("xero",),
    "Shopify": ("shopify",), "Zoho": ("zoho",),
}


def _doh(name: str, rtype: str):
    q = urllib.parse.urlencode({"name": name, "type": rtype})
    req = urllib.request.Request(f"https://cloudflare-dns.com/dns-query?{q}", headers={"accept": "application/dns-json"})
    with urllib.request.urlopen(req, timeout=8) as r:
        return json.loads(r.read().decode())


def a_records(host: str):
    """The host's A records over HTTPS (None offline)."""
    try:
        return [a["data"] for a in _doh(host, "A").get("Answer", []) if a.get("type") == 1]
    except (OSError, ValueError):
        return None


def dns_home(domain: str):
    """Who serves the domain's DNS, by its nameservers ('Cloudflare', 'GoDaddy', … or the nameserver), None offline."""
    try:
        d = _doh(domain, "NS")
        servers = [a["data"].rstrip(".").lower() for a in d.get("Answer", []) if a.get("type") == 2]
    except (OSError, ValueError):
        return None
    if not servers:
        return ""
    names = {"cloudflare.com": "Cloudflare", "domaincontrol.com": "GoDaddy", "awsdns": "AWS Route 53",
             "googledomains.com": "Google", "azure-dns": "Azure DNS", "registrar-servers.com": "Namecheap",
             "hetzner.com": "Hetzner", "digitalocean.com": "DigitalOcean", "ovh.net": "OVHcloud", "gandi.net": "Gandi"}
    return next((v for k, v in names.items() if any(k in s for s in servers)), servers[0])


def oauth_services(text: str):
    low = (text or "").lower()
    return [p for p, words in OAUTH.items() if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words)]


class Result:
    def __init__(self):
        self.verdict = "go"  # go | ask
        self.findings = []  # (level, text): ok | warn | stop
        self.messages = []  # (title, text)

    def add(self, level, text):
        self.findings.append((level, text))
        if level in ("warn", "stop") and self.verdict == "go":
            self.verdict = "ask"


def _int(v) -> int:
    try:
        return int(str(v).strip() or 0)
    except ValueError:
        return 0


def screen(order, lookup_dns=True) -> Result:
    r = Result()
    lookup_dns = lookup_dns and not order.lab
    required = ["client", "n8n_host", "owner_email"] + ([] if order.lab else ["provider"])
    missing = [store.FIELDS[k][0] for k in required if not order.get(k)]
    if missing:
        r.add("warn", "Missing answers: " + ", ".join(missing))

    host = order.host
    if host and not HOST_RE.match(host):
        r.add("stop", f"'{host}' isn't a host name n8n can use (like n8n.example.com). Ask the client.")
    elif host:
        r.add("ok", f"n8n will live at https://{host}")

    # -- DNS: where it lives, and whether the record is there yet
    if lookup_dns and host and HOST_RE.match(host):
        home = dns_home(order.domain)
        if home:
            r.add("ok", f"{order.domain}'s DNS is at {home}" + (f" (managed by {order.get('dns_owner')})"
                                                               if order.get("dns_owner") else ""))
        a = a_records(host)
        ip = order.get("server_ip")
        if a is None:
            r.add("warn", "Couldn't look up DNS (offline?): Check the server looks again.")
        elif not a:
            r.add("ok", f"No A record for {host} yet: M1 asks for it" + (f" (→ {ip})" if ip else ""))
        elif ip and ip in a:
            r.add("ok", f"{host} already points to {ip}")
        else:
            r.add("warn", f"{host} points to {', '.join(a)}" + (f", not the server {ip}: M2 asks to change it" if ip else ""))

    # -- what the package includes, and what it doesn't
    extras = []
    n, incl = _int(order.get("workflows_count")), order.included_workflows
    if order.get("source") != "none" or n:
        if n > incl:
            more = n - incl
            extras.append(f"• Moving {n} workflows: the {order.get('tier').title()} package includes {incl or 'none'}; "
                          f"{'the other one is' if more == 1 else f'the other {more} are'} ${store.ADDON['workflow']} each "
                          f"(${more * store.ADDON['workflow']} in all).")
            r.add("warn", f"{n} workflows to move, {incl} included: {more} more {'is' if more == 1 else 'are'} an add-on (M5)")
        elif n:
            r.add("ok", f"{n} workflow{'s' if n != 1 else ''} to move, included")
        if order.get("source") == "cloud" and not order.secrets().get("source_api_key") and not order.workflow_files():
            r.add("warn", "Moving from n8n Cloud: ask for a temporary API key (M4), or drop their exported files in the "
                          "order's workflows folder")
    services = oauth_services(order.get("services"))
    if services:
        extras.append(f"• OAuth logins ({', '.join(services[:4])}) need an app registered with "
                      f"each provider: ${store.ADDON['oauth']} per service if you'd like me to set them up; otherwise you "
                      "connect them yourself in n8n (the runbook shows how).")
        r.add("ok", f"OAuth services mentioned: {', '.join(services)} (an add-on, M5)")

    if order.tier_rank >= 2 and not order.lab:
        smtp = [order.get("smtp_host"), order.get("smtp_user"), order.secrets().get("smtp_pass")]
        if not all(smtp):
            r.add("warn", "SMTP for n8n's e-mails not complete yet (server, user, password): M3")
    if order.get("tier") == "premium" and not (order.get("alert_email") or order.secrets().get("alert_webhook")):
        r.add("warn", "Premium: no destination for health alerts yet (an e-mail or a chat webhook)")
    sold = store.TIERS.get(order.get("platform"), {})
    if order.get("tier") not in sold:
        names = ", ".join(t.title() for t in sold)
        r.add("stop", f"{order.get('platform').title()} sells {names} only: set Package to "
                      f"{names if len(sold) == 1 else 'one of them'}")

    if r.verdict == "go" and not missing:
        r.add("ok", "Everything the build needs is in the order.")

    # -- messages
    if not order.lab:
        r.messages.append(("M1 · Welcome, SSH key and the DNS record", messages.render("M1", order)[0]))
    if any("M2" in t for _, t in r.findings):
        r.messages.append(("M2 · The DNS record for n8n", messages.render("M2", order)[0]))
    if any("M3" in t for _, t in r.findings):
        r.messages.append(("M3 · SMTP for n8n's own e-mails", messages.render("M3", order)[0]))
    if any("M4" in t for _, t in r.findings):
        r.messages.append(("M4 · Move your workflows from n8n Cloud", messages.render("M4", order)[0]))
    if extras:
        r.messages.append(("M5 · Extras outside the package", messages.render("M5", order, {"<extras>": "\n".join(extras)})[0]))
    return r
