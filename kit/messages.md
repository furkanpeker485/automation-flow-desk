# Messages to the client (n8n server orders)

Automation-Flow Desk fills each `<placeholder>` from the order and offers the message after the step that needs it.
Each section's first fenced block is the message; edit the wording here, never in the app. English, plain, short.

## M1. Welcome and what I need
```
Hi <name>,

Thanks for the order! I'll set up n8n at https://<n8n host> on your server. To start, I need two things:

1. SSH access to the server. Please add my public key to the user I should use (root, or a user with sudo):

<SSH public key>

   (One line, in ~/.ssh/authorized_keys of that user. Your hosting provider's panel often has an "SSH keys" field for this.)

2. This DNS record at whoever manages <n8n domain>'s DNS:

   Type A · Name <n8n host> · Value <IP> · Proxy/CDN off (if your DNS has one)

As soon as both are in place, I'll check the server and start. I'll keep you posted at each step.
```

## M2. The DNS record for n8n
```
Hi <name>,

One thing is missing before n8n can get its HTTPS certificate: the DNS record for its address. Please add (or ask whoever manages <n8n domain>'s DNS to add):

   Type A · Name <n8n host> · Value <IP> · Proxy/CDN off

It usually works within minutes. Let me know when it's in, and I'll carry on.
```

## M3. SMTP for n8n's own e-mails
```
Hi <name>,

Your package includes e-mail for n8n itself (invitations for your team, password resets<alerts>). Please send me, here in our messages:

• SMTP server and port (e.g. smtp.office365.com, 587)
• User name and password
• The sender address (e.g. n8n@<n8n domain>)

Any provider works: Microsoft 365, Google Workspace, your own mail server, or a sending service. If you'd rather skip it, just say so: n8n works without it, and you can add it later.
```

## M4. Moving your workflows from n8n Cloud
```
Hi <name>,

To move your workflows from n8n Cloud for you, I need a temporary API key from it:

1. In n8n Cloud: Settings → n8n API → Create an API key (label: "Move to own server", expiry: 7 days).
2. Send me the key and your Cloud address (like https://yourname.app.n8n.cloud) here.

I only read your workflows with it; you can delete it right after the move. Your credentials (passwords, OAuth logins) don't travel with workflows: after the move, I'll send you the list of the ones to connect again in the new n8n.
```

## M5. Extras outside the package
```
Hi <name>,

Before I start, a quick note on scope so there are no surprises:

<extras>

If you'd like these too, I can add them to the order; otherwise I'll stick to the package as ordered.
```

## M6. Reconnect your credentials
```
Hi <name>,

Your workflows are in your new n8n. Credentials (passwords, API keys, OAuth logins) never travel with workflows, so these need connecting once in the new n8n:

<credentials>

Open https://<n8n host>, go to Overview → Credentials, open each one and sign in again (or paste the key). Each workflow then works as before.
```

## M7. Ports 80 and 443
```
Hi <name>,

Your server's firewall at the hosting provider doesn't let the internet reach ports 80 and 443 (HTTP and HTTPS) yet, so n8n can't get its certificate or be reached. Please allow incoming TCP 80 and 443 to <IP> in your provider's firewall (for example "Firewalls" or "Security groups" in their panel). SSH (22) stays as it is.

Let me know when it's done, and I'll carry on.
```

## M8. Delivered (Fiverr)
```
Hi <name>,

Your n8n is ready: https://<n8n host>

• n8n <version> with PostgreSQL, behind HTTPS (Let's Encrypt, renewed automatically)
• Checks passed: <X/Y>
• Your owner login is in the attached owner-login file: sign in and change the password first
• The runbook (PDF) covers everyday use, updates<backups>

Please keep the encryption key from the owner-login file somewhere safe: together with a backup, it brings back every credential your workflows use.

Any question, just message me here.
```

## M9. A question after delivery (Fiverr)
```
Hi <name>,

Happy to help! Work after delivery goes through a small custom offer here on Fiverr, so it's clear what's included. I'll send one over for this.
```

## M10. Remove my access afterwards
```
Hi <name>,

Everything is handed over. Once you've signed in and are happy, please remove my SSH key from the server: delete the line ending in "<key comment>" from ~/.ssh/authorized_keys of the user I used (or from your provider's SSH keys). If you'd like me to keep access for the warranty period, leave it until <warranty end>.
```
