# n8n-host

Production n8n on one Ubuntu server (22.04 or 24.04, x86_64 or ARM), built by the Ansible playbook in `playbook/`,
run on the server itself. Every step is safe to re-run.

```bash
sudo ./n8n-host deploy        # asks for what it needs; answers are kept in /opt/n8n/host.conf (root only)
```

| Package | What it builds |
|---|---|
| basic | n8n, PostgreSQL, Caddy with Let's Encrypt on your domain, firewall (22, 80, 443), owner account |
| standard | + nightly backups with a restore test, n8n's own e-mail (SMTP) |
| premium | + queue mode (Redis and workers), health checks every 5 minutes with e-mail and chat alerts |

After the first deploy: `sudo n8n-host verify | status | report | backup | restore-test | restore [file] |
upgrade [version] | import | smtp-test [to] | alert-test` (`sudo n8n-host help`).

From your own machine instead of on the server:
`ansible-playbook -i '<server-ip>,' -u root playbook/site.yml -e @vars.json` (keys: `playbook/vars.example.json`).
