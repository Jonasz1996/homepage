# Importeren en exporteren

Tegels in één keer binnenhalen uit een ander dashboard, of je eigen pagina's bewaren en verhuizen.

## Waar

**Beheer → Dashboard bewerken → import.** Plak de inhoud in het tekstvak, kies een bestand, of sleep het bestand op
het tekstvak. Het formaat wordt vanzelf herkend.

**Toevoegen aan**: een nieuwe pagina (met de naam die je invult) of een bestaande pagina. Een bestand dat zelf
pagina's heeft (een eigen export, Uptime Kuma, Dashy) maakt altijd nieuwe pagina's met hun eigen naam.

## Formaten

| Formaat | Herkend aan | Wat het wordt |
|---|---|---|
| homepage.dev `services.yaml` | een lijst van groepen | groepen (subgroepen als *Groep / Sub*) en tegels; `siteMonitor` wordt een HTTP-check, `ping` een ping-check; een `widget` wordt een tegel van dat soort, met wachtwoorden en sleutels versleuteld |
| homepage.dev `bookmarks.yaml` | een lijst van groepen met bladwijzers (`href`, `abbr`, `icon`) | elke groep een groep, elke bladwijzer een tegel zonder check (alleen http(s)-adressen); `services.yaml` en `bookmarks.yaml` importeer je na elkaar |
| eigen export | `pages:` | dezelfde pagina's, groepen en tegels terug (zonder geheimen) |
| Uptime Kuma (back-up, JSON) | `monitorList` | een pagina *Uptime Kuma*, met checks; zie [Overstappen van Uptime Kuma](overstap-kuma.md) |
| bladwijzers (HTML) | `<!DOCTYPE NETSCAPE-Bookmark-file-1>` | elke map (met zijn pad, bv. *Bladwijzerbalk / Homelab*) een groep, elke bladwijzer een tegel; alleen http(s), zonder check |
| Homarr (0.x, config van een bord, JSON) | `apps` met `categories` | een pagina met de naam van het bord, elke categorie een groep (apps daarbuiten in *Homarr*); de link is `externalUrl` (anders `url`), de statuscheck wordt een HTTP-check op `url` met de andere statuscodes |
| Glance `glance.yml` | `pages:` met `columns:` | elke pagina een pagina; een widget *monitor* wordt een groep met HTTP-checks (`check-url`, `allow-insecure`, `alt-status-codes`), elke groep van een widget *bookmarks* een groep met links; ook in een widget *group* of *split-column* |
| Homer `config.yml` | `services:` met `items:` | één pagina (de `title`); elke groep onder `services` een groep; `subtitle` wordt de beschrijving, `tag` een tag, een item met `type: Ping` een HTTP-check (op `endpoint` of de URL) |
| Dashy `conf.yml` | `sections:` | een pagina met de titel van Dashy, elke section een groep, elk item (en subItem) een tegel; `statusCheck` wordt een HTTP-check (met `statusCheckUrl`, `statusCheckAllowInsecure`, `statusCheckAcceptCodes`) |

Een tegel uit een eigen export houdt zijn instellingen, behalve de merken van ClusterForge (`cf_beheer`, `cf_tags`,
`cf_key`, `managed_by`, ...): de ClusterForge-sync neemt zo'n tegel daarna zelf over op naam, zonder dubbels.

Iconen: `mdi-`, `si-`, `sh-`, namen uit dashboard-icons (`plex`, `plex.svg`) en adressen komen mee. Bij Dashy wordt
`hl-plex` gewoon `plex`; `favicon`, Font Awesome en emoji niet. Bij Homarr wordt een icoon van dashboard-icons
(`…/dashboard-icons/png/plex.png`) gewoon `plex`; een pad op de Homarr-server zelf niet. Bij Glance wordt `si:x`
`si-x`, `mdi:x` `mdi-x`, `sh:x` `sh-x` en `di:x` gewoon `x`. Bij Homer komt een `logo` mee als het een
adres is (`https://...`); een pad in Homer (`assets/...`) en `icon` (Font Awesome) niet.

De config van Homarr 0.x staat op de server in `data/configs/<bord>.json` (in Docker het volume van `/app/data/configs`).

Bladwijzers exporteer je in Firefox via *Bladwijzers beheren → Importeren en reservekopie → Bladwijzers naar HTML
exporteren*, in Chrome en Edge via *Bladwijzerbeheer → ⋮ → Bladwijzers exporteren*. Het icoon komt mee als de
browser er een https-adres voor bewaart (Firefox); ingebakken iconen niet.

Extra pagina's van Dashy (`pages:` met een `path`) staan in andere bestanden: importeer die apart.

## Eerst kijken

**Voorvertoning** toont welke tegels er komen, met welke check, en welke zonder check meekomen en waarom (een soort uit
Kuma die hier niet bestaat, een ongeldige check). Er wordt dan nog niets bewaard.

Wat je in de voorvertoning **uitvinkt**, komt niet mee. Een groep die daardoor leeg wordt ook niet. Het vinkje bij een
groep zet al zijn tegels in één keer uit of aan.

Bij meer dan 15 tegels staat er een **zoekveld** boven de voorvertoning: op naam, check of groep. Wat je uitvinkt
blijft uit als je de zoekterm wist.

Naast elke tegel staat zijn **icoon**, zoals het op het dashboard komt. Een icoon dat niet laadt (een naam die
dashboard-icons niet kent) blijft leeg: pas het na het importeren aan via bewerken.

Staat een tegel al op het dashboard (hetzelfde adres of hetzelfde checkdoel), dan staat hij in de voorvertoning met
*bestaat al* en is hij al uitgevinkt. Zo maakt een tweede import geen dubbels; vink hem aan als je hem toch wilt. Verander je de
tekst, dan verdwijnen de voorvertoning en de vinkjes: klik dan opnieuw op Voorvertoning.

## Grenzen

Eén import mag hoogstens **2000 tegels, 300 groepen en 50 pagina's** hebben, en subgroepen hoogstens 10 niveaus diep.
Is het bestand groter, dan zegt het venster dat meteen ("Te groot voor één import ... Splits het bestand.") en wordt er
niets bewaard. Een YAML met aliassen die naar zichzelf of duizendvoudig verwijzen stopt ook meteen.

Van buitenaf (zie [Authentik](authentik.md)) vraagt een import met tegels die zelf iets ophalen (een integratie) eerst
een verse tweede factor.

## Exporteren

In de bewerkmodus:

- **export**: alle pagina's als YAML (`homepage-export.yaml`).
- **export pagina**: alleen de pagina die open staat (`homepage-<pagina>.yaml`). Handig om een pagina te delen of naar
  een ander dashboard te verhuizen.
- **export homepage.dev**: alle pagina's als `services.yaml` van [homepage.dev](https://gethomepage.dev), om tegels te
  delen met wie dat gebruikt. Met meer dan één pagina heet elke groep *Pagina / Groep*. Een HTTP-check wordt
  `siteMonitor`, een ping-check `ping`; integraties en geheimen gaan niet mee. Hier terug importeren kan ook.
- **export Dashy**: alle pagina's als `conf.yml` van [Dashy](https://dashy.to): elke groep een section (*Pagina / Groep*
  bij meer pagina's). Een HTTP-check wordt `statusCheck` (met `statusCheckUrl` als hij een ander adres controleert),
  een icoon uit dashboard-icons `hl-<naam>`, tags gaan mee; headers, notities, webhooks en geheimen niet. Hier terug
  importeren kan ook.

Een export bevat geen geheimen (wachtwoorden, API-sleutels, tokens): die blijven versleuteld in de database. Importeer
je een export op een ander dashboard, vul ze daar dan opnieuw in. Voor een volledige kopie, met geheimen, gebruik je
een back-up ([Back-ups](backups.md)).

Elke export (alles, één pagina, homepage.dev of Dashy) staat in de **auditlog** (⚿ → auditlog, filter *exports*): wie, wanneer
en van welk IP. Zo zie je of iemand je hele indeling ophaalde.

Na een import staat het dashboard op de pagina waar de tegels kwamen.

Elke import komt in **versies**: daar zet je het dashboard terug naar hoe het ervoor was.
