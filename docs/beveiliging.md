# Beveiliging (plugins)

Security-integraties met gratis API's (Jonas, 8/12/2026). Elke integratie is een aparte plugin (aan/uit onder
Instellingen → Huisstijl). Ze hebben dezelfde regels:

- **Alleen lezen**: enkel GET-verzoeken, nooit iets wijzigen bij de dienst.
- **Eigen cache en time-outs** (10 seconden): de worker haalt op volgens het schema van de bron, het dashboard leest
  uit de cache.
- **Faalt een API**, dan blijft de laatste waarde staan, met **verouderd** en de fout.
- **Sleutels** vul je zelf in. Ze worden versleuteld bewaard en komen nooit terug naar de browser (alleen de laatste
  4 tekens). Ze komen ook nooit in een log, een melding of een foutmelding.
- **Verbruik**: elke oproep telt mee per dienst (vandaag en deze maand), samen met de limieten uit de antwoordkoppen
  (`X-RateLimit-*`). Dat toont de plugin *API-sleutels en verbruik*.
- **Meldingen** gaan met bron *beveiliging* naar het meldingencentrum, en meteen via ntfy als *beveiliging meteen* aan
  staat in Instellingen → Meldingen (ntfy).
- Het kaartje **Beveiliging** in de widgetrij geeft per plugin één regel. Klik op die regel om het venster te openen.

## 1. Blootstelling WAN

**Infra → Blootstelling WAN.** Eén keer per dag vraagt de homepage `https://internetdb.shodan.io/<ip>` (zonder
sleutel). Je ziet open poorten, CVE's (met een link naar NVD), tags, hostnamen en software (CPE).

- **IP**: standaard het publieke IP dat de homepage zelf opvolgt (Netwerk). Je kunt ook een vast WAN-IP instellen.
- **Meldingen**: een nieuwe open poort of een nieuwe CVE ten opzichte van de vorige keer is oranje (ntfy: high). Een
  poort die dicht ging, is info. De eerste meting, en de eerste meting na een nieuw IP, is een nulmeting zonder melding.
- **404 van InternetDB** betekent dat Shodan niets over het IP weet. Dat is goed nieuws: niets open gezien.
- **Vernieuwen** kan hoogstens één keer per minuut.

## 2. IP-reputatie

**Infra → IP-reputatie**, of typ een publiek IP-adres in het zoekveld (Ctrl+K) en kies *reputatie*. Andere vensters
openen het met `dash.open('ipreputatie', { ip })`. Een privé-adres gaat nooit naar buiten.

| Bron | Adres | Sleutel (kop) | Quotum |
|---|---|---|---|
| CrowdSec CTI | `GET https://cti.api.crowdsec.net/v2/smoke/<ip>` | `x-api-key` (console.crowdsec.net → CTI) | klein, per maand (standaard 30, instelbaar) |
| AbuseIPDB | `GET https://api.abuseipdb.com/api/v2/check?ipAddress=<ip>&maxAgeInDays=90` | `Key` | 1000 per dag |
| GreyNoise community | `GET https://api.greynoise.io/v3/community/<ip>` | `key`, optioneel | beperkt zonder sleutel |

- Elke bron apart aan of uit (⚙ in het venster). Daar vul je ook de sleutels en het quotum in.
- Een antwoord blijft **24 uur** bewaard per bron en IP, in de database (gedeeld door de nodes).
- De homepage telt zelf mee en leest `X-RateLimit-Remaining` waar de bron dat geeft. **Is het quotum op, dan vraagt hij
  die bron niets meer** tot de volgende dag of maand. In het kaartje Beveiliging zie je het verbruik; vanaf 80% is het
  oranje, en een geweigerde sleutel ook.
- Het oordeel is het slechtste van de bronnen: kwaadaardig, verdacht, onbekend of goed.

## 3. CVE-radar

**Infra → CVE-radar.** Twee keer per dag haalt de worker de lijst van CISA met lekken die nu actief misbruikt worden
(KEV, `known_exploited_vulnerabilities.json`, zonder sleutel). Hij houdt alleen de lekken voor **je merken** over:
de leverancier of het product bevat de naam, hoofdletters maken niet uit. Voor die lekken vraagt hij in één oproep de
**EPSS**-score op bij FIRST (`api.first.org/data/v1/epss?cve=...`): de kans op misbruik in de komende 30 dagen.

- Standaard merken: Linux, Debian, OpenSSH, nginx, Docker, PostgreSQL, Proxmox, Synology, Zabbix, Home Assistant,
  Nextcloud, OPNsense, Grafana, Cloudflare. Pas ze aan in het venster.
- Een **nieuw lek** voor je merken is een melding (oranje, ook via ntfy). De eerste keer, en na het wijzigen van de
  merken, is een nulmeting zonder meldingen.
- Elke CVE linkt naar NVD. Je ziet ook of het lek in ransomware gebruikt wordt, en de deadline van CISA.

## 4. Dreigingsfeeds

**Infra → Dreigingsfeeds.** Om de 6 uur, elke feed apart (faalt er één, dan blijft zijn laatste teller staan):

| Feed | Adres | Sleutel | Wat je ziet |
|---|---|---|---|
| ThreatFox | `threatfox.abuse.ch/export/json/recent/` | Auth-Key (kop `Auth-Key`) | IOC's van de laatste 48 uur, top-5 malware |
| URLhaus | `urlhaus-api.abuse.ch/v1/urls/recent/` | Auth-Key | recente kwaadaardige URL's, hoeveel online |
| Feodo Tracker | `feodotracker.abuse.ch/downloads/ipblocklist_recommended.json` | Auth-Key | C2-servers van botnets |
| Spamhaus DROP | `www.spamhaus.org/drop/drop_v4.json` | geen | netwerken op de DROP-lijst |
| Tor-exits | `check.torproject.org/torbulkexitlist` | geen | exitnodes van Tor |

- De Auth-Key van abuse.ch is gratis (auth.abuse.ch) en geldt voor alle drie hun feeds.
- De homepage bewaart alleen tellers en de top-5, niet de lijsten zelf.
- Staat je **publieke IP** op Feodo, Spamhaus DROP of de Tor-lijst, dan krijg je een rode melding (ntfy: urgent). Gaat
  het er weer af, dan komt er een "opgelost".

## 5. Certificaten en domein

**Infra → Certificaten en domein.** Om de 6 uur vraagt de worker bij crt.sh
(`https://crt.sh/?q=%.jbogaert.be&output=json&exclude=expired`, zonder sleutel, met een time-out van 60 seconden,
want crt.sh is traag) alle geldige certificaten voor je domein op uit de openbare Certificate Transparency-logs.

- Je ziet hoeveel certificaten en namen, per uitgever, welk certificaat eerst verloopt, en de nieuwste.
- Een certificaat van een **uitgever die niet in je lijst staat** is een rode melding (ntfy: urgent), elk certificaat
  één keer. Standaard bekend: Let's Encrypt, Google Trust Services, Cloudflare, ZeroSSL en SSL.com (wat Cloudflare en
  NPM gebruiken).
- De **vervaldatum van het domein** komt uit Gezondheid → Domeinen (RDAP via `rdap.org`, dagelijks, met meldingen 30,
  7 en 1 dag op voorhand). Een domein dat je hier instelt, komt daar vanzelf bij. DNS Belgium geeft voor .be geen
  vervaldatum: vul ze dan zelf in bij Gezondheid.

## 6. Actieve bans

**Infra → Actieve bans.** Elk half uur vraagt de worker de beslissingen van je CrowdSec op via de lokale API:
`GET <LAPI>/v1/decisions` met kop `X-Api-Key`. Maak de sleutel op de CrowdSec-machine met
`cscli bouncers add homepage-dashboard`. Een bouncer-sleutel mag alleen lezen: de homepage kan niets bannen of
vrijgeven.

- Je ziet het aantal bans, per herkomst (eigen detectie, met de hand, console, community-blokkeerlijst), de
  scenario's van je eigen detecties, en de nieuwste eigen beslissingen.
- **Landen**: de beslissingen die een bouncer krijgt, hebben geen land. Alleen bans op een heel land (scope
  Country) staan onder Landen. Een top-landen per IP vraagt een machine-login op de LAPI (alerts), en die kan ook
  schrijven: daarom zit dat er bewust niet in.
- Het LAPI-adres instellen of nu vernieuwen kan van buitenaf alleen met een echte login (zoals andere acties).

## 7. API-sleutels en verbruik

**Infra → API-sleutels en verbruik.** Eén overzicht van elke dienst die de homepage gebruikt. Deze plugin vraagt zelf
niets op bij de diensten: hij leest wat de andere plugins al bijhouden.

- **Sleutel**: alleen de laatste 4 tekens. Van een wachtwoord zie je enkel dat het er is.
- **Geldig**: de laatste oproep met die sleutel werd niet geweigerd (401/403). Een sleutel die nog niet gebruikt is,
  staat op "nog niet gebruikt": de plugin verbruikt geen quotum om hem te testen.
- **Verbruik** vandaag en deze maand, tegenover het quotum: CrowdSec CTI per maand en AbuseIPDB per dag zoals
  ingesteld bij IP-reputatie, anders de limiet uit de antwoordkoppen (`X-RateLimit-*`) als de dienst die meegeeft.
- **API-beheer** (Cloudflare, Proxmox, PBS, Home Assistant, GitHub, Authentik, ...): de sleutels per veld gemaskeerd,
  met geldigheid en vervaldatum uit de tokencontrole van de worker (twee keer per dag; Cloudflare via
  `/user/tokens/verify`). Het verbruik van die API's telt de homepage niet.
- **Zoeken**: de Brave-sleutel gemaskeerd; het verbruik zie je in het dashboard van Brave.
- Het kaartje Beveiliging toont een geweigerde sleutel in het rood, en een quotum boven 80 % of een token dat binnen
  30 dagen verloopt in het oranje.

Het overzicht zelf maakt geen verbindingen. De extra metingen hieronder wel (zie het network-blok).

### Cloudservices per app

Het tabblad **Per app** toont de inventaris van ClusterForge (8/12): elke externe dienst onder elke app die hem
gebruikt, met wat de homepage ervan meet. "Niet gemeten" staat alleen in de inventaris; "niet ingesteld" betekent dat
de sleutel of het adres ontbreekt, en dan vraagt de homepage niets op. De lijst staat in `backend/app/cloudverbruik.py`
(`CATALOGUS`).

Acht extra metingen, elk met een eigen cache en time-out, alleen lezen; faalt er een, dan blijft de laatste waarde
met "verouderd":

| Dienst | Hoe | Sleutel | Cache |
|---|---|---|---|
| OpenSubtitles | statusadres van **media** zonder sleutel (zie hieronder) | blijft in media | 1 uur |
| GitHub | `GET https://api.github.com/rate_limit` (telt zelf niet mee) | het projectstatus-token uit API-beheer | 30 min |
| Brevo | `GET https://api.brevo.com/v3/account`: credits tegenover het dagquotum (standaard 300) | eigen Brevo API-sleutel | 1 uur |
| Docker Hub | anonieme pull-limiet van je publieke IP: token van `auth.docker.io`, dan `HEAD` op het manifest van `ratelimitpreview/test` (telt niet als pull) | geen | 3 uur |
| Let's Encrypt | geen API: de vervaldata die de checks van de tegels al zien (NPM-publicaties) | geen | live |
| CrowdSec CTI | met dezelfde sleutel als AI-verslag delen ze het quotum: met "gedeeld" (standaard aan) geldt wat CrowdSec als resterend meegeeft | (IP-reputatie) | – |
| TMDB | `GET https://api.themoviedb.org/3/configuration`: alleen geldig of niet | v3-sleutel of v4-leestoken | 6 uur |
| Anthropic | `GET https://api.anthropic.com/v1/organizations/cost_report` (per dag, tot gisteren) tegenover het budget | admin-sleutel (`sk-ant-admin…`) | 6 uur |

Het budget van Anthropic (`monthly_budget_usd` in ClusterForge) vul je voorlopig zelf in bij Instellingen.

**Statusadres van media voor OpenSubtitles.** De homepage kopieert de sleutel van media niet. Media geeft op een
adres in het LAN, zonder sleutel, wat het zelf uit `GET /api/v1/infos/user` van OpenSubtitles haalt:

```json
{"opensubtitles": {"remaining_downloads": 15, "allowed_downloads": 20, "reset_time_utc": "2026-12-09T00:00:00Z"}}
```

(Zonder de buitenste sleutel `opensubtitles` mag ook.) Dat adres vul je in bij Instellingen.

## Firewall (ClusterForge, rol homepage)

De homepage-CT's mogen alleen via 80/443 naar domein-aliassen. Deze hosts moeten in de alias staan (de lijst groeit
met elke plugin):

```yaml
network:
  uitgaand:
    - tcp 443 naar internetdb.shodan.io        # 1. Blootstelling WAN
    - tcp 443 naar cti.api.crowdsec.net        # 2. IP-reputatie
    - tcp 443 naar api.abuseipdb.com           # 2. IP-reputatie
    - tcp 443 naar api.greynoise.io            # 2. IP-reputatie
    - tcp 443 naar www.cisa.gov                # 3. CVE-radar
    - tcp 443 naar api.first.org               # 3. CVE-radar
    - tcp 443 naar threatfox.abuse.ch          # 4. Dreigingsfeeds
    - tcp 443 naar urlhaus-api.abuse.ch        # 4. Dreigingsfeeds
    - tcp 443 naar feodotracker.abuse.ch       # 4. Dreigingsfeeds
    - tcp 443 naar www.spamhaus.org            # 4. Dreigingsfeeds
    - tcp 443 naar check.torproject.org        # 4. Dreigingsfeeds
    - tcp 443 naar crt.sh                      # 5. Certificaten en domein
    - tcp 443 naar rdap.org                    # 5. (al nodig voor Gezondheid → Domeinen; stuurt door naar het register,
                                               #    voor .be naar rdap.dns.be)
    - tcp 443 naar rdap.dns.be                 # 5. (.be via rdap.org)
    # 6. Actieve bans: tcp 8080 (of je LAPI-poort) naar de CrowdSec-LAPI in het LAN (geen domein-alias)
    - tcp 443 naar api.github.com              # 7. GitHub-limiet (ook projectstatus)
    - tcp 443 naar api.brevo.com               # 7. Brevo-credits
    - tcp 443 naar auth.docker.io              # 7. Docker Hub: anoniem token
    - tcp 443 naar registry-1.docker.io        # 7. Docker Hub: pull-limiet (HEAD)
    - tcp 443 naar api.themoviedb.org          # 7. TMDB
    - tcp 443 naar api.anthropic.com           # 7. Anthropic-kosten
    # 7. OpenSubtitles: het statusadres van media in het LAN (de homepage zelf gaat niet naar api.opensubtitles.com)
```
