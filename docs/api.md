# Openbare adressen

Bijna alles in de API vraagt een login (een sessiecookie, en bij een wijziging de header
`X-Requested-With: homepage`). Deze pagina somt op wat **zonder** sessie bereikbaar is, wat het terugstuurt en hoe het
begrensd is. `tests/test_openbare_adressen.py` faalt zodra er een route zonder login bijkomt die hier niet staat: een
nieuw openbaar adres is altijd een bewuste keuze.

Achter NPM met Authentik (forward-auth) moeten de adressen uit *Voor scripts en apps* en *Openbaar* een uitzondering
krijgen; de rest gaat gewoon door Authentik (zie [Authentik](authentik.md)).

## Voor scripts en apps

| Adres | Wat | Begrenzing |
|---|---|---|
| `GET /api/ping` | `{"ok": true}`: de API draait (voor de installer en de e2e-tests). | geen, er gebeurt niets |
| `GET /api/healthz` | `{"ok": ..., "herstart": ...}`, 200 of 503: database, worker en of de API oude code draait. Voor Zabbix of een web scenario. Van buitenaf (niet het LAN): 404. | 5 s in het geheugen |
| `GET /.well-known/security.txt` | security.txt (RFC 9116): `Contact` (HOMEPAGE_SECURITY_CONTACT of het meldformulier van de repository), `Expires`, `Policy`. 404 als er geen contact bekend is. | 1 dag (Cache-Control) |
| `GET /api/security.txt` | Hetzelfde; nginx geeft het door als `/.well-known/security.txt`. | 1 dag |
| `GET /api/push/{token}`, `POST /api/push/{token}` | Een push-check meldt zich, zoals bij Uptime Kuma: `?status=up&msg=OK&ping=`. Het token is het geheim. | 30 signalen per minuut per check; na 20 onbekende tokens per IP een 429; body tot 16 kB |
| `POST /api/hooks/{token}` | Webhook van Proxmox, PBS, Home Assistant, Uptime Kuma of een eigen script: wordt een melding. | 60 per minuut per webhook; body tot 64 kB |

## Openbaar

Alleen wat je zelf openbaar zette (Beheer → Statuspagina): de rest bestaat voor deze adressen niet.

| Adres | Wat | Begrenzing |
|---|---|---|
| `GET /api/openbaar/status` | De statuspagina als JSON: gekozen tegels, uptime van 30 dagen, incidenten en gepland onderhoud. | 120 per minuut per IP, 30 s cache |
| `GET /api/openbaar/status.atom` | Dezelfde incidenten als Atom-feed. | idem |
| `GET /api/openbaar/badge/{service_id}.svg` | Badge met de status van een openbare tegel. | idem |
| `GET /api/openbaar/huisstijl`, `GET /api/openbaar/huisstijl/logo/{sha}` | Logo, naam en accentkleur voor het loginscherm (plugins Huisstijl en Loginscherm). Leeg of 404 als een van beide uit staat. | idem |
| `GET /api/taal` | De standaardtaal van de installatie en de talen die er zijn (voor het loginscherm); met een sessie je eigen taal. | geen, er gebeurt niets |
| `GET /api/openbaar/badge/{service_id}/uptime.svg` | Badge met de uptime van 24 uur (`?dagen=7` of `30`). | idem |
| `GET /api/openbaar/badge/{service_id}/ping.svg` | Badge met de gemiddelde responstijd van het laatste uur (`?uur=24`). | idem |
| `GET /api/openbaar/badge/{service_id}/certificaat.svg` | Badge met het aantal dagen dat het certificaat nog geldt. Elke badge: `?label=` voor een eigen tekst. | idem |

## Aanmelden

Deze adressen werken zonder sessie omdat ze er een maken (of afsluiten). Mislukte pogingen tellen per IP en per account.

| Adres | Wat |
|---|---|
| `GET /api/auth/state` | Of er al een account is, of je aangemeld bent en welke manieren er zijn. |
| `POST /api/auth/setup` | Het eerste account, alleen met het setup-token en zolang er geen account is. |
| `POST /api/auth/login` | Gebruikersnaam, wachtwoord en 2FA-code. |
| `POST /api/auth/herstel` | Een herstelcode als je 2FA kwijt is. |
| `POST /api/auth/logout` | Afmelden (zonder sessie: niets te doen). |
| `POST /api/auth/forward` | Aanmelden via forward-auth van NPM en Authentik; telt alleen met het juiste geheim. |
| `GET /api/auth/oidc` | Of OIDC aan staat. |
| `GET /api/auth/oidc/start` | Naar de login van Authentik. |
| `GET /api/auth/oidc/callback` | Terug van Authentik: state, nonce en PKCE worden nagekeken. |

## Auditlog (alleen een beheerder, met een sessie)

`/api/auth/audit` en `/api/auth/audit.csv` (GET) nemen dezelfde filters: `action` (soort), `ip` (begin van het
adres, bv. `192.168.0.`), `wie` (gebruikersnaam), en `van` en `tot` (`JJJJ-MM-DD`, allebei inbegrepen). De CSV heeft de kolommen `tijd,wie,wat,ip,details,node`, hoogstens
10 000 regels, en cellen die met `=`, `+`, `-` of `@` beginnen krijgen een `'` ervoor (geen formules in een rekenblad).
Een API-token krijgt 403: het auditlog is niet alleen lezen voor iedereen. Elke download staat zelf in het auditlog.

## Met een eigen controle

Geen sessie in de route zelf, wel een eigen sleutel of een controle binnenin.

| Adres | Controle |
|---|---|
| `PUT /api/webpush/subscriptions/renew` | De service worker vernieuwt zijn pushadres met een eigen vernieuwsleutel; 10 missers per IP en dan dicht. |
| `GET /api/ssh/files/dl/{token}` | Een download uit 📁 bestanden: een token van één minuut, één keer bruikbaar, gemaakt vanuit je sessie. |
| `WS /api/ssh/ws/{host_id}` | De terminal: de websocket kijkt de sessie, de Origin en (van buitenaf) een verse 2FA na voor hij opent. |
| `WS /api/cron/ws/run/{job_id}` | Een cronjob nu uitvoeren: dezelfde controle als de terminal. |
| `WS /api/cron/ws/tail/{target}` | Het log van een cronjob volgen: sessie en Origin, zonder verse 2FA (alleen lezen). |

## Met een API-token (alleen lezen)

Een script of browserextensie zonder Authentik en zonder 2FA-app stuurt `Authorization: Bearer hp_…` mee (maken in
**⚿ → API-tokens**, zie [Authentik](authentik.md)). Een token ziet wat een kijker ziet, ook dat van een beheerder, en
alleen met GET. `tests/test_ronde28.py` probeert elk adres hieronder met een token, en faalt als een kijker iets mag lezen
dat hier niet staat.

| Adres (GET) | Wat |
|---|---|
| `/api/layout` | Pagina's, groepen en tegels die de kijker mag zien (naam, adres, icoon, tags). |
| `/api/overzicht?delen=status` | De stand van elke tegel: status, sinds wanneer, responstijd, uptime van 24 uur. |
| `/api/services/{id}/history` | De checks van één tegel (`?hours=24`). |
| `/api/version` | De versie van het dashboard. |
| `/api/favorieten` | De favorieten van het account van het token. |
| `/api/thema` | Het thema (kleuren) van cssthema, als dat aan staat. |
| `/api/achtergrond` | De achtergrond van het dashboard. |
| `/api/huisstijl` | Logo, naam en accentkleur (plugin Huisstijl); het logo onder `/api/huisstijl/logo/<sha>`. |
| `/api/plugins` | Welke plugins aan staan (Instellingen → Huisstijl), voor de Live status op de tegels. |
| `/api/klokweer` | Klok en weer bovenaan, als dat aan staat. |
| `/api/taal` | De taal van het account van het token, de standaardtaal en de talen die er zijn. |

Een fout of verlopen token geeft 401 en telt als mislukte poging per IP (te veel: 429). Alles wat schrijft, of niet in
deze lijst staat, geeft 403. Een token kan beperkt zijn tot enkele pagina's (bij het maken aan te vinken): dan ziet het
alleen die tegels. Hoogstens 120 verzoeken per minuut per token, daarna 429 met `Retry-After`.

### Voorbeeld: welke tegels zijn down (shell)

Met `curl` en `jq`, bv. elke minuut uit cron. Dankzij de ETag kost een vraag zonder verandering bijna niets: het
dashboard antwoordt dan 304 zonder inhoud.

```sh
#!/bin/sh
# Zet in /etc/homepage-token: hp_... (alleen leesbaar voor jou: chmod 600)
TOKEN=$(cat /etc/homepage-token)
URL=https://homepage.example.com
curl -sf -H "Authorization: Bearer $TOKEN" "$URL/api/overzicht?delen=status" \
  | jq -r '.delen.status | to_entries[] | select(.value.status == "down") | .key' \
  | while read -r id; do
      curl -sf -H "Authorization: Bearer $TOKEN" "$URL/api/layout" \
        | jq -r --arg id "$id" '.pages[].groups[].services[] | select((.id|tostring) == $id) | .name'
    done
```

### Voorbeeld: een browserextensie (JavaScript)

Een badge met het aantal storingen. Bewaar het token in de opslag van de extensie (`chrome.storage.local`), niet in de
code, en geef de extensie alleen toegang tot het adres van je dashboard (`host_permissions`).

```js
const URL = 'https://homepage.example.com'
let etag = null
let down = 0

async function poll() {
  const { token } = await chrome.storage.local.get('token')
  const headers = { Authorization: `Bearer ${token}` }
  if (etag) headers['If-None-Match'] = etag
  const r = await fetch(`${URL}/api/overzicht?delen=status`, { headers })
  if (r.status === 304) return                    // niets veranderd
  if (r.status === 401) return chrome.action.setBadgeText({ text: '?' })  // token fout, verlopen of ingetrokken
  if (!r.ok) return                               // 429: later opnieuw
  etag = r.headers.get('ETag')
  const status = (await r.json()).delen.status
  down = Object.values(status).filter((s) => s.status === 'down').length
  chrome.action.setBadgeText({ text: down ? String(down) : '' })
}
chrome.alarms.create('poll', { periodInMinutes: 1 })
chrome.alarms.onAlarm.addListener(poll)
```
