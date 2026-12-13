# Integraties

Een tegel met een integratie toont meer dan up of down: cijfers op de tegel en een mini dashboard als je hem
openklikt. Kies de soort bij **✎ bewerken → Type**, of maak eerst een API in **api → + API** (met een sjabloon) en
kies die API op de tegel: dan staan adres en sleutels op één plek en kunnen meer tegels ze delen.

- **Instellingen** komen in de instellingen van de tegel of de API (`url` is het adres van de app).
- **Sleutels** worden versleuteld bewaard en gaan nooit naar de browser, de export of de versies.
- Zet de check van de tegel op **API van de tegel** ([Checks](checks.md)): dan wordt hij rood als de app
  niet antwoordt of zelf een probleem meldt.

Meer uitleg per integratie staat in de [handleiding](handleiding.md#integraties).

---

| Soort | Naam | Sjabloon in API-beheer |
|---|---|---|
| [`proxmox`](#proxmox) | Proxmox VE | Proxmox VE |
| [`proxmoxbackupserver`](#proxmoxbackupserver) | Proxmox Backup Server | Proxmox Backup Server |
| [`adguard`](#adguard) | AdGuard Home | AdGuard Home |
| [`npm`](#npm) | Nginx Proxy Manager | Nginx Proxy Manager |
| [`portainer`](#portainer) | Portainer | Portainer |
| [`opnsense`](#opnsense) | OPNsense | OPNsense |
| [`cloudflared`](#cloudflared) | Cloudflare Tunnel | Cloudflare Tunnel |
| [`cloudflare`](#cloudflare) | Cloudflare DNS | Cloudflare DNS |
| [`homeassistant`](#homeassistant) | Home Assistant (stroom) | Home Assistant |
| [`zabbix`](#zabbix) | Zabbix | Zabbix |
| [`clusterforge`](#clusterforge) | ClusterForge | ClusterForge |
| [`vaultx`](#vaultx) | VaultX | VaultX |
| [`projectstatus`](#projectstatus) | Projectstatus (GitHub) | Projectstatus (GitHub) |
| [`ics`](#ics) | Agenda (ICS) | Agenda (ICS) |
| [`transmission`](#transmission) | Transmission | Transmission |
| [`authentik`](#authentik) | Authentik | Authentik |
| [`rest`](#rest) | Eigen API | — |
| [`json`](#json) | Eigen JSON-API | — |
| [`customapi`](#customapi) | Custom API (homepage.dev) | — |

## proxmox

**Proxmox VE.** Proxmox VE: nodes, VM's, containers en opslag via de API met een API-token.

Instellingen:

- `url`: https://pve50.example.com (of https://192.168.40.50:8006)
- `node`: optioneel: alleen deze node tonen
- `insecure`: true bij een zelfondertekend certificaat

Sleutels:

- `username`: token-id om te lezen, bv. homepage@pve!dashboard (rol PVEAuditor)
- `password`: geheim van dat token
- `action_username`: optioneel, token-id voor acties, snapshots, updates en de hersteltest, bv. homepage-acties@pve!acties
- `action_password`: geheim van het actietoken


## proxmoxbackupserver

**Proxmox Backup Server.** Proxmox Backup Server: opslag per datastore, laatste back-up per VM/CT en mislukte taken.

Instellingen:

- `url`: https://pbs.example.com (of https://192.168.40.60:8007)
- `datastore`: optioneel: alleen deze datastore
- `insecure`: true bij een zelfondertekend certificaat

Sleutels:

- `username`: token-id, bv. homepage@pbs!dashboard (rechten: Datastore.Audit, Sys.Audit)
- `password`: geheim van het token


## adguard

**AdGuard Home.** AdGuard Home: DNS-verzoeken, blokkades en bescherming aan/uit.

Instellingen:

- `url`: https://adguard.example.com

Sleutels:

- `username`: gebruikersnaam
- `password`: wachtwoord


## npm

**Nginx Proxy Manager.** Nginx Proxy Manager: proxy hosts, certificaten (vervaldatum) en import van hosts als tegels.

Instellingen:

- `url`: http://192.168.40.245:81 (de beheerpoort van NPM)
- `npm_names`: optioneel: andere namen van NPM zoals cloudflared ze gebruikt (bv. npm, nginx-proxy-manager)
- `npm_ipv6`: optioneel: publieke IPv6-adressen van NPM (voor AAAA-records)

Sleutels:

- `username`: e-mailadres van de NPM-gebruiker (alle items zichtbaar; View op proxy, redirection en 404 hosts, access lists en certificaten)
- `password`: wachtwoord
- `action_username`: optioneel: e-mail van een tweede NPM-gebruiker om proxy hosts te maken en te verwijderen (handleiding)
- `action_password`: wachtwoord van die gebruiker


## portainer

**Portainer.** Portainer: omgevingen, containers en stacks; containers starten, stoppen en herstarten.

Instellingen:

- `url`: https://portainer.example.com
- `env`: optioneel: id van één omgeving (endpoint), anders alle
- `insecure`: true bij een zelfondertekend certificaat
- `logs`: true om de containerlogs in de logviewer op te halen (standaard uit: ze nemen veel schijf in)

Sleutels:

- `key`: API-sleutel (My account → Access tokens)


## opnsense

**OPNsense.** OPNsense: status van de gateways (WAN online, latency, verlies) en firmware-updates.

Instellingen:

- `url`: https://192.168.40.1 (of https://opnsense.example.com)
- `gateway`: optioneel: naam van de WAN-gateway voor op de tegel (anders de eerste)
- `insecure`: true bij een zelfondertekend certificaat

Sleutels:

- `key`: API-key (System → Access → Users → API keys)
- `secret`: API-secret


## cloudflared

**Cloudflare Tunnel.** Cloudflare: status van je tunnels (cloudflared) via de Cloudflare-API, en DNS-records en tunnelregels voor een nieuwe service (CloudflareDns). Met een apart token (workers_token) zet de tunnel-API ook de Worker van de check van buitenaf (monitoring/buitencheck.py).

Instellingen:

- `account`: account-id (32 tekens, rechts op de overzichtspagina van je domein in Cloudflare)
- `tunnel`: optioneel: naam van één tunnel, anders alle
- `zones`: optioneel: alleen deze zones voor Netwerk › publiek (bv. example.com), anders alle

Sleutels:

- `token`: API-token met Account → Cloudflare Tunnel → Read; voor Netwerk › publiek ook Zone → Zone → Read, Zone → DNS → Read en Account → Access: Apps and Policies → Read
- `workers_token`: optioneel: API-token met Account → Workers Scripts → Edit, voor de check van buitenaf (Netwerk → check van buitenaf). Apart van het token hierboven; alleen nodig om de Worker te zetten.


## cloudflare

**Cloudflare DNS.** DNS-records van één zone, en de regels van een tunnel die Cloudflare zelf beheert. Alleen voor een nieuwe service (nieuweservice.py): met proef en auditlog.

Instellingen:

- `zone`: je domein, bv. example.com
- `account`: optioneel: account-id (32 tekens), alleen nodig als je namen via een Cloudflare Tunnel lopen

Sleutels:

- `token`: API-token: Zone → Zone → Read en Zone → DNS → Edit voor dit domein, plus Account → Cloudflare Tunnel → Edit bij een tunnel (handleiding)


## homeassistant

**Home Assistant (stroom).** Home Assistant: stroomverbruik per node uit slimme stekkers of energiemeters.

Instellingen:

- `url`: http://192.168.40.30:8123
- `nodes`: {"pve50": {"power": "sensor.pve50_power", "energy": "sensor.pve50_energy"}, ...}; energy is optioneel
- `price`: prijs per kWh in euro, bv. 0.30
- `insecure`: true bij een zelfondertekend certificaat

Sleutels:

- `token`: long-lived access token (profiel → Beveiliging, onderaan)


## zabbix

**Zabbix.** Zabbix: hosts, beschikbaarheid, open problemen en de belangrijkste waarden (CPU, RAM, schijf, uptime, ping).

Instellingen:

- `url`: https://zabbix.example.com (de webinterface, zonder /api_jsonrpc.php)

Sleutels:

- `token`: API-token (Gebruikers → API-tokens, met een gebruiker die alle hosts mag lezen)


## clusterforge

**ClusterForge.** ClusterForge: de HA-clusters van ClusterForge (status, nodes, VIP, databases, incidenten, updates, CrowdSec, firewall) en het beveiligingsoverzicht (SOC), via de alleen-lezen dashboard-API van ClusterForge.

Instellingen:

- `url`: http://<IP van ClusterForge>:8080 (rechtstreeks op IP, zonder /api)
- `cluster`: optioneel: slug, naam of id van één cluster; leeg = alle clusters
- `soc`: true voor het beveiligingsoverzicht (SOC) in plaats van de clusters
- `node`: optioneel: id of hostname van één node (zet de beheerde sync zelf)
- `app`: optioneel: één app uit ClusterForge (slug, bv. plex; zet de app-sync zelf)
- `sync`: op een API van soort ClusterForge: false om geen app-tegels te laten beheren (standaard aan)
- `link`: optioneel: adres waarmee je ClusterForge in de browser opent (bv. https://clusterforge.example.com); standaard het adres van de API
- `insecure`: true bij https met een zelfondertekend certificaat

Sleutels:

- `token`: API-token cfa_… (ClusterForge: Instellingen → Dashboard-API (homepage) → Token maken)


## vaultx

**VaultX.** VaultX: de wachtwoordkluis, notities, links en appcatalogus van VaultX, via zijn lees-API voor dashboards.

Instellingen:

- `url`: http://<IP van VaultX> (rechtstreeks op IP: poort 80 op de Debian-container, 8080 met Docker; zonder /api)
- `link`: optioneel: adres waarmee je VaultX in de browser opent (bv. https://vaultx.example.com); standaard het adres van de API
- `insecure`: true bij https met het zelfondertekende certificaat van VaultX

Sleutels:

- `token`: API-sleutel vxk_… (VaultX: je account → API-sleutels voor je dashboard → Sleutel aanmaken)


## projectstatus

**Projectstatus (GitHub).** Projectstatus: per GitHub-repo de laatste release of merge, de open pull requests en de laatste uitrol.

Instellingen:

- `url`: https://api.github.com (of https://github.com/<eigenaar>; GitHub Enterprise: https://<server>/api/v3)
- `repos`: repo's als eigenaar/naam, gescheiden door komma's (bv. Jonasz1996/homepage, acme/vaultx)
- `owner`: optioneel, zonder repos: de laatst bijgewerkte repo's van deze gebruiker of organisatie (hoogstens 20)
- `workflow`: optioneel: alleen deze workflow telt als uitrol (bv. deploy.yml); standaard de deployments van GitHub, anders de laatste Actions-run op de standaardbranch
- `refresh`: om de hoeveel minuten GitHub opnieuw vragen (standaard 10)
- `alert_failed`: true (standaard): de check wordt rood als de laatste uitrol mislukte

Sleutels:

- `token`: read-only token van GitHub (fine-grained github_pat_… met enkel leesrechten, of ghp_…)


## ics

**Agenda (ICS).** Agenda uit een ICS-feed (iCalendar), zoals de agenda van agenda.example.com, Nextcloud of Google Agenda.

Instellingen:

- `url`: https://agenda.example.com/ics (ook webcal:// of met ?token=... in de url)
- `days`: hoeveel dagen vooruit (standaard 14)
- `refresh`: om de hoeveel minuten de feed opnieuw ophalen (standaard 15)
- `tz`: tijdzone voor afspraken zonder tijdzone (standaard Europe/Brussels)
- `insecure`: true bij een zelfondertekend certificaat
- `name`: optioneel: naam van de eerste feed, als er meer dan één is (standaard: agenda)
- `feeds`: optioneel: extra feeds, één per regel of als lijst, elk als naam = url (bv. Sonarr = https://sonarr.../Sonarr.ics?apikey=...)

Sleutels:

- `token`: optioneel: Bearer-token
- `username`: optioneel: basic auth
- `password`: optioneel: basic auth


## transmission

**Transmission.** Transmission (ronde 2 nr. 6): snelheid, actieve torrents en de lijst, via de RPC van Transmission.

Instellingen:

- `url`: http://192.168.40.50:9091
- `rpc_path`: /transmission/rpc (alleen als je het veranderde)

Sleutels:

- `username`: gebruiker (alleen met rpc-authentication-required)
- `password`: wachtwoord


## authentik

**Authentik.** Authentik: de login voor de apps (SSO), via zijn API v3 met een API-token. Wat de tegel en het mini
dashboard tonen (logins, outposts, certificaten, applicaties, taken, beheerders) en welke rechten het token daarvoor
nodig heeft: [Authentik](authentik.md#welke-rechten-het-token-nodig-heeft).

Instellingen:

- `url`: https://auth.example.com (het adres van Authentik, zonder /api; of rechtstreeks http://<IP>:9000)
- `insecure`: true bij https met een zelfondertekend certificaat (bv. https://<IP>:9443)
- `failed_err`: rood vanaf zoveel mislukte logins in 24 uur (standaard 25; een mogelijke aanval)
- `token_identifier`: de Identifier van het API-token in Authentik (voor Tokenverval; leeg = het enige API-token dat dit account ziet)

Sleutels:

- `token`: API-token (Authentik: Directory → Tokens and App passwords → Create, soort API Token)


## rest

**Eigen API.** Eigen API (REST) uit API-beheer: adres, aanmelding en sleutels op de API, de rest zijn eigen calls.

Instellingen:

- `auth`: {"type": "header", "name": "X-Api-Key"} (none, bearer, header, query of basic)
- `headers`: {"Accept": "application/json"} (niet geheim)

Sleutels:

- `token`: API-sleutel of token
- `username`: bij basic
- `password`: bij basic


## json

**Eigen JSON-API.** Eigen JSON-API: kies zelf welke velden op de tegel komen.

Instellingen:

- `url`: https://api.voorbeeld.be/status
- `fields`: [{"label": "temp", "path": "sensors.0.value", "suffix": " °C"}] (format: number, percent, bytes)
- `headers`: {"Accept": "application/json"} (niet geheim)

Sleutels:

- `token`: optioneel: Bearer-token
- `username`: optioneel: basic auth
- `password`: optioneel: basic auth


## customapi

**Custom API (homepage.dev).** Eigen JSON-API: kies zelf welke velden op de tegel komen.

Instellingen:

- `url`: https://api.voorbeeld.be/status
- `fields`: [{"label": "temp", "path": "sensors.0.value", "suffix": " °C"}] (format: number, percent, bytes)
- `headers`: {"Accept": "application/json"} (niet geheim)

Sleutels:

- `token`: optioneel: Bearer-token
- `username`: optioneel: basic auth
- `password`: optioneel: basic auth
