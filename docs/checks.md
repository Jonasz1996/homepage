# Checks

Een check kijkt elke minuut (of zo vaak als je kiest) of een tegel werkt. Daaruit komen de kleur van de tegel, de
uptime, de meldingen en de openbare statuspagina. Het dashboard vervangt zo Uptime Kuma.

Instellen: **✎ bewerken → Monitoring** op een tegel. Met **nu testen** loopt de check één keer met wat er staat,
zonder op te slaan.

---

## Welke check kies je?

| Soort | Voor | Doel (leeg = uit de URL van de tegel) |
|---|---|---|
| **HTTP(S)** | een website of web-app | `https://plex.example.com` |
| **TCP** | een poort die open moet staan (SSH, een database) | `192.168.40.10:22` |
| **TCP met TLS** | LDAPS, SMTPS, IMAPS (636, 465, 993), of mail met STARTTLS (587, 143, 110) | `192.168.40.12:636` |
| **ping** | een toestel zonder dienst (switch, printer) | `192.168.40.2` |
| **DNS** | geeft je DNS-server (AdGuard) het juiste antwoord? A, AAAA, CNAME, MX, TXT, NS, SRV, CAA, PTR of SOA | `nas.example.com` |
| **push** | een script of back-up meldt zich zelf | (een push-adres) |
| **Docker-container** | draait een container, en is hij niet *unhealthy*? | (via je Portainer-tegel) |
| **API van de tegel** | een app achter een login, met de sleutels van de integratie | een pad en een JSON-veld |
| **Redis** | antwoordt Redis op `PING`? | `192.168.40.30` (poort 6379) |
| **PostgreSQL** | antwoordt de database? | `192.168.40.31` (poort 5432) |
| **MySQL / MariaDB** | stuurt de database zijn begroeting? | `192.168.40.32` (poort 3306) |
| **MongoDB** | antwoordt de database op `hello`? Bij een replicaset staat primary of secondary op de tegel | `192.168.40.35` (poort 27017) |
| **RabbitMQ** | antwoordt de broker op de AMQP-kop met Connection.Start? Product en versie staan op de tegel | `192.168.40.36` (poort 5672) |
| **SQL Server** | antwoordt de server op PRELOGIN? De versie (bv. SQL Server 2022) staat op de tegel | `192.168.40.37` (poort 1433) |
| **Kafka** | antwoordt de broker op ApiVersions? | `192.168.40.38` (poort 9092) |
| **Gameserver** | antwoordt een Steam/Source-server op A2S_INFO (UDP)? Spelers en map staan op de tegel | `192.168.40.39` (poort 27015) |
| **SNMP** | antwoordt het toestel op een SNMP v2c GET? Standaard sysUpTime (de uptime staat op de tegel), of een eigen OID met een verwachte waarde | `192.168.40.2` (poort 161) |
| **MQTT** | aanvaardt de broker (Mosquitto) een verbinding? | `192.168.40.33` (poort 1883, met TLS 8883) |
| **Minecraft-server** | antwoordt de server, en hoeveel spelers zijn er? | `192.168.40.34` (poort 25565) |
| **websocket** | zet de server een verbinding om naar een websocket (Home Assistant, een chat)? | `wss://ha.example.com/api/websocket` |

Twijfel je: HTTP voor alles met een webpagina, TCP voor de rest.

---

## HTTP

- **Goede statuscodes**: standaard alles onder 400; bv. `200-299,401` als een 401 normaal is.
- **Woord op de pagina**: down als het woord ontbreekt, of met *mag er juist niet staan* als het er staat.
- **JSON-veld**: bv. `status.health` = `ok`. Ook zoals Uptime Kuma en Gatus het schrijven: `$.status.health`, `items[0].naam`
  of `$["een naam"]`.
- **Header**: een header in het antwoord die een waarde moet bevatten, bv. `server` bevat `nginx` (hoofdletters tellen
  niet). Zonder waarde moet de header er gewoon zijn.
- **Doorverwijzing naar een andere host** (meestal de loginpagina van Authentik) is **down**: de check ziet dan de
  login, niet de app. Vink *doorverwijzing naar een andere host is gezond* aan als dat zo hoort, of gebruik de check
  *API van de tegel*.
- **Zelfondertekend**: een https-adres op een privé-IP (Proxmox op `:8006`) met een eigen certificaat is gezond, met
  het label *zelfondertekend*. Op een naam blijft een fout certificaat down; *certificaatfouten negeren* zet dat uit.
- **Methode**: GET (standaard), HEAD, POST, PUT, PATCH, DELETE of OPTIONS, zoals in Uptime Kuma. Een body (JSON,
  formulier of tekst) gaat mee bij POST, PUT, PATCH en DELETE.
- **Cache omzeilen**: een willekeurige `?_cb=` achter het adres bij elke check, zodat Cloudflare of een proxy geen
  bewaarde pagina geeft terwijl de app zelf plat ligt (Kuma 2.0: *cache buster*).
- Geen wachtwoorden in de headers: daarvoor is de check *API van de tegel*, met versleutelde sleutels.

---

## DNS

Kies het **record** en eventueel het **verwachte antwoord**: een IP bij A en AAAA, een naam bij CNAME en NS, de
mailserver bij MX (met of zonder voorrang: `mail.example.com` of `10 mail.example.com`), en bij TXT een stuk tekst dat
erin moet staan (bv. `v=spf1`). Bestaat de naam wel maar zonder zo'n record, dan is de check down.

Ook zoals Uptime Kuma: **SRV** (doel `_sip._tcp.example.com`; verwacht de naam, `5060 pbx.example.com` of de hele regel
`10 5 5060 pbx.example.com`), **CAA** (verwacht wat erin moet staan, bv. `letsencrypt.org`), **PTR** (het doel mag
een IP zijn, bv. `192.168.40.245`; verwacht de naam) en **SOA** (verwacht de naamserver of het serienummer).

---

## TCP met TLS

Vink bij een TCP-check **TLS** aan. Dan kijkt hij ook:

- of de TLS-handshake lukt ("spreekt deze poort wel TLS?" als het geen TLS is);
- of het certificaat klopt, tenzij je *certificaatfouten negeren* aanvinkt;
- hoe lang het certificaat nog geldt.

Check je op IP, vul dan de **naam op het certificaat** in (bv. `ldap.example.com`). Voor mail die TLS pas na de
begroeting start, kies **Eerst STARTTLS**: SMTP (587, 25), IMAP (143) of POP3 (110).

---

## Protocollen (zoals Uptime Kuma)

Redis, PostgreSQL, MySQL/MariaDB, MongoDB, RabbitMQ, SQL Server, Kafka, MQTT, Minecraft, een gameserver en SNMP openen een verbinding en zeggen het minimum om een antwoord te
krijgen. Er gaat **geen wachtwoord** mee: vraagt de server een login (Redis met `requirepass`, Mosquitto zonder
anonieme toegang), of weigert MySQL het IP van het dashboard, dan draait hij wel. De tegel is dan gezond met een
kanttekening (*vraagt een login (draait wel)*). Het doel is een host, of host:poort als het niet de standaardpoort is.

- **Redis** en **MQTT** kunnen ook met **TLS** (MQTTS op 8883), met dezelfde certificaatcontrole als TCP.
- **Minecraft** (Java-editie): op de tegel staan het aantal spelers en de versie, bv. *3/20 spelers, 1.21.1*.
- **websocket**: gezond bij `101 Switching Protocols` met het juiste antwoord van de server. Leeg doel = de URL van de
  tegel als `ws://` of `wss://`.

### Per protocol

Wat het dashboard vraagt, en wanneer de tegel gezond is. Geen enkel protocol stuurt een wachtwoord (behalve de
community bij SNMP, die je zelf invult).

| Soort | Poort | Wat het vraagt | Gezond als | Op de tegel |
|---|---|---|---|---|
| `redis` | 6379 (TCP) | `PING` | `+PONG`, of een login-vraag | *vraagt een login* |
| `postgres` | 5432 (TCP) | SSLRequest | `S` of `N` (TLS ja of nee) | |
| `mysql` | 3306 (TCP) | niets: de server begint | de begroeting, of *host mag niet aanmelden* | *weigert dit dashboard (1130)* |
| `mongodb` | 27017 (TCP) | `hello` (OP_MSG) | `ok: 1`, of een login-vraag | *rs0: primary* of *secondary* |
| `rabbitmq` | 5672 (TCP) | de AMQP 0-9-1-kop | Connection.Start | *RabbitMQ 3.13.1* |
| `sqlserver` | 1433 (TCP) | PRELOGIN (TDS) | het PRELOGIN-antwoord | *SQL Server 2022 (16.0.4135)* |
| `kafka` | 9092 (TCP) | ApiVersions v0 | een antwoord zonder fout (ook *versie niet ondersteund*) | |
| `mqtt` | 1883, met TLS 8883 (TCP) | CONNECT zonder gebruiker | CONNACK, ook met *niet toegelaten* | *vraagt een login* |
| `minecraft` | 25565 (TCP) | Server List Ping | een status in JSON | *3/20 spelers, 1.21.1* |
| `steam` | 27015 (UDP) | A2S_INFO (met de challenge) | een info-antwoord | *3/16 spelers, de_dust2* |
| `snmp` | 161 (UDP) | v2c (of v1) GET van sysUpTime of je OID | een antwoord zonder fout, met de verwachte waarde | *uptime 3 d 5 u* |
| `websocket` | die van de URL (TCP) | een HTTP-upgrade | `101` met de juiste Sec-WebSocket-Accept | |

Over UDP (gameserver, SNMP) is er geen verbinding: een server die niet antwoordt, is een time-out. Bij SNMP is dat
meestal een verkeerde community: een agent zwijgt dan.

## Omgekeerd

Met *omgekeerd* is de check gezond als hij **niet** lukt: een poort die dicht moet blijven (telnet, een oude
beheerpoort), of een server die uit moet staan. Lukt hij wel, dan gaat de tegel down met *Bereikbaar, maar deze check
is omgekeerd*. Kan bij HTTP, TCP, ping, DNS en de protocollen. Een instelfout (geen doel, een fout doel) blijft rood, ook omgekeerd.

---

## Certificaten

Bij HTTPS, TCP met TLS, wss:// en Redis of MQTT met TLS onthoudt het dashboard hoe lang het certificaat nog geldt. Je krijgt een melding 14 dagen
en nog eens 3 dagen voor het verloopt. Uitzetten per tegel: *melding als het certificaat bijna verloopt*; daar kies je ook
hoeveel dagen vooraf (4 tot 90, standaard 14), zoals een wildcard die je zelf vernieuwt en vroeger wil zien.

---

## Wanneer down, en wat meldt het

- **Traag**: met *traag boven (ms)* krijgt een gezonde tegel het oranje label *traag: 812 ms* als de check trager is
  dan de drempel (HTTP, TCP, ping, DNS en de protocollen). De tegel gaat er niet down van en er komt geen melding.
- **Pakketverlies** (ping): een ping-check stuurt 3 pakketten (*pakketten per ping*, 1 tot 10) en de responstijd is het
  gemiddelde. Vanaf *verlies vanaf (%)* (standaard 50) krijgt de tegel het oranje label *verlies: 67 %*; down is hij pas
  als er geen enkel antwoord terugkomt.

- **Down** na 1 tot 10 mislukte checks op rij (standaard 3, bij push 1). Daartussen staat de tegel oranje op
  *twijfel (1/3)*; met *bij twijfel opnieuw na* kijkt hij dan sneller.
- **Melden**: hier en op je gsm, alleen hier (🔔), of niet (alleen de tijdlijn). (*Ook meteen via ntfy* stuurt sinds
  het centrale meldingsysteem van 8/12/2026 niets meer naar ntfy: up/down meldt ClusterForge.) Zolang hij down is: geen herinnering, of elk uur,
  elke 4 uur of elke dag. Zie [Meldingen](meldingen.md).
- **Webhook**: elke melding over de tegel (down, nog down, weer bereikbaar, het certificaat) gaat ook als JSON naar
  een eigen adres: Discord leest `content`, Slack en Mattermost `text`, en Home Assistant of n8n kiezen uit `status`
  (`down` of `up`), `title`, `body`, `level`, `time` en `service`. Met **test** gaat er meteen een testbericht. Het
  adres gaat niet mee in een export (Discord zet de sleutel in het adres). Lukt de webhook niet, dan staat dat in de
  details van de tegel; na een uur ook in **! Aandacht**. De tegels gaan tegelijk, een trage webhook houdt de andere
  niet op. Een adres naar het dashboard zelf (localhost) of link-local (169.254.x.x) wordt geweigerd.
- **Responstijd**: in de details van de tegel staat naast elk uptime-percentage (24 uur, 7 en 30 dagen, een jaar) de
  gemiddelde responstijd, buiten onderhoud.
- **Afhankelijkheden**: hangt een CT af van zijn node, dan krijg je bij een node die down is één melding.
- **Pauzeren** en **onderhoud** zetten de meldingen uit. Ze vragen een recente 2FA en geven zelf een melding: dat is
  het eerste wat iemand met een gestolen sessie zou doen.

---

## Push-checks

Een script meldt zich zelf, zoals de push-monitors van Uptime Kuma.

1. Kies *push* als check, opslaan.
2. Mini dashboard van de tegel → **push-adres maken**.
3. Laat het script dat adres aanroepen, bv. `curl -fsS -m 10 "https://<dashboard>/api/push/<token>?status=up&msg=OK"`.

Blijft het signaal langer uit dan het interval plus wat speling, of meldt het script `status=down`, dan gaat de tegel
down. Standaard werkt het adres alleen thuis; voor een VPS vink je *ook van buitenaf* aan en zet je een uitzondering
voor `/api/push/*` in Authentik of Cloudflare Access. Het adres zelf is het geheim: *nieuw adres* maakt het oude
meteen ongeldig.

---

## Zonder DNS

Een check op `https://jelly.example.com` zou via DNS bij NPM uitkomen. Met een NPM-tegel stuurt het dashboard HTTP-
checks rechtstreeks naar de server achter NPM (met dezelfde headers), en anders naar het IP van NPM met de naam erbij.
Klik je op de tegel, dan opent nog altijd de naam. Ping en TCP testen de naam (dus NPM): vul het IP van de server in
als doel als je de server zelf wil. Meer in de handleiding, [Checks rechtstreeks, zonder DNS](handleiding.md#uptime-kuma-vervangen).

---

## Uptime Kuma vervangen

1. **! → instellingen → Checks op je tegels**: elke service uit Kuma heeft een tegel met een check.
2. Push-monitors: maak ze hier en pas in je scripts host en token aan.
3. Meldingen op je gsm aanzetten (🔔 → gsm) en een test sturen.
4. De statuspagina en badges: [docs/statuspagina.md](statuspagina.md).
5. Dan Kuma stoppen; bewaar zijn data een paar weken.

---

## Geschiedenis als CSV

In de details van een tegel staat bij de grafiek een link **CSV**: tijd, status, ms en fout van de gekozen periode,
om in een rekenblad te openen. Een kijker ziet die link niet.

---

## Alle velden

Zo heet elke instelling in een export (`check:` bij een tegel) en in de API. Leeg of weg = de standaard.

| Veld | Bij | Betekenis |
|---|---|---|
| `type` | alle | `http`, `tcp`, `ping`, `dns`, `push`, `container`, `api`, `redis`, `postgres`, `mysql`, `mqtt`, `minecraft`, `websocket`, `mongodb`, `rabbitmq`, `sqlserver`, `kafka`, `steam` of `snmp` |
| `target` | alle | het doel; leeg = uit de URL van de tegel |
| `interval` | alle | seconden tussen twee checks (15 tot 86400, standaard 60) |
| `down_after` | alle | down na zoveel mislukte checks op rij (1 tot 10) |
| `retry_interval` | alle | bij twijfel sneller opnieuw, na zoveel seconden |
| `remind_hours` | alle | zolang down: elke zoveel uur een herinnering (0 = nooit) |
| `slow_ms` | http, tcp, ping, dns, redis, postgres, mysql, mqtt, minecraft, websocket, mongodb, rabbitmq, sqlserver, kafka, steam, snmp | het label *traag* boven zoveel ms |
| `ping_count` | ping | pakketten per ping (1 tot 10, standaard 3) |
| `loss_pct` | ping | het label *verlies* vanaf zoveel % (standaard 50) |
| `ping_size` | ping | bytes data per pakket, zoals `ping -s` (1 tot 65500, standaard 56): groter om een MTU-probleem te zien |
| `notify` | alle | `push` (hier en gsm), `ntfy` (ook meteen via ntfy), `centrum` (alleen hier) of `uit` |
| `webhook` | alle | een adres dat elke melding als JSON krijgt (niet in een export) |
| `invert` | http, tcp, ping, dns, redis, postgres, mysql, mqtt, minecraft, websocket, mongodb, rabbitmq, sqlserver, kafka, steam, snmp | `true` = gezond als de check niet lukt |
| `cert_notify` | http, tcp met TLS, redis, mqtt, websocket | `false` = geen melding als het certificaat bijna verloopt |
| `cert_days` | http, tcp met TLS, redis, mqtt, websocket | vanaf zoveel dagen voor het verloopt een melding en *Aandacht* (4–90, standaard 14) |
| `paused` | alle | `true` = gepauzeerd |
| `direct` | http, tcp, ping | `false` = via de naam (DNS en NPM) checken, niet rechtstreeks |
| `insecure` | http, tcp met TLS, redis, mqtt, websocket | certificaatfouten negeren |
| `keyword` | http | een woord dat op de pagina moet staan |
| `keyword_absent` | http | `true` = het woord mag er juist niet staan |
| `keyword_case` | http | `true` = hoofdletters tellen bij het woord (standaard niet; zoals Kuma) |
| `json_path` | http, api | een JSON-veld, bv. `status.health` of `$.items[0].naam` |
| `json_value` | http, api | de waarde die dat veld moet hebben |
| `accept` | http | goede statuscodes, bv. `200-299,401` |
| `follow_redirects` | http | doorverwijzingen volgen |
| `cache_bust` | http | `true`: een willekeurige `?_cb=` achter het adres, zodat een cache (Cloudflare, een proxy) geen oude pagina geeft |
| `same_host` | http | oud, niet meer nodig: een doorverwijzing naar een andere host is altijd down |
| `redirect_ok` | http | `true` = een doorverwijzing naar een andere host is gezond |
| `timeout` | alle | seconden voor de check opgeeft (1 tot 60) |
| `method` | http | `GET` (standaard), `HEAD`, `POST`, `PUT`, `PATCH`, `DELETE` of `OPTIONS` |
| `body` | http | wat er met POST, PUT, PATCH of DELETE meegaat |
| `body_type` | http | `json`, `form` of `text` |
| `headers` | http | extra headers, zonder wachtwoorden |
| `header_name` | http | een header in het antwoord die er moet zijn |
| `header_value` | http | wat die header moet bevatten |
| `dns_server` | dns | het IP van de DNS-server (bv. AdGuard) |
| `dns_port` | dns | de poort van die server (standaard 53) |
| `community` | snmp | de community (v2c), standaard `public`; gaat niet mee in een export |
| `oid` | snmp | een eigen OID, bv. `1.3.6.1.2.1.1.1.0`; standaard sysUpTime |
| `snmp_version` | snmp | `1` voor SNMP v1 (oude printers en UPS'en); standaard v2c |
| `record` | dns | `A`, `AAAA`, `CNAME`, `MX`, `TXT`, `NS`, `SRV`, `CAA`, `PTR` of `SOA` |
| `expect` | dns, snmp | het verwachte antwoord, bv. een IP bij A; bij snmp een stuk tekst dat in de waarde moet staan |
| `tls` | tcp, redis, mqtt | ook een TLS-handshake |
| `tls_name` | tcp met TLS, redis, mqtt | de naam op het certificaat als het doel een IP is |
| `starttls` | tcp met TLS | eerst STARTTLS: `smtp`, `imap` of `pop3` |
| `portainer_id` | container | de Portainer-tegel |
| `env` | container | de omgeving in Portainer |
| `container` | container | de naam van de container |
| `path` | api | het pad bij de API van de tegel |

---

## Problemen

- **Alle tegels down tegelijk**: de container bereikt zijn DNS of het netwerk niet. Eén melding in plaats van honderd,
  en bovenaan **!**. Kijk de DNS-server van de container na.
- **"Doorverwezen naar ... (loginpagina?)"**: Authentik staat voor de app. Zie HTTP hierboven.
- **"ConnectError"**: de container bereikt het doel niet, meestal de firewall tussen de VLAN's. **net → firewall** geeft
  de regel voor OPNsense.
- **"Certificaat niet vertrouwd"** bij TCP met TLS op een IP: vul de naam op het certificaat in.
- **Een tegel staat grijs**: de check geeft geen resultaat meer (de worker loopt niet). Kijk in **!**.
