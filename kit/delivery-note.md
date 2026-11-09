<!--
The Upwork delivery note for an n8n server order (Upwork → the contract → Submit work → message). The warranty and the
reply time are written in every delivery note. Automation-Flow Desk fills <placeholders>; edit the wording here.
-->
Hi <Name>,

Your n8n is delivered: https://<n8n host>. Everything below is in the attached files.

What's done and verified
• n8n <version> on your server (<IP>) with PostgreSQL, behind HTTPS (Let's Encrypt, renewed automatically)
• Built by an Ansible playbook, so the same setup can be rebuilt at any time
• Every check passed: <N>/<N> (HTTPS, database, firewall, nothing but 80/443/22 open to the internet<extra checks>)
<backups line>
<smtp line>
<queue line>
<alerts line>
<workflows line>
• Your owner login and n8n's encryption key: the attached owner-login file. Sign in and change the password first;
  keep the encryption key in your password manager.
• The runbook (PDF): signing in, your team, updates<runbook extras>.

Warranty and support
• 14-day configuration warranty, until <date + 14 days>: deployment or configuration defects, errors in DNS records I
  wrote, and corrections to the runbook.
• Not covered: your own edits to the server or workflows, hoster policy changes, third-party outages, and new features.
• After the warranty: an optional monitoring retainer ($60-90/month: health checks, updates with a backup first, one
  small change), or per-incident work at $45-65/hour, each under a separate Upwork contract.
• I reply within one business day, asynchronously. There is no emergency channel.

Thanks for the clear requirements — they made this a smooth build.
