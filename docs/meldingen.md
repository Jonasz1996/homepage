# Meldingen

Het dashboard meldt dingen langs drie wegen. Je kan ze los of samen gebruiken.

| | Waar | Wanneer | Instellen |
|---|---|---|---|
| 🔔 | **Meldingencentrum**, de bel in de titelbalk | alles, altijd | niets: staat altijd aan |
| 📱 | **Web push** op je gsm of browser | meteen, vanaf het niveau dat je per toestel kiest | Instellingen → Meldingen op je gsm |
| ✉ | **ntfy** (je eigen ntfy-server) | één samenvatting per dag, en kritieke diensten meteen | Instellingen → ntfy-samenvatting |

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

1. **Instellingen → ntfy-samenvatting**: adres van je ntfy-server (standaard `http://192.168.105.172:8093`), topic
   (standaard `jonas-alerts`) en eventueel een token. Het token komt nooit terug naar de browser.
2. Kies het **uur** van de samenvatting (Brusselse tijd) en vanaf welk **niveau** iets erin komt.
3. Noem diensten **kritiek** in de lijst eronder. Een storing van een kritieke dienst (en het herstel) komt meteen,
   niet pas in de samenvatting. Of per tegel: **✎ bewerken → Monitoring → Melden: ook meteen via ntfy**.

Verder:

- **Beveiligingsmeldingen meteen** (aanmeldingen, iets dat stilgelegd werd): standaard aan.
- **Ook een bericht op een rustige dag**: standaard uit. Zonder meldingen stuurt het dan niets.
- **Nachtrust** (bv. 23:00 tot 7:00, Brusselse tijd): dan komt alleen wat rood is (een storing en het herstel ervan)
  meteen; oranje (traag, twijfel, beveiliging in het oranje) wacht op de samenvatting. Standaard geen.
- De samenvatting vat per storing samen ("NAS down 14:02, hersteld 14:20"), ook wat al meteen verstuurd werd.
- Lukt versturen niet, dan probeert de worker opnieuw. Een kritieke melding die te lang niet weg raakte, komt alleen
  nog in de samenvatting.
- Laat OPNsense uitgaand verkeer niet zomaar door, laat dan de container naar je ntfy-server.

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
