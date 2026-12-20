# Configuratie

Bijna alles stel je in vanuit de browser: tegels, checks, integraties, meldingen, gebruikers, weergave en taal. Die
instellingen staan in de database en zitten dus in de [back-up](backup.md).

## Taal

*Instellingen → Weergave → Taal*: je eigen taal, en (voor een beheerder) de standaardtaal van de installatie, die ook
het loginscherm gebruikt. Een nieuwe installatie start in het Engels (`HOMEPAGE_TAAL`).

## Instellingen in een bestand

Een paar instellingen worden bij het starten uit de omgeving gelezen: `/etc/homepage/homepage.env` op Debian, `.env`
(doorgegeven in `compose.yaml`) bij Docker. Herstart de diensten na een wijziging (`systemctl restart
homepage-api homepage-worker homepage-syslog`, of `docker compose up -d`).

| Variabele | Standaard | Betekenis |
|---|---|---|
| `HOMEPAGE_TAAL` | `en` | standaardtaal van de installatie |
| `HOMEPAGE_TIMEZONE` | `Europe/Brussels` (Docker: `TZ` uit `.env`, anders `UTC`) | tijdzone voor planningen en rapporten |
| `HOMEPAGE_NPM_IP` | (leeg) | IP van je reverse proxy |
| `HOMEPAGE_TRUSTED_PROXIES` | (leeg) | meer proxy's waarvan `X-Forwarded-For` telt (IP's of netwerken, met komma's) |
| `HOMEPAGE_ALLEEN_VIA_PROXY` | `0` | `1`: de API antwoordt rechtstreeks alleen op `/api/healthz`, `/api/ping`, push en webhooks; de rest alleen via de proxy's hierboven (voor een API die zelf op het netwerk luistert, bv. ClusterForge; de nginx van de Debian-installer doet dit al) |
| `HOMEPAGE_SECURITY_CONTACT` | (leeg) | `Contact` in `/.well-known/security.txt` (`mailto:` of `https://`); leeg = het formulier voor een private melding op de repository |
| `HOMEPAGE_PUBLIC_URL` | (leeg) | het adres waarop je het dashboard opent (voor de redirect-URI van Authentik) |
| `HOMEPAGE_LAN_OPEN` | `0` | `1`: het hele LAN mag het dashboard rechtstreeks openen |
| `HOMEPAGE_LAN_NETS` | (leeg) | extra netwerken die als LAN tellen |
| `HOMEPAGE_COOKIE_SECURE` | `auto` | veilige cookies: `auto`, `true` of `false` |
| `HOMEPAGE_SESSION_DAYS` | `14` | hoe lang een login geldt |
| `HOMEPAGE_REAUTH_MINUTES` | `15` | hoe lang een 2FA-bevestiging geldt voor gevoelige acties |
| `HOMEPAGE_SYSLOG_ALLOW` | private netwerken | wie syslog mag sturen |
| `HOMEPAGE_SYSLOG_KEEP_DAYS` | `30` | hoe lang logregels blijven zonder TimescaleDB; met TimescaleDB (het Docker-image) geldt zijn eigen beleid van 30 dagen |
| `HOMEPAGE_PUBLIC_IP_CHECK` | `true` | het publieke IP opzoeken (`false` = nooit) |
| `HOMEPAGE_RELEASE_REPO` | de origin van de code (Docker: de repository waaruit het image gebouwd is) | waar *Over & updates* releases zoekt |
| `HOMEPAGE_DOCS_URL` | deze site | documentatielink in *Over & updates* |
| `HOMEPAGE_KOFFIE_URL` | de pagina van het project | knop "Buy me a coffee" in *Over & updates* (leeg = geen knop) |
| `HOMEPAGE_SPONSOR_URL` | de pagina van het project | knop "Sponsor on GitHub" in *Over & updates* (leeg = geen knop) |
| `HOMEPAGE_DB_POOL_API` / `_WORKER` / `_SYSLOG` | `20` / `40` / `5` | databaseverbindingen per dienst |

## Geheimen

API-sleutels en wachtwoorden van integraties staan versleuteld in de database, met `secret.key` (in `/etc/homepage`,
of het volume `config` bij Docker). Zonder dat bestand zijn ze niet te lezen: bewaar een kopie buiten het dashboard,
zie [Back-up](backup.md).

## Uitgaande verbindingen

Het dashboard verbindt alleen met de diensten die je toevoegt, plus deze optionele opzoekingen: GitHub (releases,
*Over & updates*), een dienst voor het publieke IP, het weer (Open-Meteo), beveiligingsfeeds en web push. Elk ervan
kan uit; er is geen telemetrie.
