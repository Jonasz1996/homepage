# Security policy

## Reporting a vulnerability

Please **do not** open a public issue for security problems.

Report them privately through GitHub: *Security → Report a vulnerability* on this repository
(private vulnerability reporting). Include:

- what is affected (version or commit, plugin, endpoint),
- how to reproduce it,
- the impact you expect (for example: login bypass, remote code execution, secret disclosure).

You can expect a first answer within 7 days. Fixes are released as a new version with a note in the release notes;
credit is given unless you prefer otherwise.

## Supported versions

Only the latest release receives security fixes. Update with *Manage → About & updates* or the bootstrap command.

## Scope and design notes

- Local login with password and 2FA always works; Authentik/OIDC is an addition and never replaces it.
- When the dashboard is reached from the internet ("outside"), the terminal, updates, actions and downloads are closed
  unless you explicitly enable them, and always require a real login.
- The self-update runs as root but only accepts a release tag from the API and always fetches code from the
  repository's own `origin`, never from an address supplied by the web application.
- Secrets (API keys, SSH keys, TOTP) are encrypted with `/etc/homepage/secret.key`. Keep a copy of that file.
