# Meldingen

Het dashboard meldt dingen langs drie wegen. Je kan ze los of samen gebruiken.

| | Waar | Wanneer | Instellen |
|---|---|---|---|
| 🔔 | **Meldingencentrum**, de bel in de titelbalk | alles, altijd | niets: staat altijd aan |
| 📱 | **Web push** op je gsm of browser | meteen, vanaf het niveau dat je per toestel kiest | Instellingen → Meldingen op je gsm |
| ✉ | **ntfy** (de centrale ntfy van het homelab, plugin) | alleen de eigen meldingen van de homepage, als problemen met een ID | Instellingen → Meldingen (ntfy) |

Wat er **nu** mis is, staat niet in de meldingen maar onder **! Aandacht**. De meldingen zijn wat er gebeurde. De
**tijdlijn** is het archief.

---

## Het meldingencentrum

- Dezelfde storing of dezelfde melding staat er één keer, met ×3 als ze drie keer kwam.
- Een klik opent wat erbij hoort: de tegel, Webhooks, Tegels opruimen, ... Daarmee staat de hele groep op gelezen.
- *wis gelezen* wist niet wat nog naar je gsm moet. Zo kan iemand met een gestolen sessie "Login vanaf nieuw IP" niet
  wissen voor jij het ziet.

---

## Per check

Bij elke check (**✎ bewerken → Monitoring**) kies je hoe hij meldt, zoals bij Uptime Kuma per monitor:

- **Melden**: hier en op je gsm, ook meteen via ntfy, alleen hier (🔔), of niet (alleen de tijdlijn).
- **Webhook**: een eigen adres dat elke melding over de tegel als JSON krijgt (Discord, Slack, Home Assistant, n8n),
  met een knop **test**. Meer in [Checks](checks.md#wanneer-down-en-wat-meldt-het).

---

## Web push (gsm of browser)

Zonder Telegram, mail of een dienst van buiten: het dashboard versleutelt zelf (Web Push met VAPID).

1. Open het dashboard op je gsm (als app geïnstalleerd: Delen → Zet op beginscherm).
2. **Instellingen → Meldingen op je gsm → Dit toestel meldingen laten krijgen**.
3. Kies per toestel vanaf welk niveau: alleen storingen (*err*), ook waarschuwingen (*warn*), of alles (*info*).

De **nachtrust** uit de ntfy-instellingen geldt ook hier: dan komt alleen rood (en het herstel ervan) en het
weekrapport. De rest blijft in het meldingencentrum.

Wat altijd komt, ongeacht het niveau:

- **Aanmeldingen en beveiliging** (bv. een login vanaf een nieuw IP, iets dat meldingen stillegt), vanaf *warn*.
- **Het weekrapport**.
- **Herstel** ("NAS weer bereikbaar") komt op een toestel dat ook de storing kreeg. Op de gsm vervangt het nieuwste
  bericht over dezelfde storing het vorige.

---

## ntfy

Plugin **Meldingen (ntfy)** (aan/uit onder Instellingen → Huisstijl). Sinds 8/12/2026 draait ntfy centraal via
ClusterForge (cluster Mailrelay, VIP `192.168.109.10`, topic `homepage`); de oude server `192.168.105.172:8093`
(topic `jonas-alerts`) wordt uitgefaseerd en het venster waarschuwt als die nog ingesteld staat.

**Via ClusterForge (normaal).** ClusterForge zet in de omgeving van `cf-homepage-api` en `cf-homepage-worker`:

| Variabele | Standaard | |
|---|---|---|
| `NTFY_URL` | `http://192.168.109.10` | het interne VIP-adres, zodat melden werkt als NPM of Cloudflare plat ligt |
| `NTFY_TOKEN` | leeg | het token van gebruiker `app-homepage` (alleen schrijven op `homepage` en `homepage-*`); leeg = melden uit |
| `NTFY_TOPIC` | `homepage` | |

Staat `NTFY_TOKEN` er, dan gaan die voor op wat in het venster staat; server, topic en token zijn daar dan niet te
wijzigen, en het token komt nooit in de database, de browser of de logs. Uitzetten kan wel in het venster.

### Centraal meldingsysteem (8/12/2026)

Eén meldingsysteem voor heel het homelab, met ntfy als transport en één topic per applicatie. Afspraken:

1. **Niets dubbel.** ClusterForge meldt alle infra: een dienst up/down, schijf, back-ups, certificaten van diensten,
   updates, DB-replica's, en stuurt dat naar het kanaal van de betreffende app. De homepage stuurt daarom **geen**
   meldingen meer over tegels die plat liggen of traag zijn (ook niet voor "kritieke" tegels) en niets over haar eigen
   gezondheid (schijf, PostgreSQL, worker). Die blijven wel in het meldingencentrum en via web push.
2. **Problemen, geen berichtenstroom.** Elke melding heeft een vaste **probleem-ID** (bv. `wan:poort:8080`,
   `certdomein:jbogaert.be:123`, `sleutels:quotum:abuseipdb`). Die gaat als `sequence_id` mee (de ntfy-app werkt dan
   hetzelfde bericht bij) en staat onderaan als *Probleem-ID: ...*. Een bericht **Opgelost: ...** met dezelfde ID
   sluit het. Komt een open probleem terug, dan wordt dat gebundeld: niets nieuws, tenzij het erger wordt; na 24 uur
   één herinnering "(nog open)" met hoe vaak het gezien werd.
3. **Prioriteitentabel** (voor alle apps): 5 = dienst plat/dataverlies, 4 = degraded/back-up mislukt, 3 =
   waarschuwing, 2 = info, 1 = gelukt/ruis. De homepage gebruikt geen 5: rood = 4, oranje = 3, info en Opgelost = 2,
   de rustige dag = 1.

Wat de homepage wel naar ntfy stuurt:

| Bron | Probleem-ID | Prio | Opgelost als |
|---|---|---|---|
| Blootstelling WAN: nieuwe open poort / CVE | `wan:poort:<poort>`, `wan:cve:<CVE>` | 3 | Shodan hem niet meer ziet |
| Dreigingsfeeds: je IP op een lijst | `dreiging:<feed>` | 4 | je IP van de lijst is |
| Certificaten: onbekende uitgever | `certdomein:<domein>:<crt.sh-id>` | 4 | de uitgever bij de bekende staat of het certificaat verlopen is |
| API-sleutels: sleutel geweigerd | `sleutels:geweigerd:<dienst>` | 4 | de sleutel weer werkt |
| API-sleutels: quotum ≥ 80 % | `sleutels:quotum:<dienst>` | 3 | het quotum weer vrij is (nieuwe dag of maand) |
| Tokens in API-beheer: verloopt / verlopen | `token:<api>:<token>` | 3 / 4 | er een nieuw token is |
| CVE-radar: nieuw actief misbruikt lek | `cveradar:<CVE>` | 3 | (een gebeurtenis, geen Opgelost) |
| Netwerk › publiek: naam open van buitenaf | `pub:<naam>` | 4 | de naam dicht is |
| Aanmeldingen, iets stilgelegd (met vink) | `auth:<hash van de titel>` | 3 | (een gebeurtenis) |

Instellen:

1. **Instellingen → Meldingen (ntfy)**: zonder ClusterForge vul je hier server, topic en token zelf in. Het token wordt
   versleuteld bewaard en komt nooit terug naar de browser. **Testmelding sturen** toont meteen of het aankomt.
2. **Naar ntfy (prioriteit)**: vanaf 3 (standaard), vanaf 2 (ook info), of alleen 4. Het Opgelost komt altijd als het
   probleem zelf verstuurd werd.
3. **Nachtrust** (bv. 23:00 tot 7:00, Brusselse tijd): dan komt alleen prioriteit 4 meteen; de rest komt na de nacht.
4. **Dagoverzicht**: standaard **uit**. Open problemen staan al in ntfy tot hun Opgelost komt, dus een dagelijkse
   samenvatting voegt weinig toe. Zet je het aan, dan komt op het gekozen uur één bericht (prioriteit 2) met alleen de
   eigen problemen van de voorbije dag ("IP op lijst 14:02, opgelost 14:20").

Verder:

- Het venster toont de **open problemen** (gemeld via ntfy, nog zonder Opgelost).
- Elke melding heeft een **link** naar het dashboard (de melding zelf of het meldingencentrum): je eigen link, of het
  adres waarop je het dashboard opende toen je Bewaren of Testmelding sturen koos. Titels beginnen met "Homepage:".
- ntfy plat of geen token: de homepage werkt gewoon verder. De worker wacht hoogstens 5 seconden en probeert later
  opnieuw (30 s, 2 min, 10 min, 30 min); niets gaat verloren. Een melding die 12 uur niet weg raakte, komt niet meer
  apart (een Opgelost wel).
- Een oudere ntfy die `sequence_id` niet kent: de homepage stuurt dan zonder; de ID staat nog in de tekst.
- "Kritiek" op een tegel en *Melden: ook meteen via ntfy* bestaan nog (ClusterForge-beheer, Kuma-import), maar sturen
  niets meer naar ntfy: up/down is van ClusterForge.
- Firewall: elk privé-VLAN mag al naar `192.168.109.10` TCP 80 (ClusterForge declareert *uitgaand TCP 80 naar
  192.168.109.10 (ntfy)*). Abonneer je in de ntfy-app op topic `homepage` (server `https://ntfy.jbogaert.be`).

---

## Minder meldingen

Per tegel, bij **bewerken → check → Melden**:

- *hier en op je gsm* (standaard);
- *alleen hier (🔔)*: wel in het meldingencentrum, niet als push;
- *niet (alleen de tijdlijn)*: geen melding, wel op de tijdlijn.

Daarnaast:

- **Onderhoud** op een tegel of een groep zet de meldingen ervan uit, en ook die van alles wat ervan afhangt. Van een
  node in ClusterForge neemt het dashboard het onderhoud over (zie [ClusterForge](clusterforge.md)).
- **Gepland onderhoud** (Beheer → Gepland onderhoud): vensters vooraf, op gekozen weekdagen (bv. zondag
  03:00-04:00 voor updates).
- **Afhankelijkheden**: hangt een CT of VM af van zijn node (op de tegel ingesteld), dan krijg je bij een node die
  down is één melding over de node, en niet nog eens één per CT of VM erop.
- **Zolang down, herinneren** (per tegel): standaard geen herinnering. Je kan om de zoveel uur een herinnering vragen
  zolang de storing duurt.

Onderhoud aanzetten, een check pauzeren, een cronjob dempen of een webhook uitzetten vraagt een recente 2FA. Je krijgt
er zelf een melding van, ook op je gsm: dat is het eerste wat iemand met een gestolen sessie zou doen.

---

## Waar komt wat terecht

| Wat | 🔔 | 📱 | ✉ ntfy |
|---|---|---|---|
| Tegel down of weer bereikbaar | ja (behalve *niet*) | volgens het niveau van het toestel (niet bij *alleen hier*) | in de samenvatting; meteen als de dienst kritiek is |
| Login vanaf nieuw IP, iets stilgelegd | ja | ja, altijd | meteen (als *beveiliging* aan staat) |
| Eerste login via een Authentik-groep | ja | ja, altijd | meteen (als *beveiliging* aan staat) |
| Webhooks (Proxmox, PBS, Home Assistant, ...) | ja | volgens het niveau | in de samenvatting |
| Logregels (meldingsregels) | ja | volgens het niveau | in de samenvatting |
| Weekrapport | ja | ja, altijd | nee |

---

## Problemen

- **Geen push op de gsm**: Instellingen → Meldingen op je gsm toont per toestel de laatste fout, en *test* stuurt een
  proefbericht. Kent de pushdienst het toestel niet meer (afgemeld, app verwijderd), zet het dan opnieuw aan op dat
  toestel.
- **ntfy stuurt niets**: *Testbericht* in het venster toont de fout. "ConnectError": de container bereikt de
  ntfy-server niet (OPNsense).
- **Te veel meldingen van één tegel**: zet die tegel op *alleen hier*, of geef hem een afhankelijkheid naar zijn node.
