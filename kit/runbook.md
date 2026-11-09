<!--
The client's runbook (English). Automation-Flow Desk keeps the sections the package includes and fills <placeholders>:
  [Basic]    Basic, Standard and Premium
  [Standard] Standard and Premium
  [Premium]  Premium only
Edit the wording here; the app removes this comment and the tags.
-->

# n8n Runbook — <Company>

Prepared <date> · `https://<n8n host>` · n8n <version> · Package: <package>

## 1. What you have [Basic]

Your own n8n, on your own server, reached at **https://<n8n host>**. Your workflows, their credentials and every
execution stay on infrastructure you control, with no per-execution pricing.

| | |
|---|---|
| Address | `https://<n8n host>` |
| Server | `<IP>`, Ubuntu, <arch> |
| Parts | n8n <version>, PostgreSQL <pg version>, Caddy (HTTPS)<queue parts> |
| Certificate | Let's Encrypt, renewed automatically by Caddy |
| Open to the internet | 80 and 443 (HTTP is redirected to HTTPS), 22 (SSH<ssh limit>) |
| Not open to the internet | PostgreSQL<queue private> and n8n itself: only Caddy reaches n8n |
| Install path | `/opt/n8n` (Docker Compose), built by the Ansible playbook in `/usr/local/lib/n8n-host` |
| Time zone for schedules | <time zone> |

## 2. Signing in [Basic]

Open `https://<n8n host>` and sign in with the owner login from the attached **owner-login** file. Change its
password first: your initials (bottom left) → **Settings** → **Personal** → **Change password**.

The same file holds the **encryption key**. Keep it in your password manager: n8n encrypts every credential with it,
and only this key (with a backup) can bring them back on another server.

## 3. Your team [Standard]

n8n sends its own e-mails through `<smtp host>`: invitations, password resets<alert mails>. To add a colleague:
**Settings** → **Users** → **Invite**. They get an e-mail with a link to choose their password.

## 4. Workflows and credentials [Basic]

<imported>

Credentials (passwords, API keys, OAuth logins) never travel with workflows. Connect each one once under
**Overview** → **Credentials**.

For a webhook, n8n shows its address in the Webhook node; it always starts with `https://<n8n host>/webhook/`.

## 5. Everyday commands (on the server) [Basic]

Log in to the server over SSH, then:

| Command | Does |
|---|---|
| `sudo n8n-host status` | what runs, the n8n version, the certificate's date, the last backup |
| `sudo n8n-host verify` | every check again; all should pass |
| `sudo n8n-host backup` | a backup now |
| `sudo n8n-host upgrade` | moves n8n to its latest stable version (backup first, then checks) |

## 6. Updates [Basic]

n8n releases often. Once a month is a good rhythm:

1. Read what changed: <https://docs.n8n.io/release-notes/>
2. On the server: `sudo n8n-host upgrade` (or `sudo n8n-host upgrade 2.47.3` for one exact version).

It takes a backup first<restore check>, moves n8n to the new version, waits until n8n answers, and runs every check
again. If something looks wrong afterwards, go back: `sudo n8n-host restore` brings back the backup it took.

Ubuntu's own security updates install themselves (unattended-upgrades).

## 7. Backups and restore [Standard]

| | |
|---|---|
| When | every night at 02:30 UTC, and before every upgrade or restore |
| What | n8n's database, n8n's own folder (its settings and encryption key) and the server's settings, in one file |
| Where | `/opt/n8n/backups` on the server, <keep days> days kept |
| Proven | a restore test brings the newest backup back into a scratch database and compares it with what the backup recorded: <restore test> |

Copy a backup off the server now and then (for example weekly), so a lost server isn't a lost n8n:

    scp <ssh user>@<IP>:/opt/n8n/backups/n8n-<date>.tar.gz .

To bring one back: `sudo n8n-host restore` (the newest) or `sudo n8n-host restore /opt/n8n/backups/n8n-<date>.tar.gz`.
It saves the current state first, restores, and runs every check.

## 8. Queue mode: more work at once [Premium]

n8n runs in **queue mode**: the main n8n receives triggers and webhooks and puts each execution in a queue (Redis);
<workers> worker(s) take them from there, each running up to <concurrency> executions at once. Heavy workflows no
longer slow down the editor or the webhooks.

Need more? In `/opt/n8n/host.conf` set `WORKERS=2` (or more), then `sudo n8n-host deploy`.

## 9. Health alerts [Premium]

Every 5 minutes the server checks n8n, its workers and database, the HTTPS certificate, the disk, memory and the last
backup. When something is wrong you get an alert (<alert targets>), and another once it's fixed. A test:
`sudo n8n-host alert-test`.

## 10. Rebuild the server yourself (Ansible) [Premium]

The attached **ansible-playbook** folder is the playbook that built this server. To build the same n8n on a new
Ubuntu server (for example after moving providers):

1. Copy the folder to the new server and run `sudo ./n8n-host deploy` there. It asks for the answers in
   `host.conf.example` (or reads them from `/opt/n8n/host.conf` copied from the old server).
2. Restore your newest backup: `sudo n8n-host restore n8n-<date>.tar.gz`.

From your own computer instead: `ansible-playbook -i '<new-server-ip>,' -u root playbook/site.yml -e @vars.json`
(the keys are in `playbook/vars.example.json`).

## 11. When something's wrong [Standard]

| You see | Do |
|---|---|
| The page doesn't open | `sudo n8n-host status`: is everything "Up"? If not, `cd /opt/n8n && sudo docker compose up -d` |
| "Bad gateway" | n8n is starting (about a minute after a restart); otherwise `sudo docker compose logs --tail 50 n8n` in `/opt/n8n` |
| Certificate warning | the DNS record for `<n8n host>` must still point to `<IP>`; Caddy renews by itself once it does |
| The disk fills up | old executions are pruned after 14 days; remove old backups you've copied elsewhere |

## 12. Support

<support>
