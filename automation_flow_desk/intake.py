"""Paste the client's answers (the Upwork / Fiverr requirements page) → the order's fields. Best effort: each answer is
matched to its question by keywords, then values are pulled out (IPv4, host names, e-mails, numbers). You check the form.
A webhook URL found in the answers comes back as "_alert_webhook": the app keeps it with the order's secrets.

Two shapes of answers: Upwork's requirements page (each question, then its answer) and a Fiverr reply to the numbered
questions we sent (M0 in Fiverr/Musteri_Mesajlari.md): "1. …", "2. …". The numbers are matched to that message's own
questions, read from the file, so editing the message keeps the parsing right."""
import re

IPV4 = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b")
HOST = re.compile(r"\b(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}\b", re.I)
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
URL = re.compile(r"https?://\S+", re.I)
CIDR = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}/\d{1,2}\b")
TZ = re.compile(r"\b(?:UTC|GMT|[A-Z][a-z]+/[A-Z][A-Za-z_]+(?:/[A-Z][A-Za-z_]+)?)\b")
PROVIDERS = ("hetzner", "digitalocean", "digital ocean", "vultr", "linode", "akamai", "aws", "lightsail", "google cloud",
             "gcp", "azure", "scaleway", "ovh", "contabo", "ionos", "netcup", "upcloud", "oracle")

# (field, keywords in the question)
QUESTIONS = [
    ("server", ("your server", "server access", "ssh access", "server ip", "who hosts")),
    ("host", ("n8n's address", "n8n address", "which hostname", "address should n8n", "n8n use")),
    ("owner", ("owner account", "n8n's owner", "first login")),
    ("source", ("moving from", "n8n cloud", "another n8n", "migrat")),
    ("services", ("services will your workflows", "connect to", "oauth")),
    ("smtp", ("smtp", "n8n's own e-mails", "n8n's own emails")),
    ("timezone", ("time zone", "timezone")),
    ("alerts", ("health alerts", "alerts go", "alert")),
    ("ssh_allow", ("reach ssh", "who may reach")),
]


def split(text: str):
    """[(question, answer)]: a line that matches a known question starts a block; the following lines are its answer."""
    blocks, cur_q, cur_a = [], None, []
    for line in text.splitlines():
        low = line.lower()
        hit = next((f for f, keys in QUESTIONS if any(k in low for k in keys)), None)
        # a question ends with "?" (or is long and comes after an answer): an answer can mention "n8n Cloud" or "SMTP" too
        if hit and (line.rstrip().endswith("?") or cur_q is None or (len(line) > 40 and any(l.strip() for l in cur_a))):
            if cur_q:
                blocks.append((cur_q, "\n".join(cur_a).strip()))
            cur_q, cur_a = line.strip(), []
        elif cur_q is not None:
            cur_a.append(line)
    if cur_q:
        blocks.append((cur_q, "\n".join(cur_a).strip()))
    return blocks


NUMBERED = re.compile(r"^\s*(\d{1,2})\s*[.):\-]\s*(.*)$")


def numbered_questions(message: str) -> dict:
    """{number: question text} from a message of numbered questions (the ones the intake knows)."""
    out = {}
    for line in (message or "").splitlines():
        m = NUMBERED.match(line)
        if m and any(k in m.group(2).lower() for _, keys in QUESTIONS for k in keys):
            out[int(m.group(1))] = m.group(2).strip()
    return out


def numbered_answers(text: str, questions: dict):
    """[(question, answer)] from a reply that answers by number; the questions' own lines (when our message was pasted
    too) are skipped, and a line without a number continues the answer above it."""
    out, cur, buf = [], None, []
    for line in text.splitlines():
        m = NUMBERED.match(line)
        if m and int(m.group(1)) in questions:
            if cur is not None and buf:
                out.append((questions[cur], "\n".join(buf).strip()))
            body = m.group(2).strip()
            own = questions[int(m.group(1))]
            cur, buf = (None, []) if body[:30] and own.startswith(body[:30]) else (int(m.group(1)), [body])
        elif cur is not None and line.strip():
            buf.append(line.strip())
    if cur is not None and buf:
        out.append((questions[cur], "\n".join(buf).strip()))
    return out


def _no(a: str) -> bool:
    return bool(re.match(r"\s*(no|none|n/a|nope|not)\b", a, re.I))


def parse(text: str, questions: dict = None) -> dict:
    """The order's fields from a pasted page; questions: {number: text} of the numbered message the client answered."""
    out = {}
    blocks = numbered_answers(text, questions) if questions else []
    for q, a in (blocks or split(text)):
        low = q.lower()
        field = next((f for f, keys in QUESTIONS if any(k in low for k in keys)), None)
        if not a or not field:
            continue
        al = a.lower()
        if field == "server":
            ip = IPV4.search(a)
            if ip:
                out["server_ip"] = ip.group(0)
            u = re.search(r"\b(root|ubuntu|admin|debian)\b|user(?:name)?\s*[:=]?\s*([a-z_][a-z0-9_-]{1,31})", a, re.I)
            if u:
                out["ssh_user"] = (u.group(1) or u.group(2)).lower()
            prov = next((p for p in PROVIDERS if p in al), None)
            if prov:
                line = next((l for l in a.splitlines() if prov in l.lower()), a.splitlines()[0])
                out["provider"] = line.strip()[:80]
        elif field == "host":
            h = next((m.group(0).lower() for m in HOST.finditer(a) if not EMAIL.search(m.group(0))), "")
            if h:
                out["n8n_host"] = h.removeprefix("www.")
            rest = HOST.sub("", a).strip(" ,.;:-\n")
            if rest:
                out["dns_owner"] = re.sub(r"\s+", " ", rest)[:80]
        elif field == "owner":
            e = EMAIL.search(a)
            if e:
                out["owner_email"] = e.group(0)
            name = EMAIL.sub("", a).strip(" ,;:-()\n")
            parts = [p for p in re.split(r"\s+", name) if p.isalpha()]
            if len(parts) >= 2:
                out["owner_first"], out["owner_last"] = parts[0], " ".join(parts[1:3])
        elif field == "source":
            if _no(a):
                out["source"] = "none"
            else:
                out["source"] = "cloud" if "cloud" in al or ".app.n8n.cloud" in al else "server"
                n = re.search(r"\b(\d{1,4})\b", a)
                if n:
                    out["workflows_count"] = n.group(1)
                u = URL.search(a)
                if u:
                    out["source_url"] = u.group(0).rstrip(".,)")
        elif field == "services":
            out["services"] = "" if _no(a) else re.sub(r"\s+", " ", a)[:200]
        elif field == "smtp":
            if _no(a):
                continue
            emails = EMAIL.findall(a)
            rest = EMAIL.sub(" ", a)  # an e-mail's domain is never the server
            ip = IPV4.search(rest)
            hosts = [m.group(0).lower() for m in HOST.finditer(rest)]
            host = (ip.group(0) if ip and (not hosts or rest.find(ip.group(0)) < rest.find(hosts[0])) else
                     hosts[0] if hosts else "")
            if host:
                out["smtp_host"] = host
                after = rest[rest.find(host) + len(host):] if host in rest else rest
                port = re.search(r"(?:^|[\s:,;])(\d{2,5})\b", after)
                if port and 1 <= int(port.group(1)) <= 65535:
                    out["smtp_port"] = port.group(1)
            u = re.search(r"user(?:name)?\s*[:=]?\s*(\S+)", a, re.I)
            if u:
                out["smtp_user"] = u.group(1).strip(",;")
            elif emails:
                out["smtp_user"] = emails[0]
            s = re.search(r"(?:sender|from)\s*[:=]?\s*(\S+@\S+)", a, re.I)
            if s:
                out["smtp_sender"] = s.group(1).strip(",;.")
            elif emails:
                out["smtp_sender"] = emails[-1]
        elif field == "timezone":
            t = TZ.search(a)
            if t:
                out["timezone"] = t.group(0)
        elif field == "alerts":
            e = EMAIL.search(a)
            if e:
                out["alert_email"] = e.group(0)
            u = URL.search(a)
            if u:
                out["_alert_webhook"] = u.group(0).rstrip(".,)")
        elif field == "ssh_allow":
            c = CIDR.search(a) or IPV4.search(a)
            out["ssh_allow"] = c.group(0) if c else "any"
    return out
