# ClusterForge en het dashboard

ClusterForge en het dashboard werken op drie manieren samen. Je kan ze los of samen gebruiken.

| | Wat | Waar je het instelt |
|---|---|---|
| A | **Apps als tegels**: ClusterForge herkent de apps op je nodes, het dashboard maakt er tegels van (elke minuut) | API-beheer, API van soort *ClusterForge* |
| B | **Clusters en nodes**: een tegel per HA-cluster en per node, met status, updates en incidenten (beheer, elke 5 minuten) | mini dashboard van de ClusterForge-tegel → beheer |
| C | **Het dashboard zelf als cluster** in ClusterForge (template `homepage`): bijwerken via ClusterForge | ClusterForge → het homepage-cluster |

Alles leest via de alleen-lezen dashboard-API van ClusterForge. Het dashboard verandert niets in ClusterForge.

---

## Het token

ClusterForge → **Instellingen → Dashboard-API (homepage) → Token maken**, als beheerder. Niets aangevinkt = alle
clusters, ook nieuwe. Je krijgt een token `cfa_…`.

Adres: dat van ClusterForge zonder `/api`, bv. `http://192.168.40.153:8080` (op IP: de tegels checken op IP, zie
handleiding). Zet bij `link` het adres waarmee je ClusterForge in de browser opent (bv.
`https://clusterforge.example.com`); dan linken de namen in het dashboard daarheen.

---

## A. Apps als tegels

1. **API-beheer → nieuw → ClusterForge**: adres en token, *Bewaren*. Of op een leeg dashboard (na installatie of
   fabrieksreset) stap 1 *Haal alles uit ClusterForge*.
2. Elke minuut haalt de worker de indeling (`/api/dashboard/v2/homepage/layout`, met ETag: veranderde er niets, dan
   kost dat niets) en maakt, wijzigt of verwijdert de tegels met `managed_by: clusterforge`. Je eigen tegels blijven.
3. Bijsturen (verbergen, hernoemen, groep, icoon, velden) doe je in **ClusterForge → Homepage-apps**. Eén tegel
   verbergen kan ook in het dashboard: mini dashboard → *verbergen*. Terughalen in API-beheer.

Een app die uit ClusterForge verdwijnt en niet meer antwoordt, gaat met een gepauzeerde check naar de ingeklapte groep
*Archief (weg in ClusterForge)*: telt niet als down, en Tegels opruimen toont hem. Komt hij terug in ClusterForge, dan
staat hij weer in zijn groep.

Het dashboard zet zelf recht wat ClusterForge dubbel of vreemd geeft (twee tegels voor dezelfde app via NPM en
Docker, een naam als "302 Found", ...). `"sync": false` in de API zet het automatisch aanmaken uit.

---

## B. Clusters en nodes (beheer)

1. Maak een tegel van soort *ClusterForge* zonder `cluster` (de overzichtstegel).
2. Mini dashboard van die tegel → **dashboard laten beheren door ClusterForge** → *aanzetten met deze tegel*. Kies
   eventueel een pagina; standaard een eigen pagina "ClusterForge".
3. Elke 5 minuten (de worker) staat er per cluster een groep met een tegel voor het cluster en een tegel per node.
   Nodes zonder cluster staan in *Losse nodes*.

Wat de sync doet:

- **Nieuw** in ClusterForge komt erbij. **Hernoemd** of naar een ander cluster verhuisd wordt bijgewerkt. **Weg** in
  ClusterForge wordt weggehaald (de ronde is een versie, dus terug te zetten). Een groep blijft zolang er een eigen
  tegel in staat.
- Van een beheerde tegel neemt ClusterForge alleen naam, link, omschrijving en groep. Icoon, plaats, check en notities
  blijven van jou. Alleen tegels met `cf_beheer` in de instellingen zijn van ClusterForge.
- **Tags**: elke beheerde tegel krijgt `clusterforge`, de slug van zijn cluster en de omgeving van dat cluster
  (`prod`, `test`, ...; een losse node alleen `clusterforge`), plus de rol van een node (`primary`, `replica`, ...; na een failover verhuist die mee), `herstart` als een node een herstart nodig heeft en `updates` als er security-updates wachten (weg zodra dat niet meer zo is), en de tags die een node in ClusterForge zelf heeft, dus `#clusterforge` of `#databasecluster` in het zoekveld toont ze. Eigen tags blijven; verhuist een
  node naar een ander cluster, dan wisselt alleen de cluster-tag.
- **Meteen via ntfy**: kies *storingen van een cluster* of *clusters en nodes*, dan zijn die beheerde tegels kritiek
  voor ntfy (zie [Meldingen](meldingen.md#ntfy)): een storing komt meteen, niet pas in de samenvatting. Terug op
  *niets* haalt alleen weg wat het beheer zette; een tegel die je zelf kritiek noemde, blijft dat.
- **Veiligheidsrem**: zou één ronde meer dan de helft van de beheerde tegels weghalen, en meer dan 3 (token ingetrokken
  of beperkt?), dan doet de worker niets en krijg je een melding. Het beheer en de melding noemen de tegels die
  zouden weggaan. Klopt het toch: *nu synchroniseren*.
- Elke ronde met wijzigingen is een **versie** (Versies), dus terug te zetten.
- **Lukt de sync een uur niet**, dan staat dat in **! Aandacht** met de laatste fout en wanneer het laatst lukte. De
  tegels blijven intussen zoals ze waren. Het venster van het beheer toont het ook.
- **Onderhoud**: staat een node in ClusterForge in onderhoud, dan staat zijn tegel ook in onderhoud (geen alarm, oranje
  op de statuspagina), telkens een uur verder zolang het duurt. Stopt het in ClusterForge, dan stopt het op de tegel.
  Zette je zelf onderhoud op die tegel (of veranderde je het), dan blijft dat van jou.
- **Nodes met beveiligingsupdates of een herstart nodig** staan in **! Aandacht**, één punt per cluster. Nodes in
  onderhoud tellen niet mee.
- **Failover**: gaat de VIP van een cluster naar een andere node, dan krijg je een oranje melding ("failover naar
  db2", met de vorige node) en staat het op de tijdlijn. Een VIP die even geen node heeft, is geen failover: dat toont
  de clustertegel zelf in het rood. Het mini dashboard van de clustertegel toont de laatste 10 failovers (wanneer, de
  VIP, van welke naar welke node). Wisselt de VIP van een cluster 3 keer of meer in 24 uur, dan staat dat ook in
  Aandacht: dan klopt er meestal iets niet met keepalived of het netwerk tussen de nodes.
- **Beveiliging verhoogd of kritiek**: staat het beveiligingsoverzicht (SOC) van ClusterForge op *verhoogd* of
  *kritiek*, dan staat dat in **! Aandacht** met de reden. *Waakzaam* niet. Een token voor enkele clusters ziet het SOC
  niet; dan komt er ook niets. Verandert het niveau (omhoog of terug), dan krijg je ook een melding; bij *kritiek*, en
  als het weer zakt uit *kritiek*, ook op je gsm.
- **Nodes zonder bescherming**: meldt het SOC nodes zonder CrowdSec of firewall, dan staat dat in **! Aandacht**, met
  hoeveel er beschermd zijn.
- **Open incidenten**: heeft een cluster een open incident van niveau *hoog* of *kritiek*, dan staat dat in rood in
  **! Aandacht**, met het aantal. Een klik opent de clustertegel. Incidenten van niveau *laag* toont alleen de tegel.
- **Nodes van een cluster**: het mini dashboard van de clustertegel toont ook een tabel met de nodes van dat cluster
  (online, status, rol, updates, herstart), met een link naar de node in ClusterForge.

### Alles wat ClusterForge in ! Aandacht zet

Op een rij (ronde 20). Alles komt uit de laatste sync van het beheer: Aandacht stuurt zelf geen extra vragen naar
ClusterForge. Loopt de sync mis, dan staat alleen dat erin, geen oude gegevens.

| Punt | Sleutel | Wanneer | Kleur | Een klik opent |
|------|---------|---------|-------|----------------|
| Sync lukt niet | `cf-sync` | de sync van de beheerde tegels lukt al een uur niet | oranje | de ClusterForge-tegel |
| Updates en herstart | `cf-nodes` | nodes van een cluster met beveiligingsupdates of *reboot nodig* (niet in onderhoud) | oranje | de clustertegel |
| VIP blijft wisselen | `cf-flap` | 3 failovers of meer van één cluster in 24 uur | oranje | de clustertegel |
| Beveiliging | `cf-soc` | het SOC staat op *verhoogd* (oranje) of *kritiek* (rood) | oranje of rood | de ClusterForge-tegel |
| Onbeschermde nodes | `cf-unprotected` | het SOC meldt nodes zonder CrowdSec of firewall | oranje | de ClusterForge-tegel |
| Open incidenten | `cf-incident` | een cluster met een open incident van niveau *hoog* of *kritiek* | rood | de clustertegel |

Elk punt kun je in Aandacht *negeren*; verandert het (een ander aantal, een ander niveau), dan komt het terug.

Een tegel per cluster of per node kan ook met de hand: soort *ClusterForge* met `cluster` = slug, naam of id, of
`node` = id of hostname. De check wordt rood als het cluster niet gezond is of de node offline (nooit in onderhoud).
`soc` = true toont het beveiligingsoverzicht.

Kent je ClusterForge `/api/dashboard/v1/nodes` nog niet, dan komen er alleen groepen en clustertegels. Werk
ClusterForge bij, dan komen de nodetegels er vanzelf bij.

---

## C. Het dashboard als cluster in ClusterForge

Draait het dashboard als cluster (template `homepage`), dan:

- **Nooit** `bootstrap.sh`, `install.sh` of `homepage-terugzetten` op een node. Die stoppen meteen en veranderen niets.
- **Bijwerken**: ClusterForge → het homepage-cluster → **Specificatie** → **Wijzigen…** → **Versie van de homepage**
  (een branch, tag of commit) → **Toepassen**. ClusterForge bouwt elke node en zet de database één keer bij.
- Daarna op elke node, de node met de VIP als laatste: `systemctl restart cf-homepage-api cf-homepage-worker`.
- Nakijken: geen rode melding *Nieuwe versie gebouwd, maar de API draait nog de oude* onder **!**, en `Ctrl+K` →
  "wat is er nieuw" toont de nieuwe nummers.
- **Terugzetten**: dezelfde plaats, de vorige versie, toepassen en herstarten. Databasemigraties gaan niet vanzelf
  terug; zie de [draaiboeken](handleiding.md#draaiboeken).
- **Eén secret.key voor alle nodes**: de nodes delen één database, en daarin staan het client secret van Authentik en
  de API-sleutels versleuteld met `secret.key`. Elke node meldt bij het opstarten van de API een vingerafdruk van zijn
  sleutel (nooit de sleutel zelf) en of hij het client secret kan lezen. ⚿ → authentik → *Authentik nu testen* toont
  die nodes; heeft een node een andere sleutel, dan staat dat rood in **!** Aandacht. Zet dan op elke node dezelfde
  `secret.key` (via ClusterForge) en herstart de API daar.
- **Elke node dezelfde versie**: de API van elke node meldt zich ook elk uur, met een vingerafdruk van de inhoud van
  zijn code. **Gezondheid → homepage zelf** toont de nodes (code, gestart, secret.key, client secret, laatst gemeld).
  Werd een node na een update niet herstart, of draait hij andere code, dan staat dat oranje in **!** Aandacht. Het
  diagnosebestand bevat dezelfde tabel. De tabel toont ook wanneer de worker van elke node zich laatst meldde, en een
  node die weg is uit het cluster haal je eruit met *vergeet*. Het auditlog onthoudt per regel welke node het verzoek
  afhandelde, en een mislukte login via Authentik noemt de node. Een node toevoegen: zie de
  [draaiboeken](handleiding.md#draaiboeken).
- **Klok, schijf en VIP per node**: de tabel *nodes* toont ook hoeveel de klok van elke node afwijkt van die van de
  database, de vrije schijf en de load (van de worker, elke minuut), en welke node nu de VIP heeft (uit de sync van
  ClusterForge). Wijkt een klok meer dan 30 seconden af, dan staat dat oranje in **!** Aandacht en zegt het
  loginscherm bij een geweigerde 2FA-code dat het aan de klok kan liggen; minder dan 10 % of 2 GB vrij staat rood.
  **Klok rechtzetten** op die node (als root): `timedatectl` (staat er *System clock synchronized: no*?), dan
  `apt install systemd-timesyncd` of `apt install chrony`, en `timedatectl set-ntp true`. In een LXC-container volgt
  de klok de Proxmox-host: zet NTP dan daar aan (`chronyc tracking` op de host). Binnen het uur toont de tabel de
  nieuwe waarde (of meteen na `systemctl restart cf-homepage-api`).
- **Niet meer binnen**: als root op een node `bash <map van de homepage>/deploy/beheer.sh 2fa-reset`, `… wachtwoord`
  of `… herstel <code>`. Zie ook [Authentik](authentik.md#jezelf-buitengesloten).

---

## Problemen

- **Eerst**: API-beheer → de API van soort ClusterForge → *test verbinding*, of mini dashboard van de
  ClusterForge-tegel → beheer → *token testen*. Dat zegt welke clusters het token
  ziet en of `/nodes` werkt, zonder iets te veranderen.
- **"401" of "fout token"** in het beheer of op de tegel: het token is ingetrokken of verlopen. Maak een nieuw en
  plak het in API-beheer bij de ClusterForge-API.
- **Geen nodetegels**: ClusterForge geeft `/nodes` nog niet (zie hierboven), of het token ziet die clusters niet.
- **Alles verdween niet, maar er kwam een melding "zouden weg moeten"**: de veiligheidsrem. Kijk het token na; klopt
  het, kies *nu synchroniseren*.
- **"ConnectError"**: het dashboard bereikt ClusterForge niet. Kijk het adres na (op IP) en de firewall (OPNsense)
  tussen het dashboard en ClusterForge.
