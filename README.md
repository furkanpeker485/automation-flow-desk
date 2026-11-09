# Turnkey Flows · Automation-Flow Desk

A console app that runs every **self-hosted n8n** order from Upwork (Project Catalog 2) and Fiverr (the self-host custom
offer, Basic only) in **five steps**, on **macOS, Linux and Windows**. The server is built by **Ansible**, on the client's server
itself, so nothing but Python and SSH is needed on your laptop. You press a button, read what it found, and paste the
message it prepared to the client; it does the work over SSH and fills every document. Your orders follow you from
laptop to laptop, encrypted.

The sister app for SMTP-relay orders is [Relay Desk](https://github.com/furkanpeker485/smtp-relay-desk); both work the
same way and can share one GitHub token.

![Automation-Flow Desk: one order, five steps, the build's log and the message to send](docs/img/desk.svg)

## On any laptop

You need **Python 3.9+** and **git** (macOS: `brew install python git` · Linux: `sudo apt install python3 python3-venv
git` · Windows: python.org and git-scm.com; SSH comes with Windows 10/11).

```bash
git clone https://github.com/furkanpeker485/automation-flow-desk.git
```
Then start it:

| macOS / Linux | Windows |
|---|---|
| `./automation-flow-desk/automation-flow-desk` | `automation-flow-desk\automation-flow-desk.cmd` |

The first start sets up its own Python environment. After that it fetches and updates by itself: the gig repo
(`smtp-relay-gig`, all of the freelance work; this app reads only its `2. Automation-Flow (n8n & Ansible)/` folder:
`Tools/` for what every order uses, n8n-host and its Ansible playbook and the runbook template, and per order only that
order's platform folder, `Upwork/` or `Fiverr/`), your encrypted data, and the app itself.

### First run on a laptop (two screens, once)

1. **Sign in to GitHub.** Already use Relay Desk on this laptop? On GitHub, edit its token (Settings → Developer
   settings → Fine-grained tokens) and add `automation-flow-desk` under Repository access (it already reaches
   `smtp-relay-gig`), then press **Use Relay Desk's sign-in**. Otherwise make a fine-grained token: owner
   `furkanpeker485`, expiration 1 year, **Only select repositories** → `automation-flow-desk` **and** `smtp-relay-gig`,
   **Permissions → Contents: Read and write** (Metadata read-only comes by itself). Paste it; it goes into this laptop's
   keychain.
2. **Your passphrase.** On the first laptop you choose it and get a **recovery key**, shown once (keep it in your password
   manager). On every other laptop you type the passphrase (or the recovery key) once.

## Upwork and Fiverr

Both work end to end. An Upwork order (Project Catalog 2) uses only `Upwork/`: its messages, delivery note and retainer
offer. A Fiverr order (the self-host custom offer, Basic only: screening stops any other package) uses only `Fiverr/`: its messages (M0, the questions before the
offer), its delivery message M8 and its custom offers. The tests prove neither ever opens the other's files. **New
order** reads Upwork's requirements page, or a Fiverr client's reply to M0 by number (Platform: Fiverr).

## Your five steps

| # | You | Automation-Flow Desk does |
|---|---|---|
| 1 | **New order** (n): paste the client's requirements page, **Run** | Reads the answers, checks n8n's address and where its DNS lives, names what's outside the package (more workflows, OAuth apps) and prepares the welcome (your SSH key and the DNS record), SMTP and n8n Cloud messages |
| 2 | **Edit order** with the access they sent, **Run** | Checks the server over SSH: Ubuntu, CPU, memory, disk, the DNS record, and whether the internet reaches ports 80 and 443 |
| 3 | **Run** | Fetches the workflows from n8n Cloud (with the client's API key) or takes the files you dropped in the order's `workflows` folder, then builds everything with the Ansible playbook: Docker, firewall, n8n + PostgreSQL + Caddy (Let's Encrypt), the owner account, the workflows, backups with a restore test (Standard), queue mode with workers and health alerts (Premium); tests SMTP and alerts; brings back the report and the owner login |
| 4 | **Run**, then upload the zip and paste the message on Upwork / Fiverr | Runbook PDF, owner login, server report, the delivery note; Premium: the Ansible playbook with this server's answers |
| 5 | **Run** after delivery (monthly for retainers) | Warranty date, the retainer offer, the monthly server check |

**Recheck** (k) any time: the DNS record, n8n from the internet, and every server check. **Sync** (s) any time; it
also syncs after every step. Keys: n · r · k · a accept & continue · e edit · c copy · [ ] messages · o open folder ·
s sync · q quit. Without the app: `automation-flow-desk list`, `automation-flow-desk run <order> [step|recheck]`.

What stays with you, on purpose: every click on Upwork and Fiverr (both forbid bots on accounts), talking with the
client, and what only the client can do (the DNS record, their provider's firewall, n8n Cloud's API key, OAuth apps).

## What the packages build (`Tools/n8n-host` in the gig repo)

| | Basic | Standard | Premium |
|---|---|---|---|
| n8n + PostgreSQL + Caddy (HTTPS, Let's Encrypt), firewall 22/80/443, owner account | ✓ | ✓ | ✓ |
| Workflows moved and imported | add-on | 1 included | 1 included |
| Nightly backups, restore test, `n8n-host restore` | | ✓ | ✓ |
| n8n's own e-mail (SMTP), tested | | ✓ | ✓ |
| Queue mode (Redis + workers) | | | ✓ |
| Health checks every 5 min, e-mail and chat alerts, quiet during maintenance | | | ✓ |
| The Ansible playbook handed over | | | ✓ |

`n8n-host` (on the server, after the build): `verify · status · report · backup · restore-test · restore [file] ·
upgrade [version] · import · smtp-test [to] · alert-test`. Proven on an Ubuntu 24.04 ARM test VM (2026-11-09): 21/21 checks on
Premium; restore and upgrade keep every workflow.

## How your data is kept

- **Everything that leaves the laptop is encrypted** with AES-256-GCM under one random master key: every order (client
  answers, SMTP passwords, API keys, owner logins, reports) and **your SSH key** (the same `~/.ssh/id_ed25519` Relay
  Desk uses). The branch `automation-flow-desk-data` of this repo holds only ciphertext.
- **The master key is stored only wrapped:** by your passphrase (scrypt), by the recovery key, and by each enrolled
  laptop's own key in its keychain (macOS Keychain, Windows Credential Manager, Linux Secret Service).
- **A new laptop must prove it's you** with your GitHub sign-in *and* your passphrase or recovery key; your other
  laptops announce it.
- **Secrets never go on a command line:** the build sends them to the server on SSH's standard input; on the server they
  live only in `/opt/n8n/host.conf` and `/opt/n8n/.env` (root only), and the playbook's tasks that touch them use
  `no_log`.
- **On the laptop**, the working copy lives in `~/.automation-flow-desk` (Windows: `%LOCALAPPDATA%\AutomationFlowDesk`).

## Development

```bash
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q tests
```

A lab order (Edit order → Lab mode: yes) builds on a test VM without DNS, with Caddy's own certificate: for example a
`multipass launch 24.04 --memory 4G --disk 15G` VM with your SSH key.
