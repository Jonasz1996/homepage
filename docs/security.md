# Security

## Reporting a vulnerability

Please **do not** open a public issue for security problems. Report them privately through GitHub:
*Security → Report a vulnerability* on the repository. Include what is affected (version, plugin, endpoint), how to
reproduce it and the impact you expect. You get a first answer within 7 days.

Only the latest release receives security fixes. Update with *Manage → About & updates* (see [Updating](updating.md)).

## How the dashboard protects itself

- **Local login always works**: password plus 2FA. Authentik/OIDC is an addition and never replaces it.
- **Outside mode**: reached from the internet, the terminal, updates, actions and downloads stay closed unless you
  enable them, and always require a real login.
- **Secrets** (API keys, SSH keys, TOTP) are encrypted with `/etc/homepage/secret.key`. Keep a copy of that file
  (see [Backup](backup.md)); every node of a cluster needs the same file.
- **Self-update** runs as root but only accepts a release tag and always fetches from the repository's own `origin`.
- **Read-only API tokens** for scripts and other apps; actions need a recent 2FA confirmation and are audited.
- `/.well-known/security.txt` is served with the contact you set in `HOMEPAGE_SECURITY_CONTACT`.

## Behind a reverse proxy

Generic hardening (TLS, HSTS, cipher order, firewall) belongs in your reverse proxy or platform, once for all apps.
The dashboard does **not** send `Strict-Transport-Security` itself, so the header is never sent twice: switch HSTS on
in your proxy.

Tell the dashboard which proxy it can trust, so sessions and the audit log show the visitor's address:

| Setting | Meaning |
|---|---|
| `HOMEPAGE_NPM_IP` | Address(es) of your reverse proxy, comma-separated |
| `HOMEPAGE_TRUSTED_PROXIES` | Extra trusted proxies or networks (CIDR) |
| `HOMEPAGE_ALLEEN_VIA_PROXY=1` | Refuse requests that do not come through a trusted proxy |
| `HOMEPAGE_PUBLIC_URL` | Public base URL, for the Authentik redirect URI |

## Home or outside

Some protections depend on where a request comes from. **Outside** is: a request through Cloudflare, a request with
forged Cloudflare headers, or a public IP address. Everything else counts as **home**: private ranges (10/8,
172.16/12, 192.168/16), 100.64.0.0/10 (Tailscale) and IPv6 ULA, plus the networks you add under ⚿ → *From outside*.

- **Your own public IP** counts as home only if you switch it on (⚿ → *From outside*). It is off by default: behind
  CGNAT or a shared address, strangers have the same public IP. Installations from before 0.11 keep their setting.
- **Unknown source counts as outside.** When the address of the visitor is not known, the dashboard treats the request
  as coming from outside: the gateway address of Docker (an IPv6 connection to a container without IPv6, or any
  connection under Docker Desktop), or a trusted proxy that did not pass on `X-Forwarded-For`.
- **Without login at home** (⚿ → *Sign-in*) means: every device on your LAN or VPN uses the dashboard as the first
  administrator, terminal and files included. Only choose it on a network where you trust every device.
