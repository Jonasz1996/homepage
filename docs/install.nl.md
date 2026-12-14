# Installatie

Twee manieren: Docker Compose op elke host, of de installer voor een lege Debian-container of -VM. Allebei eindigen
ze met een **setup-code** voor het eerste account (gebruikersnaam, wachtwoord en tweestapsverificatie).

## Docker Compose

Nodig: Docker met de Compose-plugin, amd64 of arm64.

```bash
curl -fsSL https://raw.githubusercontent.com/Jonasz1996/homepage/main/deploy/docker/install.sh | bash
```

Het script maakt `./homepage` met `docker-compose.yml` en een `.env` met een willekeurig databasewachtwoord, haalt de
images op van GHCR, start ze en toont het adres en de setup-code. Opties, voor `bash` te zetten:

| Variabele | Standaard | Betekenis |
|---|---|---|
| `DIR` | `./homepage` | waar de bestanden komen |
| `HOMEPAGE_VERSION` | `latest` | tag van de images, bv. `v0.9.0` |
| `HTTP_PORT` | `8080` | poort van de webinterface |
| `HOMEPAGE_TAAL` | `en` | standaardtaal (`en`, `nl`) |

Met de hand: download [`docker-compose.yml`](https://github.com/Jonasz1996/homepage/blob/main/docker-compose.yml) en
[`deploy/docker/env.example`](https://github.com/Jonasz1996/homepage/blob/main/deploy/docker/env.example) als `.env`,
vul `POSTGRES_PASSWORD` in en start met `docker compose up -d`. De setup-code staat in `docker compose logs api`.

De stack: TimescaleDB (PostgreSQL 17), `api`, `worker` (checks, meldingen, geplande taken), `syslog` (poort 514
udp/tcp) en `web` (nginx, poort 8080). De gegevens staan in de volumes `db`, `config` en `backups`.

## Debian-container of -VM

Nodig: een lege Debian 12 of 13, bv. een Proxmox-LXC (unprivileged, `nesting=1`), 2 cores, 4 GB RAM, 32 GB schijf.
Als root:

```bash
apt update && apt install -y curl && bash <(curl -fsSL https://raw.githubusercontent.com/Jonasz1996/homepage/main/deploy/bootstrap.sh)
```

De installer zet PostgreSQL met TimescaleDB, nginx, de app (in `/opt/homepage`, instellingen in `/etc/homepage`) en de
nachtelijke back-up klaar. Hij vraagt welk kanaal je wil: `stabiel` (de laatste release, aanbevolen) of `nieuwste`
(wat net gebouwd is). Hetzelfde commando opnieuw = bijwerken.

Handige opties: `NPM_IP=<ip>` (het adres van je reverse proxy), `KANAAL=stabiel` of `KANAAL=nieuwste`.

## Achter een reverse proxy

Zet het dashboard achter je reverse proxy (bv. Nginx Proxy Manager) met websockets aan, en open het op zijn naam.
Geef het dashboard het adres van de proxy (`NPM_IP` bij de Debian-installer, `HOMEPAGE_NPM_IP` in `.env` bij Docker):
dan kunnen alleen de proxy en je LAN er rechtstreeks bij, en weet het welke verzoeken van buitenaf komen. Van
buitenaf blijven terminal, updates, acties en downloads dicht zonder volledige login.

- **Beveiligingsheaders alleen in het dashboard.** De nginx van het dashboard zet `Content-Security-Policy`,
  `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Cross-Origin-Opener-Policy` en
  `X-Content-Type-Options`. Zet ze niet nog eens op de proxy host (in NPM: geen `add_header` hiervoor onder
  *Advanced*): twee waarden geven de browser `DENY, SAMEORIGIN` of twee CSP's. HSTS is de uitzondering: het dashboard
  stuurt het niet, zet het dus aan in de proxy (zie [Beveiliging](security.md)). NPM's eigen
  `Server: openresty` verberg je met `more_clear_headers Server;` onder *Advanced*.
- **Aanmelden met Authentik.** Vul *Basis-URL* in bij *Beveiliging → Authentik* met het adres dat je opent
  (`https://homepage.example.com`), of zet `HOMEPAGE_PUBLIC_URL`; dan is de redirect-URI altijd https.
- **Een eigen `location /` in NPM.** Een eigen `location /` onder *Advanced* vervangt de proxy-headers van NPM. Zet
  er `proxy_set_header X-Real-IP $remote_addr; proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
  proxy_set_header X-Forwarded-Proto $scheme;` in, anders toont elke sessie het adres van NPM (Aandacht meldt het).
  `HOMEPAGE_NPM_IP` mag meer adressen bevatten voor een NPM-paar (`192.0.2.5,192.0.2.6`).
- **Meer proxy's** (een load balancer, een tweede NPM): zet ze in `HOMEPAGE_TRUSTED_PROXIES` (IP's of netwerken,
  met komma's), zodat sessies en het auditlog het adres van de bezoeker tonen en niet dat van de proxy.

## Eerste stappen

1. Open het adres, vul de setup-code in, kies een gebruikersnaam en wachtwoord en scan de QR-code met een
   authenticator-app.
2. Voeg diensten toe: *Beheer → Importeren* (homepage.dev `services.yaml`, Dashy, Homer, Homarr, Glance, Uptime
   Kuma), of de **+** in de bewerkmodus.
3. Eventueel eerst rondkijken met de [demodata](faq.md#kan-ik-het-uitproberen-met-demodata).
