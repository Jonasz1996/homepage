# FAQ

## Does it send anything to the developer?

No. There is no telemetry, no analytics and no crash reporting. See
[Outgoing connections](configuration.md#outgoing-connections).

## Can I try it with demo data?

Yes, on an empty installation:

```bash
docker compose exec api python -m app.demo --target http://api:8000/api/ping          # Docker
cd /opt/homepage/backend && sudo -u homepage ../.venv/bin/python -m app.demo          # Debian
```

Two pages with made-up services, a week of check history and one tile that is down. Delete the pages when you are done.

## All my tiles are down

The dashboard checks services by their address. If every tile is down at once, the dashboard itself probably cannot
reach your network or resolve names: check the DNS server of the container (`pct set <id> --nameserver <your DNS>`)
and *Infrastructure → Health*.

## I lost my authenticator app or password

As root on the server: `homepage-beheer 2fa-reset` or `homepage-beheer wachtwoord` (`homepage-beheer gebruikers`
lists the accounts). With Docker: `docker compose exec api python -m app.beheer 2fa-reset`. The login page also has *Forgot password or can't log
in?*, which gives a code for an administrator.

## Can I use single sign-on?

Yes, with Authentik (OpenID Connect or forward auth). The local login keeps working next to it, so you can always get
in when Authentik is down.

## Which languages are there?

English and Dutch. A new language is one file in `frontend/src/lib/i18n/`; pull requests are welcome. Not every
window is translated yet.

## How do I report a security problem?

Privately, as described in [SECURITY.md](https://github.com/jbogaert-labs/homepage/blob/main/SECURITY.md).
