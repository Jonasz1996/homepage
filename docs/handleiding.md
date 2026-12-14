# homepage: handleiding (Nederlands)

De volledige handleiding van het homelab-dashboard: elke functie, installeren, bijwerken en de draaiboeken.
Kort overzicht en snelle start: [README](../README.md) (English) of [README.nl.md](../README.nl.md).

## Inhoud

- [Functies](#functies)
    - [Aanmelden en indeling](#aanmelden-en-indeling)
    - [Monitoring](#monitoring)
    - [Integraties](#integraties)
    - [SSH-terminal](#ssh-terminal)
    - [Logs](#logs)
    - [Checks en meldingen](#checks-en-meldingen)
    - [Beheer](#beheer)
    - [Back-ups en capaciteit](#back-ups-en-capaciteit)
    - [Tijdlijn, weekrapport en updates](#tijdlijn-weekrapport-en-updates)
    - [Internet, Wake-on-LAN, stroom en de rest](#internet-wake-on-lan-stroom-en-de-rest)
- [Uptime Kuma vervangen](#uptime-kuma-vervangen)
- [Installeren in een Proxmox-container](#installeren-in-een-proxmox-container)
  - [Noodplan instellen](#noodplan-instellen)
- [Bijwerken](#bijwerken)
- [Draaiboeken](#draaiboeken)
- [Opbouw](#opbouw)
- [Ontwikkelen](#ontwikkelen)

## Handleidingen

- [Authentik](authentik.md): inloggen met Authentik (OIDC), forward-auth via NPM, groepen, en wat als je jezelf buitensluit
- [Meldingen](meldingen.md): het meldingencentrum, web push, ntfy, minder meldingen en wat waar terechtkomt
- [Beveiliging](beveiliging.md): de security-plugins (blootstelling WAN, ...), hun sleutels, verbruik en de firewall-hosts
- [Checks](checks.md): welke check je kiest, HTTP, TCP met TLS, certificaten, wanneer down, push-checks en Uptime Kuma vervangen
- [Integraties](integraties.md): per soort tegel (Proxmox, NPM, Authentik, ClusterForge, agenda, ...) de instellingen en sleutels
- [Openbare adressen](api.md): wat zonder login bereikbaar is (push, hooks, healthz, badges, statuspagina) en hoe het begrensd is
- [Importeren en exporteren](importeren.md): homepage.dev, Uptime Kuma, Dashy, Homarr, Glance, Homer, de voorvertoning, de grenzen en één pagina exporteren
- [Overstappen van Uptime Kuma](overstap-kuma.md): exporteren, importeren en de push-adressen vervangen
- [Back-ups](backups.md): is elke VM en CT gedekt, lukken de back-ups, een tweede PBS, de hersteltest, en het dashboard zelf
- [Statuspagina](statuspagina.md): de openbare pagina op /status, badges, de feed en wat er nooit op komt
- [ClusterForge](clusterforge.md): apps als tegels, clusters en nodes (beheer), en het dashboard zelf als cluster bijwerken
- [Installeren in een Proxmox-container](#installeren-in-een-proxmox-container) en [bijwerken](#bijwerken) (op de ClusterForge-cluster: via ClusterForge, niet met bootstrap)
- [Noodplan instellen](#noodplan-instellen) en [draaiboeken](#draaiboeken)
- [Uptime Kuma vervangen](#uptime-kuma-vervangen): push-checks, badges en de openbare statuspagina
- [BACKLOG.md](../BACKLOG.md): wat er gepland is en wat al klaar is
- In het dashboard: *Wat is er nieuw* (na elke update) en ! → *diagnose* bij een probleem

## Functies

### Aanmelden en indeling

Fase 1 en 2 van het [stappenplan](https://claude.ai/code/artifact/fe2b226c-d5ef-4cef-9b02-6047fcc63504):

- inloggen met wachtwoord en verplichte 2FA (TOTP), eerste account via een eenmalige setup-code. Bevestigen (een
  actie, de terminal, een geheim wijzigen) gebeurt met je 2FA-code, nooit met je wachtwoord. Zonder login (hieronder)
  vraagt het geen code, behalve van buitenaf met een echte login voor terminal, updates, acties, downloads, Authentik
  en je wachtwoord (zie daar)
- **zonder login** ⚿ → *van buitenaf* → **Aanmelden** kiest *altijd met 2FA*, *thuis zonder* (de standaard sinds
  nr 54: thuis geen login en geen 2FA-code, van buitenaf wel) of *overal zonder* (de standaard van nr 43 tot 54). Met
  *thuis zonder* en inloggen via Authentik aan stuurt het loginscherm je van buitenaf meteen naar Authentik; je eigen
  wachtwoord en 2FA blijven werken (link onder de knop, of `/?lokaal`), en dat geeft een melding. Niet na een fout
  van Authentik of na afmelden, en niet als Authentik niet antwoordt: dan toont het loginscherm meteen je eigen login. Thuis zonder login koppel je je Authentik-account via `/?aanmelden=1` (eerst echt
  aanmelden). Zonder
  login ben je het eerste account, zodra dat 2FA heeft; er is geen sessie en geen cookie. Wat blijft:
  - van buitenaf gaan terminal, updates, acties en downloads zonder echte login nooit, ook niet als ze op *altijd*
    staan, en ze gaan dan ook niet aan; Authentik instellen, koppelen of ontkoppelen en je wachtwoord wijzigen
    evenmin. Met een echte login vragen die van buitenaf nog altijd een verse 2FA-code, zoals met aanmelden aan (een
    gestolen cookie volstaat niet);
  - het werkt alleen op een IP-adres, `localhost` of een naam waarop al eens iemand met login binnenkwam (de laatste
    20). Op een nieuwe naam meld je je één keer aan. Zo kan een website die je thuis opent het dashboard niet via
    DNS-rebinding bedienen;
  - alleen voor de frontend zelf (header `X-Requested-With`, of `Sec-Fetch-Site` same-origin, die een browser alleen
    over https of naar localhost stuurt), niet vanaf het dashboard zelf (127.0.0.1 of een eigen adres, ook via NPM),
    en niet met een vervalste header van Cloudflare. Een check of API in het dashboard kan `X-Requested-With` en
    `Sec-Fetch-*` niet meesturen (geweigerd bij opslaan, weggelaten bij versturen): anders doet een check die naar het
    dashboard wijst, zich voor als jouw browser;
  - losser zetten kan alleen thuis, strenger overal (van buitenaf bv. terug naar *altijd met 2FA*). Elke wijziging
    komt in de meldingen en de auditlog; in de auditlog staat wat zonder cookie gebeurde (dus zonder login) met
    `zonder_login`, en een functie die zonder login aangaat, meldt "Iemand zonder login".
    hw → beveiliging waarschuwt zolang het overal uit staat
- **bekende toestellen**: een toestel waarop je al met 2FA inlogde, krijgt een cookie (`hp_device`, een jaar geldig,
  bij elke login vernieuwd). Daar geldt de limiet van 30 foute pogingen per gebruikersnaam niet, die iedereen kan
  vullen, maar wel die per IP (5), per toestel (5) en op 2FA-codes (5). Zit de gebruikersnaam op slot, dan moeten
  alleen nieuwe toestellen wachten, en krijg je één melding "Inloggen dicht voor nieuwe toestellen". Een
  privévenster, een andere browser, gewiste cookies of de iPhone-app op je beginscherm (tot die één keer inlogde)
  tellen als nieuw. Je wachtwoord wijzigen of `secret.key` vervangen maakt alle andere toestellen weer onbekend;
  afmelden niet. Een herstart van `homepage-api` wist alle slots (de tellers staan in het geheugen). Hoogstens 8
  wachtwoordcontroles wachten tegelijk, plus 4 voor bekende toestellen; daarboven antwoordt het dashboard "Even te
  druk, probeer zo opnieuw"
- pagina's, groepen en services, aanpasbaar in een edit mode met slepen
- import van je homepage.dev `services.yaml` of `bookmarks.yaml` (widget-wachtwoorden en API-sleutels worden versleuteld bewaard) of van
  een back-up van Uptime Kuma (monitors worden tegels met checks), de `conf.yml` van Dashy, een bord van Homarr, de `glance.yml` van Glance, de `config.yml` van Homer of de
  bladwijzers van je browser (HTML); hoogstens 2000 tegels per import
- export naar YAML (alles, één pagina of één tag), als `services.yaml` van homepage.dev of als `conf.yml` van Dashy, en een versiegeschiedenis van de layout waarmee je elke wijziging terugzet;
  *wat?* bij een versie toont wat er veranderde (tegels erbij, weg, hernoemd, verplaatst, URL, check, tags), en de vraag
  bij terugzetten toont wat er t.o.v. nu verandert
- eigen meldingencentrum in de titelbalk (bv. login vanaf een nieuw IP). *Wis gelezen* laat meldingen staan die nog
  niet naar je gsm gestuurd zijn
- zoeken met `Ctrl+K` of `/`, Enter opent het eerste resultaat. Begin je met `?` (`?proxmox backup`), dan zoekt
  Enter op het web, met de zoekmachine uit Instellingen → Weergave (DuckDuckGo, Google, Startpage of je eigen SearXNG).
  Met `#media` vind je de tegels met die **tag** (meer tags: allemaal; `#media plex` zoekt ook op tekst); alleen `#`
  toont alle tags met hun aantal, en een tag in de details aanklikken zoekt erop. Bij precies één `#tag` zet je al
  die tegels in één keer in onderhoud, hernoem of verwijder je de tag bij allemaal, of exporteer je alleen die tegels.
  `-#test` sluit een tag uit (`#media -#test`), `is:down`, `is:onderhoud`, `is:pauze` en `is:zondercheck` zoeken op de
  stand, en `help` toont alle zoektips. Een tag met een spatie typ je met _ (`#media_server`)
- **tags** op tegels (in het formulier, met komma's): ze komen mee bij dupliceren, export, import (ook uit Uptime Kuma
  en Dashy) en in de versies. Tegels van ClusterForge krijgen `clusterforge`, de slug en de omgeving van hun cluster en
  (nodes) hun rol. Tags blijven
  binnen: niet op de statuspagina, de badges of de feed; een kijker ziet ze alleen op zijn eigen pagina's
- dagelijkse back-up van de database, zonder de logregels (`/var/backups/homepage`, de 5 nieuwste blijven)

**Titelbalk en menu's.** Bovenaan staan **!** Aandacht (alles wat nu mis is; het enige getal dat telt), **◉**
Meldingen (gebeurtenissen; de tijdlijn is het archief) en drie menu's. Op de gsm staan die drie achter **☰**. Elk
venster staat in `frontend/src/lib/windows.js`, met de oude korte naam die je in Ctrl+K nog kunt typen:

| Menu | Vensters (oude naam) |
| --- | --- |
| Infrastructuur | Gezondheid (`hw`), Capaciteit (`df`), Netwerk (`net`), Cronjobs (`cron`), Logs (`logs`), Tijdlijn (`history`), Noodplan |
| Beheer | Terminal (`>_`), Updates (`apt`), Gepland onderhoud, Configuratiewijzigingen (`diff`), Hersteltest, Dashboard bewerken (`✎`) |
| Instellingen | Beveiliging (`⚿`), API-beheer (`api`), Webhooks, Meldingen op je gsm, Instellingen-checklist, Effecten, Wat is er nieuw, Uitloggen |

- de terugknop van je gsm (of de browser) sluit het bovenste venster of menu, niet de app; `/?open=<naam>` opent
  een venster rechtstreeks (zo werken de snelkoppelingen van de app en de pushberichten)
- bevestigen en een getal invullen gebeurt in eigen vensters, niet met de vensters van de browser (die doen in een
  Android-WebView vaak niets)
- het hoofdscherm ververst via `/api/overzicht` (elke 30 s, met per deel een eigen termijn; de tegels in een eigen
  verzoek, zodat een integratie die niet antwoordt de status en de meldingen niet ophoudt). Valt de
  verbinding weg, dan zegt een balk sinds wanneer en hoe oud wat je ziet is, met *opnieuw proberen*; naast de datum
  staat wanneer het laatst bijgewerkt is
- een tabblad en een dichtgeklapte groep krijgen een rood bolletje met het aantal tegels dat down is (oranje bij
  twijfel, een check die niet meer loopt of Zabbix rood); *x down* bovenaan en **alleen problemen** tonen enkel die
  tegels, van alle pagina's. Groepen dichtklappen onthoudt elk toestel apart
- **Effecten** (Instellingen of Ctrl+K) zet alles uit wat beweegt: de achtergrond, de draaiende randen, de blur, de
  glans op de titel en de scanlijnen. Standaard uit op een touchscreen en bij "minder beweging" in je systeem

### Monitoring


- checks per service: HTTP(S), ping, TCP-poort (ook met TLS: LDAPS, SMTPS, IMAPS), DNS, push, Docker-container of de API van de tegel, met eigen
  interval (minstens 15 s); zie [Uptime Kuma vervangen](#uptime-kuma-vervangen)
- status, latency en een sparkline op elke tegel; samenvatting "x up · y down" bovenaan
- mini dashboard per service (▤ op de tegel): latency-grafiek met min/max, uptime-strook,
  verstoringen en de laatste checks, over 1 u, 24 u, 7 d, 30 d of 1 jaar
- melding in het meldingencentrum (en op je gsm) als een service down gaat (standaard na 3 mislukte checks) en weer
  terugkomt
- historiek: elke check 90 dagen, per uur opgeteld 400 dagen (genoeg voor de grafiek en de uptime over een jaar);
  met TimescaleDB gecomprimeerd na 7 dagen. Zonder TimescaleDB blijft alles even lang bewaard en ruimt het dashboard
  zelf op, maar wordt niets gecomprimeerd
- openbare statuspagina op `/status` (standaard uit): de tegels die je kiest, onder een eigen naam en in secties, met
  uptime, de storingen van de week met een korte uitleg, badges (status, uptime, ping en certificaat, met een eigen
  label en periode, zoals Uptime Kuma) en een Atom-feed; nooit adressen of foutmeldingen,
  en standaard niet in zoekmachines. Zie [docs/statuspagina.md](statuspagina.md)
- meldingen in het meldingencentrum, met web push op je gsm en een dagelijkse samenvatting via ntfy, en nachtrust
  (dan alleen rood meteen). Zie [docs/meldingen.md](meldingen.md)
- API-tokens (alleen lezen) voor een browserextensie of script, zonder Authentik: zie
  [docs/authentik.md](authentik.md); wat een token mag lezen, met voorbeelden voor een script en een extensie, staat in [docs/api.md](api.md)
- toegankelijk met toetsenbord en schermlezer: pijltjes in Ctrl+K, *naar de inhoud* bij de eerste Tab, de stand van
  een tegel ook als tekst, en storingen worden voorgelezen

### Integraties

Type van de service kiezen onder **bewerken → Integratie en API**.

| Type | Op de tegel | In het mini dashboard |
| --- | --- | --- |
| `proxmox` | VM's en containers aan, CPU, RAM, offline nodes | nodes, opslag, alle VM's/CT's met start, afsluiten, herstart, forceer stop |
| `proxmoxbackupserver` | opslag, mislukte taken, oudste back-up, verify-fouten | datastores met verwachte "vol"-datum, laatste back-up en verify per VM/CT, mislukte taken |
| `adguard` | verzoeken, % geblokkeerd, latency, bescherming | top geblokkeerde domeinen en clients, bescherming aan/uit |
| `npm` | aantal hosts, eerstvolgende vervaldatum certificaat | certificaten, proxy hosts, **import van proxy hosts als tegels** |
| `portainer` | omgevingen, draaiende en gestopte containers | containers per omgeving met start, stop, herstart |
| `json` / `customapi` | zelfgekozen velden uit een JSON-API | dezelfde velden plus het ruwe antwoord |

Acties (VM herstarten, AdGuard uitzetten, ...) vragen je 2FA-code als je langer dan 15 minuten
niet bevestigd hebt, en komen in de audit-log en het meldingencentrum. Widgets uit je homepage.dev-import
gebruiken dezelfde namen (`url`, `username`, `password`) en werken meteen zodra de geheimen kloppen.

**Twee tokens voor Proxmox VE** (aanbevolen, op een node): een alleen-lezen token voor monitoring, capaciteit, de
kaart en de cluster, en een apart token voor wat iets verandert (aan/uit, snapshots, updates, de hersteltest). Lekt
het leestoken, dan kan niemand iets uitzetten. Het dashboard kiest per verzoek het juiste:

```bash
# alleen lezen
pveum user add homepage@pve
pveum aclmod / -user homepage@pve -role PVEAuditor
pveum user token add homepage@pve dashboard --privsep 0
# acties
pveum user add homepage-acties@pve
pveum role add HomepageActies -privs "VM.Audit VM.PowerMgmt VM.Snapshot VM.Snapshot.Rollback VM.Allocate VM.Config.Disk VM.Config.Network VM.Config.Options Sys.Audit Sys.Modify Datastore.Audit Datastore.AllocateSpace"
pveum aclmod /vms -user homepage-acties@pve -role HomepageActies
pveum aclmod /nodes -user homepage-acties@pve -role HomepageActies
pveum aclmod /storage -user homepage-acties@pve -role HomepageActies
pveum user token add homepage-acties@pve acties --privsep 0
```

Bij de Proxmox-API (of -tegel): `username` = `homepage@pve!dashboard` en `password` = het geheim van dat token;
`action_username` = `homepage-acties@pve!acties` en `action_password` = het geheim van het tweede. `Sys.Modify` is
er voor de lijst met updates (Proxmox vraagt dat recht om ze te lezen), `VM.Allocate`, `VM.Config.*` en
`Datastore.AllocateSpace` alleen voor de hersteltest. **hw → beveiliging** kijkt na of het leestoken echt niets
kan veranderen.

Eén token voor alles werkt ook nog (zonder `action_username`), maar dat token heeft dan schrijfrechten:

```bash
pveum user add homepage@pve
pveum aclmod / -user homepage@pve -role PVEAuditor
pveum role add HomepagePower -privs VM.PowerMgmt,VM.Snapshot,VM.Snapshot.Rollback && pveum aclmod /vms -user homepage@pve -role HomepagePower
pveum user token add homepage@pve dashboard --privsep 0
```
Voor PBS (alleen lezen):

```bash
proxmox-backup-manager user create homepage@pbs
proxmox-backup-manager user generate-token homepage@pbs dashboard
proxmox-backup-manager acl update / Audit --auth-id homepage@pbs
proxmox-backup-manager acl update / Audit --auth-id 'homepage@pbs!dashboard'
```

**Nieuwe service in één keer** (Beheer → **Nieuwe service**): één formulier maakt de proxy host in NPM (met het
wildcardcertificaat of een eigen Let's Encrypt-certificaat), het record in Cloudflare (of een regel in de tunnel), de
naam in AdGuard, een tegel met check en Zabbix, en zet de CT/VM in een back-upjob van PBS. Eerst een proef die zegt
wat er zou gebeuren en wat ontbreekt; uitvoeren vraagt je 2FA. Stopt het halverwege, dan haalt **ongedaan maken**
weg wat de run al maakte. Het tabblad **opruimen** (of **opruimen…** bij een tegel op `<naam>.example.com`) doet het
omgekeerde: DNS eerst, de tegel als laatste, en alleen records en rewrites die naar NPM wijzen of van dit dashboard
komen. Moet je na een run nog iets zelf doen (bv. de hostname in `config.yml` van een lokaal beheerde tunnel), dan
zegt het venster dat in plaats van "werkt". Dit stel je één keer in:

1. **NPM, een tweede gebruiker om te schrijven.** NPM → Users → Add User: naam `dashboard-acties`, **een echt
   e-mailadres dat je leest** (Let's Encrypt registreert dat adres voor elk certificaat dat het dashboard vraagt; NPM
   weigert Let's Encrypt zonder), **geen** Administrator. Rechten: Item Visibility **All Items**, Proxy Hosts
   **Manage**, Certificates **Manage** (View volstaat als je nooit een Let's Encrypt-certificaat per naam wilt),
   Access Lists **View**, Redirection Hosts en 404 Hosts **View**. Geef een wachtwoord. In API-beheer → de NPM-API:
   `action_username` = dat e-mailadres, `action_password` = het wachtwoord. De huidige leesgebruiker blijft
   `username`/`password`; geef die ook Item Visibility **All Items** (anders mist hw → routes de nieuwe hosts; de
   proef waarschuwt).
2. **Cloudflare, een DNS-token.** My Profile → API Tokens → Create Token → Custom token `homepage-dns`: Zone → Zone →
   **Read**, Zone → DNS → **Edit**, Zone Resources: Include → Specific zone → `example.com`. Gaan de namen via een
   Cloudflare Tunnel (de proef zegt dan "CNAME → ….cfargotunnel.com"), dan ook Account → Cloudflare Tunnel → **Edit**
   (dat geldt voor elke tunnel van het account). Is je publieke IP thuis vast, zet dan Client IP Address Filtering op
   dat IP. In API-beheer: nieuwe API, soort **Cloudflare DNS**, config `zone = example.com` (plus `account = <32
   tekens>` voor de tunnel), geheim `token`. Het adres maakt niet uit: dit token gaat alleen naar
   `api.cloudflare.com`. Het token van `cloudflared` blijft alleen-lezen.
3. **Proxmox, alleen voor de back-up.** Twee manieren; de proef zegt welke een job nodig heeft.
   - **Aanbevolen: een pool.** Laat de back-upjob naar PBS op een pool selecteren (Datacenter → Backup → Selection
     mode "Pool based", bv. pool `backup`). Dan:
     ```bash
     pveum role add HomepagePool -privs "Pool.Allocate"
     pveum aclmod /pool/backup -user homepage-acties@pve -role HomepagePool
     ```
     `VM.Allocate` op `/vms` zit al in `HomepageActies` hierboven. Zo kan het actietoken gasten aan die pool
     toevoegen en eruit halen, en die pool wijzigen of verwijderen. Rechten die op die pool staan, gelden dan ook
     voor de nieuwe gast.
   - **Een job met een lijst VMID's:**
     ```bash
     pveum role add HomepageBackupJob -privs "Sys.Modify"
     pveum aclmod / -user homepage-acties@pve -role HomepageBackupJob -propagate 0
     pveum role add HomepageBackupOpslag -privs "Datastore.Allocate"
     pveum aclmod /storage/pbs-pi -user homepage-acties@pve -role HomepageBackupOpslag
     ```
     (`pbs-pi` = de opslag van die job.) Proxmox vraagt precies deze rechten om een back-upjob te wijzigen. Eerlijk
     gezegd: **`Sys.Modify` op `/`** laat het token ook andere instellingen van de cluster wijzigen die Proxmox op `/`
     nakijkt (opties van het datacenter, de firewall van de cluster, de andere back-upjobs); `-propagate 0` houdt het
     alleen weg van de paden onder `/`. **`Datastore.Allocate` op `/storage/pbs-pi`** laat het token die opslag
     wijzigen of verwijderen (server, datastore, login) en elke back-up erop verwijderen via Proxmox. Is dat te veel,
     neem dan de pool.
   - Jobs met een `dumpdir` kan alleen root@pam wijzigen; die slaat het dashboard over. Zonder deze rechten slaat het
     de stap over en zegt het welk recht ontbreekt; de service wordt wel gemaakt.
4. **AdGuard, PBS en Zabbix**: niets nieuws.
5. **Certificaten**: heeft NPM nog geen wildcard `*.example.com`, maak die dan één keer zelf in NPM met de
   DNS-challenge (Cloudflare); het dashboard geeft zijn token niet aan NPM.
6. **"Alleen thuis"**: een toegangslijst in NPM (bv. "LAN") met `allow 192.168.0.0/16` (plus het bereik van de VPN) en
   verder niets, satisfy all. Ze moet ook het dashboard toelaten (het IP van de container, bv. 192.168.50.156), anders
   kleurt de check van de tegel rood. Gaat `*.example.com` via de tunnel naar NPM, dan kan "alleen thuis" niet: elke
   naam is dan publiek, en een toegangslijst helpt niet (dat verkeer komt van `cloudflared` op je LAN). Is dat niet na
   te gaan (een lokaal beheerde tunnel, of een vangregel naar een naam die het dashboard niet kent), dan rekent het op
   het ergste; zet de Docker-naam van NPM bij `npm_names` (API-beheer, NPM). Een toegangslijst is niet nodig als alle
   namen via de tunnel gaan zonder wildcard; wijst er één (of `*.example.com`) naar je thuis-IP, dan wel.
7. **Van buitenaf**: niets; het volgt ⚿ → van buitenaf → acties.
8. **Echt uitvoeren**: staat standaard uit, ook na een update van een bestaande installatie. Tot dan werkt alleen de
   proef (maken, opruimen en ongedaan maken weigeren, ! → instellingen zegt "alleen als proef"). Klopt een proef op
   je echte systemen, zet dan bovenaan in het venster **echt uitvoeren** aan; dat vraagt je 2FA-code, kan niet van
   buitenaf en staat in het auditlog. Uitzetten vraagt geen code (van buitenaf kan ook dat niet).

### SSH-terminal

Knop `>_` in de titelbalk.

- hosts beheren (naam, IP, poort, gebruiker, sleutel of wachtwoord), tabbladen met meerdere sessies tegelijk
- sleutels maken (ed25519) of een bestaande plakken; de private sleutel staat versleuteld in de database
  en komt nooit in de browser. Kopieer de publieke sleutel naar `~/.ssh/authorized_keys` op de host
- **vastzetten** (sleutels → vastzetten op het dashboard): zet `from="<IP van het dashboard>"` voor de sleutel in
  `authorized_keys` op elke host, zodat een gestolen sleutel alleen nog vanaf de dashboard-container werkt. Het IP
  is wat de host zelf als afzender ziet (`SSH_CLIENT`). Het oude bestand blijft als
  `~/.ssh/authorized_keys.homepage-bak`; kan het dashboard er daarna niet meer in, dan zet het dat meteen terug. Op
  een Proxmox-node is `authorized_keys` een link naar `/etc/pve/priv` en geldt het voor de hele cluster. Gebruik je
  een geïmporteerde sleutel ook vanaf je pc, zet hem dan niet vast. In `from=` komen alleen losse IP-adressen: wat
  de host als afzender ziet, wat andere hosts zagen en het eigen IP van de container. Geeft een host iets anders door,
  dan zet het dashboard niets vast. Een `from=` met een patroon, netwerk of naam toont het als *elk IP*: zet die
  sleutel opnieuw vast
- hostsleutel wordt bij de eerste verbinding getoond en pas na jouw bevestiging bewaard; verandert hij
  later, dan weigert de terminal te verbinden (bescherming tegen man-in-the-middle)
- een terminal openen vraagt je 2FA-code als je langer dan 15 minuten niet bevestigd hebt;
  na 30 minuten zonder typen wordt de sessie gesloten; openen en sluiten komen in de audit-log
- koppel een host aan een service, dan staat er een `>_`-knop in het mini dashboard van die service (en 📁 voor zijn
  bestanden)

### Logs

Knop `logs` in de titelbalk.

- eigen syslog-ontvanger op poort 514 (udp en tcp, service `homepage-syslog`), alleen van je eigen netwerken
- alle regels in PostgreSQL; met TimescaleDB gecomprimeerd na 1 dag en 30 dagen bewaard. Zit de schijf van de
  container boven 75%, dan gaan de oudste logregels eerder weg (de laatste 3 dagen blijven altijd). De dagelijkse
  back-up neemt de logregels niet mee
- logviewer: per machine, zoeken, filter op ernst, 1 u tot 30 dagen, histogram, live meekijken (nieuwe regels van
  het laatste uur; een regel die rsyslog langer vasthield, staat er na een nieuwe zoekopdracht bij). Een zoekopdracht
  stopt na 20 seconden (live meekijken en de lijst met machines na 5) en gebruikt maar één processorkern; is het te
  traag, kies dan een kortere periode of één machine
- valt de database even weg, dan houdt de ontvanger tot 50.000 regels in het geheugen en schrijft ze weg zodra ze
  terug is, ook bij een herstart (dan schrijft hij tot 10 seconden zijn wachtrij weg). Over tcp wacht de afzender
  (rsyslog houdt de regels dan zelf vast), over udp vallen de nieuwe regels weg (wat al in de wachtrij staat, blijft)
  en worden ze geteld. Raken er regels verloren of draait de ontvanger niet, dan staat dat in **!** en in hw →
  homepage zelf. Stopt de ontvanger terwijl de database weg is, dan bewaart hij het verlies in
  `/var/lib/homepage-syslog` tot de volgende start
- meldingsregels (regex, machine, ernst, max. één melding per x minuten) naar het meldingencentrum;
  standaard staat "alles vanaf crit" aan
- **machines toevoegen**: kies een SSH-host en het dashboard installeert en configureert rsyslog. Op een
  Proxmox-node kan dat meteen voor alle draaiende containers (via `pct`). Of plak het getoonde script zelf. rsyslog
  stuurt in RFC 5424 (tijd met jaar en tijdzone), zodat regels die het vasthield hun eigen tijd houden (tot een dag
  oud, als de ontvanger herstartte of zijn wachtrij vol zat; wijkt de klok van een machine meer dan een uur af, dan
  krijgt de regel de ontvangsttijd). Machines die vóór deze versie ingesteld werden, rol je daarvoor opnieuw uit

### Checks en meldingen


- **certificaten**: elke HTTPS-check leest de vervaldatum; op de tegel vanaf 21 dagen, melding 14 en 3 dagen vooraf
- **onderhoud**: per service (mini dashboard) of per groep (⏸ in bewerkmodus) voor x minuten. Geen meldingen,
  tegel oranje, telt niet mee voor de uptime, en geldt ook voor alles wat ervan afhangt
- **afhankelijkheden**: kies bij een service "hangt af van" (bv. de Proxmox-node). Valt de node uit, dan krijg je
  één melding "proxmox100 is down (23 services getroffen)" en tonen de andere tegels "down via proxmox100"
- **slimmere checks**: woord op de pagina (of juist niet), JSON-veld met verwachte waarde, DNS-check via een
  gekozen server (bv. AdGuard) met verwacht IP
- **nieuwe hosts in NPM**: elk half uur kijkt de worker of er proxy hosts bij zijn die nog geen tegel hebben

### Beheer


- **beveiliging** (⚿ in de titelbalk): alle apparaten waar je ingelogd bent, met IP, land (van Cloudflare),
  browser en laatst actief; één of alle andere afmelden (vraagt 2FA). Plus de auditlog met filter op soort, IP,
  gebruiker (klik op een IP of naam om erop te filteren) en datum (van, tot), een CSV-download met dezelfde filters,
  de node die het verzoek afhandelde (bij een cluster) en hoe lang het log bewaard blijft (standaard een jaar), en
  je wachtwoord wijzigen (vraagt je 2FA-code, meldt andere apparaten af en geeft een melding)
- **notities** per service in Markdown (mini dashboard → Notities): hoe herstellen, waar de config staat, ...
  Zoeken met `Ctrl+K` doorzoekt ook de notities
- **snelle acties** in de zoekbalk: typ bv. `herstart vaultwarden` of `start 101` en klik, zonder het mini
  dashboard te openen. Ook `logs`, `terminal`, `beveiliging`. Enter voert de eerste uit als er geen tegel past
- **Portainer**-integratie (type `portainer`, geheim `key` = API-sleutel): omgevingen, draaiende en gestopte
  containers, en containers starten, stoppen of herstarten. **Tegels uit Docker-labels** (Tegels opruimen → vanzelf):
  een container met `homepage.name` wordt een tegel, met `homepage.group`, `homepage.href`, `homepage.icon` en
  `homepage.description`, bv. in docker-compose:

  ```yaml
  labels:
    homepage.name: Jellyfin
    homepage.group: Media
    homepage.href: http://192.168.40.80:8096
  ```

### Back-ups en capaciteit

Stap voor stap: [docs/backups.md](backups.md).

- **back-ups (PBS)**: per VM/CT de laatste back-up en de verify-status. Oranje als de laatste back-up ouder is dan
  26 uur, rood bij een mislukte back-up of verify (of na 3 dagen niets). Elk half uur kijkt de worker en meldt nieuwe
  problemen één keer in het meldingencentrum
- **capaciteit** (knop `df` in de titelbalk): de worker bewaart elke 10 minuten CPU, RAM en schijf van alle nodes,
  VM's/CT's en opslag uit Proxmox (met TimescaleDB 180 dagen, gecomprimeerd na 7 dagen). Per opslag een trend over
  7 dagen en "vol over x dagen"; melding als iets binnen 14 dagen en nog eens binnen 3 dagen vol loopt. Na een grote
  opkuis telt alleen de trend van daarna
- **één node 's nachts uit** (onderaan het venster `df`, knop "voorstel berekenen"): per node of hij leeg kan als zijn
  VM's en CT's naar de andere nodes verhuizen, op basis van de piek-RAM van de laatste 7 dagen met 20% marge en 2 GB
  voor Proxmox zelf. Een gast met passthrough (PCI, USB, een apparaat in een CT) houdt een node aan; de Pi (ARM) en de
  HP's (x86) wisselen geen gasten uit. Je krijgt de `qm migrate`/`pct migrate`-commando's, de lokale schijven en bind
  mounts om op te letten, wat het bespaart (verbruik uit Home Assistant, anders geschat op 25 W) en een cronregel met
  `rtcwake` die de node 's avonds uitzet en de BIOS hem 's ochtends weer laat aanzetten. Alleen advies: het dashboard
  verhuist zelf niets

### Tijdlijn, weekrapport en updates


- **tijdlijn** (knop `history` in de titelbalk): storingen met hun duur, herstarts van nodes en het starten of stoppen
  van VM's/CT's (uit de uptime in Proxmox), gemaakte back-ups, geïnstalleerde updates, acties en wijzigingen aan het
  dashboard, per dag en met filter. Blijft een jaar staan, ook als je de meldingen wist. Het mini dashboard van een
  service toont zijn eigen laatste gebeurtenissen. Een herstarte node geeft één melding, met wat er daarna opkwam en
  wat niet
- **weekrapport** (`history` → weekrapport): uptime per service zonder onderhoud, traagste services, aantal en langste
  storing, gemaakte en gemiste back-ups, herstarts, updates en opslag die vol loopt. Elke maandag vanaf 8 uur komt de
  samenvatting van de vorige week in het meldingencentrum; klik erop voor het volledige rapport
- **updates** (knop `apt` in de titelbalk, met teller; `↑n` op de tegel): elke 6 uur of met "nu controleren".
  Proxmox-nodes en PBS via hun eigen API, andere machines via SSH (bij de host in de terminal: *updates opvolgen*,
  apt of apk). Op een Proxmox-node kan dat meteen voor alle draaiende containers (via `pct exec`). Portainer meldt
  welke containers een nieuwer image hebben (Portainer 2.20 of nieuwer). Beveiligingsupdates in het oranje.
  Containers krijgen hun teller op de tegel met dezelfde naam

  Rechten: Proxmox vraagt voor de lijst met updates `Sys.Modify` op `/nodes`. Met twee tokens gebruikt het dashboard
  daar het actietoken (dat heeft het al); met één token: `pveum role add HomepageApt -privs Sys.Modify && pveum aclmod
  /nodes -user homepage@pve -role HomepageApt`. Het
  PBS-token van hierboven mag het al. Zonder die rechten staat er een duidelijke melding bij die machine en werkt de
  rest gewoon
- **updates installeren** (in `apt`): vink machines en containers aan en klik *installeren*. Eerst een snapshot
  (containers op een node met `pct snapshot` via SSH; een SSH-host die zelf een VM/CT is via de Proxmox-API, daarvoor
  heeft het token `VM.Snapshot` en `VM.Snapshot.Rollback` nodig), dan `apt-get upgrade` (op Proxmox en PBS
  `dist-upgrade`), met de uitvoer live. Daarna worden de services met dezelfde naam of hetzelfde IP nagekeken. Faalt
  apt of is een service down, dan krijg je een melding en zet *terugdraaien* de machine terug naar de snapshot.
  Fysieke nodes kunnen geen snapshot: dat moet je bewust kiezen (*toch installeren zonder snapshot*). Optioneel
  *alleen beveiligingsupdates*. Onder *'s nachts*: elke nacht om een gekozen uur de beveiligingsupdates, alleen waar
  een snapshot kan; gaat het mis, dan draait de homepage zelf terug. Mislukt `apt-get update` of het downloaden (mirror of
  DNS weg; de pakketten worden eerst alleen gedownload), dan is er niets geïnstalleerd: de run mislukt met een
  melding, maar er wordt niet teruggedraaid. Eigen
  snapshots (`hp-upd-…`) van geslaagde installaties, en van runs die niets installeerden, verdwijnen na 7 dagen
  (instelbaar). Het dashboard zelf (zijn eigen CT of VM, herkend aan zijn eigen adressen, MAC-adres en hostname) komt
  nooit 's nachts of samen met andere machines aan de beurt: stopt apt daar halverwege (PostgreSQL of de API
  herstart), dan is er niemand meer om te melden of terug te draaien. Werk het apart bij in de console van de
  container (`apt update && apt upgrade`), het dashboard zelf met `deploy/bootstrap.sh`. Alleen die machine aanvinken
  kan ook; de proef zegt dan wat er mis kan gaan
- **zelfherstel** (in het mini dashboard van een service): "als Plex 3 checks na elkaar down is, herstart CT 105".
  Acties: de knoppen van de integraties (Proxmox herstart of start een VM/CT, Portainer herstart een container) of
  via SSH `systemctl restart` / `docker restart`. Hoogstens 2 keer per uur (instelbaar tot 5), minstens 10 minuten
  ertussen, niet als iets waar de service van afhangt plat ligt. Elke poging komt op de tijdlijn en, tenzij *Melden*
  van de tegel op *niet* staat, in het meldingencentrum; naar je gsm gaat per storing alleen de eerste poging, een
  herstart die eerst lukte en daarna mislukt, en de eerste keer dat de limiet de regel pauzeert (ook als je de
  meldingen in 🔔 tussendoor wist). *Nu testen* voert de
  actie één keer uit

### Internet, Wake-on-LAN, stroom en de rest


- **internet** (knop `net` in de titelbalk, met een groen, oranje of rood bolletje): het publieke IP met sinds wanneer
  en de vorige IP's (elke 5 minuten via Cloudflare, melding als het verandert; uitzetten met
  `HOMEPAGE_PUBLIC_IP_CHECK=false`), de WAN-gateways uit OPNsense en je Cloudflare-tunnels. Een gateway of tunnel die
  down gaat of terugkomt geeft een melding, pas als dat twee keer na elkaar (2 minuten) gezien wordt
- **OPNsense** (type `opnsense`, geheimen `key` en `secret` van een API-key): WAN-status, latency en verlies op de
  tegel, alle gateways en de firmwarestatus in het mini dashboard. Firmware-updates tellen mee in `apt`
- **Cloudflare Tunnel** (type `cloudflared`, instelling `account` = account-id, geheim `token` = API-token met
  *Account → Cloudflare Tunnel → Read*): status, verbindingen en datacenters per tunnel. Optioneel een tweede geheim
  `workers_token` (een apart API-token met *Account → Workers Scripts → Edit*): daarmee zet het dashboard de Worker
  van de check van buitenaf (zie *Uptime Kuma vervangen*). Voor **wat is publiek**
  (hieronder) krijgt het gewone token meer leesrechten
- **wat is publiek** (Infrastructuur → Netwerk → tabblad *publiek*, of `Ctrl+K` → "publiek"): per naam
  `<x>.example.com` of iemand op internet erbij kan, en of er een login voor staat: Cloudflare Access, Authentik (of
  een andere forward-auth) in NPM, of een access list van NPM. Rood = van buitenaf bereikbaar zonder login ervoor. Het
  dashboard volgt elke weg naar binnen: een Cloudflare Tunnel, de oranje wolk, de grijze wolk, en rechtstreeks via je
  thuis-IP als poort 443 daar voor iedereen naar NPM gaat (dan is Cloudflare Access te omzeilen: wie het thuis-IP
  kent, kiest zelf de naam). Ook records die iemand kan overnemen (naar een vroeger thuis-IP, of een CNAME naar een
  naam die niet meer bestaat), records zonder host in NPM en wildcards. Of de app zelf een login heeft, ziet het
  dashboard niet: markeer zo'n naam als *bewust open* met een reden (vraagt je 2FA-code, komt in het auditlog). Elk
  uur, met een melding als een naam nieuw rood wordt; *vernieuwen* kijkt meteen, *welke calls?* toont wat het opvraagt.
  Alleen lezen: het dashboard verandert niets in Cloudflare, NPM of OPNsense, en geen enkel geheim gaat naar de browser.
  Instellen:
  1. **Cloudflare-token** (het token van API-beheer of van de tegel Cloudflare Tunnel): Cloudflare → My Profile →
     API Tokens → dat token → Edit. Rechten: *Account → Cloudflare Tunnel → Read* (had je al), **Account → Access:
     Apps and Policies → Read**, **Zone → Zone → Read**, **Zone → DNS → Read**, en optioneel *Zone → Zone Settings →
     Read* ("Always Use HTTPS") en *Zone → Access: Apps and Policies → Read* (alleen voor oude Access-apps op
     zoneniveau). Zone Resources: *Include → Specific zone → example.com* (en elke andere zone); Account Resources:
     je account. Zonder zone ziet het token niets, en dat zegt het tabblad dan ook. Krijg je een nieuw token, zet het
     dan in API-beheer. Wil je maar een paar zones nakijken: instelling `zones` = `example.com,andere.be`
  2. **NPM-gebruiker** van het dashboard: NPM → Users → die gebruiker → Permissions: *Item visibility: All Items*,
     *View* op Proxy Hosts, Redirection Hosts, 404 Hosts, **Access Lists** en SSL Certificates, nergens *Manage*.
     Bereikt cloudflared NPM met een Docker-naam (`http://npm:80`), zet die naam dan bij de NPM-API in `npm_names`;
     heeft NPM een publiek IPv6-adres, zet dat in `npm_ipv6`
  3. **Kopie van OPNsense** (Beheer → Configuratiewijzigingen, elke nacht): zo weet het dashboard of poort 443 van
     je thuis-IP voor iedereen naar NPM gaat of alleen voor Cloudflare. Zonder kopie gaat het ervan uit dat hij open
     staat zodra een record naar je thuis-IP wijst
  4. Lees eerst het kader *hoe het binnenkomt*. Staat daar *rechtstreeks naar NPM: open voor iedereen*, beperk de
     doorverwijzing van 443 dan tot Cloudflare (een alias met `https://www.cloudflare.com/ips-v4` als bron, in de
     NAT-regel of in de WAN-filterregel die hem doorlaat), gebruik alleen de tunnel, of laat NPM het certificaat van
     Cloudflare eisen (Authenticated Origin Pulls met `ssl_verify_client on`).
     Werk daarna de rode namen af: Cloudflare Access met een echte regel (niet "iedereen"), Authentik of een access
     list met wachtwoord, of *bewust open*. Een IP-lijst die je LAN toelaat, houdt via de tunnel niemand tegen:
     cloudflared komt zelf van je LAN
- **Wake-on-LAN**: zet bij een service (bv. een HP-node) onder bewerken → Monitoring het MAC-adres. Wekken kan dan
  vanuit het mini dashboard, het netwerkoverzicht of met `Ctrl+K` → "wekken"; het vraagt je 2FA als je langer dan 15
  minuten niet bevestigd hebt. Werkt niet het standaard-broadcastadres in jouw netwerk, zet dan `"wol_broadcast":
  "192.168.40.255"` in de instellingen van die service. De machine moet WoL aan hebben in het BIOS
- **stroomverbruik** (type `homeassistant`, geheim `token` = long-lived access token): per node een sensor met het
  vermogen in W, en als je die hebt een energiesensor in kWh. Instellingen bv.
  `{"price": 0.30, "nodes": {"pve50": {"power": "sensor.pve50_power", "energy": "sensor.pve50_energy"}, "pve51": "sensor.pve51_power"}}`.
  Op de tegel het verbruik nu; in `df` per node watt, gemiddelde over 24 u, kWh en kost deze maand, een prognose voor
  de hele maand en een staafje per dag. Zonder energiesensor rekent het dashboard de kWh uit zijn eigen metingen om de
  10 minuten (aangeduid met ≈)

Later, deel 3 (Authentik en gsm). Stap voor stap, met forward-auth in NPM, groepen en wat te doen als je jezelf
buitensluit: [docs/authentik.md](authentik.md).

- **inloggen met Authentik**: maak in Authentik een *OAuth2/OpenID Provider* (type confidential, signing key
  ingesteld) met als redirect-URI `https://homepage.example.com/api/auth/oidc/callback`, en een application met slug
  bv. `homepage`. Vul in het dashboard bij ⚿ → *authentik* de issuer in
  (`https://auth.example.com/application/o/homepage/`), de client-id en het client secret en zet het aan; het
  dashboard toont daar ook de exacte redirect-URI. Alleen bestaande gebruikers met 2FA kunnen zo binnen, en
  alleen met het Authentik-account dat ze zelf gekoppeld hebben: log in met wachtwoord en 2FA en kies ⚿ →
  *authentik* → *Koppel Authentik-account* (vraagt je 2FA-code, en Authentik vraagt opnieuw wie je bent). Het
  dashboard herkent het account aan zijn vaste ID (`sub`), niet aan de naam; zet in Authentik bij de provider
  *Subject mode* op *Based on the User's hashed ID* (met username of e-mail weigert het dashboard te koppelen). Koppel
  vanaf het adres in de redirect-URI. Maak je je Authentik-gebruiker opnieuw aan of verander je de issuer, koppel dan
  opnieuw. *Naam tonen uit claim* dient alleen nog om de naam te tonen. Standaard moet Authentik in het ID-token
  melden dat er een tweede factor gebruikt is (`amr`, zit erin als je flow een authenticator-validatie-stap heeft);
  dat kan je uitzetten als je dat bewust bij Authentik regelt. Inloggen met wachtwoord en 2FA blijft altijd werken
- **SSH-terminal** (knop `>_`), het beste van PuTTY en RDM in de browser:
  - **⟳ pve** haalt alle nodes, containers en VM's met hun IP uit je Proxmox-tegels (VM's via de QEMU guest agent),
    in mappen per node. Onder ⚙ standaard kan dat elk half uur automatisch: nieuwe machines erbij, IP's bijgewerkt
  - **⚙ standaard**: één gebruiker, wachtwoord en/of sleutel voor elke host zonder eigen login; per host te
    overschrijven onder ✎
  - selecteren = kopiëren, rechtsklik = plakken, middenklik = laatste selectie plakken, Ctrl+Shift+C/V. Over gewoon
    http mag de browser het klembord niet lezen: dan plakt rechtsklik je laatste selectie en Ctrl+V het klembord
  - snel verbinden (`root@192.168.40.50:22`), zoeken in de hosts, snippets (opgeslagen commando's), typen in alle tabs
    tegelijk, zoeken in de uitvoer (Ctrl+Shift+F), lettergrootte (Ctrl+scroll), tab dupliceren (Ctrl+Shift+D), van tab
    wisselen (Ctrl+Shift+←/→), klikbare links, de uitvoer opslaan als .log, bevestiging bij het plakken van meerdere
    regels, keepalive zodat een stille sessie niet wegvalt
  - **📁 bestanden** (naast een host, of in een terminal-tab), zoals WinSCP: dezelfde login en hostsleutel als de
    terminal, over SFTP, als die gebruiker (zonder sudo). Bladeren (sorteren, filter, verborgen bestanden, terug en
    vooruit, een pad typen), bestanden en mappen van je pc in de lijst slepen of met ⇪ kiezen om te uploaden (met
    voortgang, en de vraag wat te doen als een bestand al bestaat), downloaden (een map of meerdere bestanden als zip,
    die al downloadend gemaakt wordt, hoogstens 100.000 items), nieuwe map of bestand, hernoemen of verplaatsen,
    verwijderen, rechten (chmod) en tekstbestanden tot 1 MB bewerken (Ctrl+S, Windows-regeleindes blijven; bij
    gemengde regeleindes zegt de editor dat bewaren ze gelijk maakt). Een map toont hoogstens 10.000 items. Toetsen:
    Enter, Backspace, Delete, F2, F5, F7, Ctrl+A, pijltjes; rechtsklik voor een menu
  - uploaden gaat in stukken van 3 MiB naar een verborgen `.<naam>.homepage-<nr>.part` naast het doel (alleen
    leesbaar voor de login als het een bestaand bestand vervangt); pas als alles er is, vervangt het het oude bestand
    in één keer (met diens rechten, als root diens eigenaar, anders zo mogelijk diens groep). Bewaren in de editor
    werkt zo ook. Een upload die afbreekt laat het oude bestand dus staan; een half `.part`-bestand ruimt het
    dashboard op (na 10 minuten stilte, ook als je het tabblad sluit; was de verbinding al weg, dan bij de volgende
    verbinding met die host)
  - de stukken passen onder elke limiet die ertussen staat (nginx in de container 4 MB, NPM, Cloudflare 100 MB);
    weigert een proxy toch een stuk als te groot, dan probeert het venster kleinere stukken
  - een venster openen vraagt wat een terminal vraagt (recente 2FA, van buitenaf de terminal aan). Het blijft open
    tot het 30 minuten niet gebruikt is; afmelden, de sessie intrekken of je wachtwoord wijzigen (voor de andere
    sessies) sluit het meteen (ook een download die loopt). Verandert de host intussen (adres, hostsleutel, of de
    login wordt een andere gebruiker), dan zegt het venster dat en verbind je zelf opnieuw. Openen,
    downloaden, uploaden (ook de mappen die een map-upload maakt), bewerken, hernoemen, verwijderen (ook als het
    halverwege mislukt) en rechten komen in het auditlog, net als een hostsleutel die intussen veranderde. Een
    download is een gewone link die één keer werkt, 60 seconden, vanaf hetzelfde IP; het tabblad sluiten laat een
    lopende download afmaken, een verbinding die wegvalt breekt hem af (nooit een zip die volledig lijkt maar het
    niet is)
- **cron** (knop in de titelbalk): alles wat er gepland staat op al je machines, elk kwartier opnieuw gescand
  - via SSH (de standaard login, als root) op elke host waarvan je de hostsleutel al bevestigde; een Proxmox-node
    neemt ook zijn draaiende containers mee (`pct exec`). Gelezen worden crontabs, `/etc/cron.d`, cron.daily en
    co, systemd-timers (met hun laatste run en uitvoer), Proxmox-back-up- en replicatiejobs en de sync-, verify-,
    prune- en GC-jobs van PBS met hun taken. Ook de scripts die een job aanroept worden gelezen
  - per job het schema in gewone taal ("ma–vr om 03:30"), de volgende keren in de tijdzone van de machine, de
    laatste runs en waar hij aan komt (rsync naar de NAS, back-up naar pbs-pi, rclone naar Google Drive, ...)
  - **mislukt** (exitcode, PBS/Proxmox-taak) en **niet gelopen** (de geplande keer ontbreekt in de cronlog) geven
    een melding (een job in het uur dat wegvalt bij zomertijd, bv. 02:30 eind maart, wordt verwacht meteen na de
    overgang, zoals cron hem dan draait); nieuwe, gewijzigde en verdwenen jobs komen op de tijdlijn. Per job "meldingen uit"
  - **bewaken**: zet een cronregel via `/usr/local/bin/hp-cron`, dan meldt elke run zijn exitcode, duur en
    uitvoer. Alleen die ene regel wordt aangepast, met eerst een kopie in `/var/backups/hp-cron/`. Uitzetten zet
    de regel terug zoals hij was
  - **▶ nu uitvoeren** met live uitvoer (vraagt een recente 2FA), en **live**: de cronlog van een machine terwijl
    hij binnenkomt, met de uitvoer van bewaakte jobs
  - **agenda**: per machine wat wanneer loopt, met de zware jobs (back-ups, syncs, verify, gc) apart en een lijst
    van **botsingen**: zware jobs die tegelijk dezelfde datastore of machine belasten
  - **verbanden**: wat van welke machine naar welke andere gaat, als schema en als lijst
- **hw** (knop in de titelbalk): gezondheid van de hardware en van de homepage zelf
  - **schijven**: elke 10 minuten SMART van elke schijf (vervangen en wachtende sectoren, onherstelbare fouten,
    slijtage van SSD's en NVMe, uren in gebruik) en de ZFS-pools (status, vulling, laatste scrub). Via SSH als root
    op de fysieke machines uit de terminal; containers en VM's worden overgeslagen, slapende harde schijven niet
    gewekt (`smartctl -n standby`). Nodig op elke node: `apt install smartmontools` (staat al op Proxmox)
  - **temperatuur**: processor en schijven, 30 dagen grafiek, melding boven de grens (standaard 85 °C en 55 °C).
    Op een Raspberry Pi ook **throttling en te lage spanning** (nu en sinds het opstarten)
  - een melding als een schijf achteruitgaat (een teller stijgt, slijtage voorbij 80/90/95 %), een pool slechter
    wordt of een scrub fouten vindt
  - **snapshots**: elke 6 uur alle snapshots van VM's en CT's via de Proxmox-API, met hun leeftijd. Ouder dan 14 dagen
    (instelbaar) = vergeten, met een melding. Verwijderen kan vanuit het overzicht (recente 2FA); daarvoor heeft het
    Proxmox-token het recht `VM.Snapshot` nodig (zet het bij in de eigen rol van `homepage@pve`)
  - **domeinen**: dagelijks vervaldatum, registrar en nameservers via RDAP (rdap.org). Meldingen 30, 7 en 1 dag op
    voorhand, en als de nameservers veranderen. DNS Belgium geeft voor .be geen vervaldatum: vul die zelf in
  - **homepage zelf**: leeft de worker (zo niet, dan meldt de API het), is er een back-up van vannacht en is die
    leesbaar (`pg_restore --list`), hoe groot is de database per tabel, hoe vol de schijf (oranje vanaf 75%, rood
    vanaf 90%), en telt de worker de checks nog per uur op (anders een waarschuwing in **!** na een dag). De back-up
    van elke nacht (03:30, `homepage-backup`) laat de logregels weg: de tabel is er na het terugzetten wel, maar
    leeg. De 5 nieuwste blijven staan
  - **test van de back-up**: elke 1e van de maand om 04:15 (`homepage-backuptest.timer`) zet de container de
    nieuwste dump echt terug in een tijdelijke database `homepage_backuptest`, kijkt of `alembic_version` en je
    account erin zitten, telt de rijen per tabel en gooit de database daarna altijd weg. Hij slaat over als de schijf
    daardoor boven 70% zou komen, en stopt na een uur. Het resultaat staat in hw → homepage zelf (met de tabellen),
    in `/var/backups/homepage/backuptest` en, als pg_restore liep, `backuptest.log`; mislukt het, dan een melding
    en een rood punt in **!**, en een oranje punt als er 40 dagen geen geslaagde test was. Viel de container uit
    tijdens de test, dan gooit de back-up van de nacht erna de achtergebleven testdatabase weg. Meteen testen:
    `systemctl start homepage-backuptest`
  - **schijfbewaker**: elke 10 minuten kijkt de worker hoe vol de schijf van de container is. Vanaf 75% gooit hij de
    oudste logregels weg, dag per dag, tot de schijf weer onder 75% zit of alleen de laatste 3 dagen nog over zijn.
    Daarover één melding; helpt het niet, dan zegt een melding wat de schijf wel vult (de grootste tabellen en de
    back-ups). Zonder TimescaleDB komt de plaats van verwijderde regels niet terug op de schijf, maar gebruikt
    PostgreSQL ze opnieuw voor nieuwe regels. Staan er bij de back-ups nog meer dan 5 dagelijkse dumps (net na de
    update, met alle logregels erin), dan wacht hij onder 90% op de back-up van 03:30 die ze opruimt; niet
    wachten kan met `systemctl start homepage-backup`
  - **kopie buiten de container**: elk uur de nieuwste dumps naar `/mnt/homepage-backup`, samen met `secret.key`
    versleuteld met een wachtzin die nergens bewaard wordt (scrypt + AES-GCM). Koppel er een NAS-share, PBS-opslag of
    USB-schijf aan, bv. `pct set <id> -mp0 /mnt/nas/homepage,mp=/mnt/homepage-backup` en
    `chown homepage: /mnt/homepage-backup` in de container, daarna `systemctl restart homepage-worker`. Terugzetten
    staat in `LEESMIJ.txt` in die map, met de versies van PostgreSQL en TimescaleDB van de laatste kopie (de extensie
    komt terug in die versie) en daarna de migraties zoals install.sh ze draait. Verandert
    `secret.key` (bv. na een herinstallatie), stel dan de wachtzin opnieuw in: tot dan meldt de zelfcontrole dat de
    sleutel in de kopie verouderd is. Staat de kopie uit, dan stelt **!** ze voor; zit de CT al in een back-up van
    PBS, dan zitten de dumps en `secret.key` daar ook in en mag je dat punt negeren
- **diff** (knop in de titelbalk): configuratiewijzigingen. Elke nacht (standaard om 2:00) een kopie van de
  config.xml van OPNsense, de proxy hosts, redirections en streams van Nginx Proxy Manager, de `.conf` van elke VM en
  container in Proxmox, en de bestanden of mappen die je zelf kiest op een SSH-host (bv. `/etc/nginx`, als root gelezen,
  alleen tekstbestanden tot 256 kB). Een nieuwe versie wordt alleen bewaard als er iets veranderd is: dan een melding
  en een regel op de tijdlijn. Per configuratie de versies met een gekleurde diff (wachtwoorden en sleutels
  gemaskeerd), twee willekeurige versies vergelijken, en een oude versie volledig downloaden (recente 2FA). De
  laatste 90 versies per bestand blijven bewaard, versleuteld. Voor OPNsense heeft de API-key het recht
  *Diagnostics: Configuration History* nodig
- **webhooks** (in het meldingencentrum ◉ → webhooks): een eigen geheim adres per tool. Proxmox VE (8.3+) en PBS
  (3.3+) sturen hun meldingen (mislukte back-up, replicatie, schijffout, fencing) via *Notifications → Webhook*, Uptime
  Kuma via een Webhook-melding, Home Assistant via `rest_command`. Wat binnenkomt wordt een melding met de juiste
  ernst, eventueel gekoppeld aan een service. Het venster toont per tool de exacte instellingen om te plakken. Een
  adres kan je vernieuwen (het oude werkt dan meteen niet meer); max. 60 meldingen per minuut per adres
- **hw → cluster**: quorum, welke nodes corosync ziet, de Proxmox-versie per node, de stemmen en de QDevice,
  HA-resources en replicatie-jobs, elke 2 minuten via de Proxmox-API (rol PVEAuditor volstaat). Een melding als de
  cluster zijn quorum verliest, een node wegvalt, nodes een andere Proxmox-versie draaien (8.2 naast 8.3; alleen een
  andere patch is een tip), de QDevice niet verbonden is, een HA-resource in error staat of een replicatie mislukt, en
  opnieuw als het weer in orde is. Bij een even aantal stemmen zonder QDevice legt het tabblad uit waarom dat riskant
  is en geeft het de drie commando's om een QDevice op de PBS-Pi te zetten (`corosync-qnetd` op de Pi,
  `corosync-qdevice` op elke node, `pvecm qdevice setup <IP>` op één node)
- **hw → back-ups**: per VM/CT in welke back-upjob van Proxmox hij zit, op hoeveel PBS'en een kopie staat (ook in
  namespaces), hoe oud de nieuwste is en wanneer hij voor het laatst met de hersteltest is teruggezet. Rood: in geen
  enkele job (dan komen er ook geen nieuwe back-ups) of op geen enkele PBS; oranje: maar op één PBS, of een gestopte
  VM/CT zonder job. Elk half uur; de rode staan ook in **!** en tellen mee in de knop hw. Rechten: het Proxmox-leestoken
  (PVEAuditor) en per PBS een tegel met DatastoreAudit
- **PBS-sync** (hw → back-ups): het dashboard stelt voor dat je tweede PBS elke nacht een kopie ophaalt van de PBS
  waar Proxmox naartoe schrijft: welke datastores, een uur waarop geen back-up loopt en of het past. Je krijgt de
  `proxmox-backup-manager`-commando's om te plakken (een gebruiker `homepage-sync@pbs` met alleen leesrecht op de
  bron, een remote en een sync-job op het doel), of één knop die ze zelf via SSH uitvoert (beide PBS'en als SSH-host
  in de terminal, als root; vraagt je 2FA-code, staat van buitenaf uit, komt in het auditlog). Een sync die al bestaat
  ziet het dashboard alleen als het PBS-token ook de rol RemoteAudit op `/remote` heeft. Zet op het doel ook een
  prune-job, anders blijft de kopie groeien
- **noodplan** (Infrastructuur → Noodplan): één document om af te drukken of als pdf te bewaren, voor als er iets plat
  ligt. Per node het management-IP, de architectuur en elke VM en CT met ID, IP, MAC, opslag, autostart en de schijven
  die **niet in de back-up** zitten (een mount point van een CT zonder `backup=1`, een schijf met `backup=0`); waar de
  back-ups staan (welke PBS, welke job, hoe oud), per VM/CT het commando om hem terug te zetten, waar de kopieën van
  OPNsense en NPM staan, welke sleutels je nodig hebt en waar ze liggen (de wachtzin van de kopie buiten de container,
  de sleutel van een versleutelde PBS-opslag met het `paperkey`-commando), hoe je het dashboard zelf terugzet, en de
  adressen van Proxmox, PBS en OPNsense op IP voor als DNS of NPM het niet doet. Er staan geen wachtwoorden of
  sleutels in, alleen waar ze staan; wat toch op een geheim lijkt, wordt `***` met een waarschuwing. Elke maandag rond
  6:00 maakt de worker het opnieuw, of meteen met *nu bijwerken*. Lukt een Proxmox of PBS niet, dan komt dat deel uit
  het vorige noodplan, met de datum erbij (of ontbreekt het, als het nog nooit lukte); is dat na twee weken nog zo, of
  is het noodplan ouder dan 15 dagen, dan staat het in **!**. Tonen en downloaden (html of Markdown) vraagt je
  2FA-code, staat van buitenaf uit en komt in het auditlog. Staat de kopie buiten de container aan, dan staan
  `noodplan.html` en `noodplan.md` ook in `/mnt/homepage-backup`, te openen zonder het dashboard. Rechten: niets
  nieuws (het Proxmox-leestoken met PVEAuditor en de PBS-tegels met DatastoreAudit). Ziet het leestoken de back-ups
  op de PBS-opslag niet bij naam (Proxmox vraagt daar Datastore.AllocateSpace en VM.Backup voor, geef die het
  leestoken niet), dan staat in de commando's `<tijd uit pvesm list>` en zegt het noodplan dat. Het IP van een VM
  komt uit de config, OPNsense (ARP/DHCP), de SSH-hosts of de QEMU guest agent: dat laatste werkt op PVE 9 met
  PVEAuditor (`VM.GuestAgent.Audit`, kijk het na met `pveum role list`) als `qemu-guest-agent` in de VM draait; PVE 8
  vraagt er `VM.Monitor` voor, geef dat het leestoken niet (OPNsense vindt die VM's ook). Zie [Noodplan
  instellen](#noodplan-instellen)
- **gepland onderhoud**: in het mini dashboard van een service (of `Ctrl+K` → "gepland onderhoud" voor groepen)
  onderhoud vooraf plannen: eenmalig, elke dag of op vaste weekdagen (bv. elke zondag 3:00 tot 4:00 tijdens de
  back-up). Een herhalend venster duurt hoogstens 12 uur per keer; een ouder venster dat langer bewaard was, loopt
  ook maar 12 uur en kan gewoon uit. Uitzetten of verwijderen stopt alleen het onderhoud dat het venster zelf zette;
  onderhoud dat je met de hand verlengde, blijft staan. Tijdens het venster geen meldingen en telt de uptime het niet
  mee; het begin komt op de tijdlijn
- **incidentnotities**: bij een storing op de tijdlijn of in het mini dashboard noteer je de oorzaak en de oplossing.
  Gaat dezelfde service later weer down, dan toont het mini dashboard die notities meteen bovenaan
- **overal zoeken** met `Ctrl+K`: naast tegels en acties ook notities, cronjobs, SSH-hosts, apparaten,
  configuratiebestanden (in de inhoud, met wachtwoorden gemaskeerd; eigen bestanden alleen op naam) en de logregels
  van de laatste 24 uur, gegroepeerd per soort. Een klik opent het juiste venster (de cronjob, de terminal, het
  apparaat, de diff, de logs met die zoekterm). Typ een IP of MAC en je ziet welk apparaat, welke SSH-host, welke
  NPM-hosts ernaar doorsturen, welke services en welke cronjobs van die machine erbij horen
- **containerlogs uit Portainer** in de logviewer: elke 30 s de nieuwe regels van elke draaiende container, als
  machine met de containernaam (▣) en app `docker`. Zoeken, filters, live meekijken en meldingsregels werken zoals
  bij syslog; de ernst komt uit de regel zelf (ERROR, WARN, ...). Staat standaard uit, want het vult de kleine schijf
  van de container snel: zet het aan per Portainer-tegel met de instelling `logs` = `true` (of in de instellingen
  van de API in API-beheer, dan voor al zijn tegels)
- **net → apparaten**: elke 5 minuten de ARP- en DHCP-tabel van OPNsense (ISC en Kea), met IP, MAC, fabrikant,
  hostnaam en interface. Wat er bij de eerste keer al is, geldt als gekend; een nieuw MAC-adres daarna geeft een
  melding. Geef apparaten een naam of zet ze op "ken ik". Met **volgen** wordt een apparaat elke 6 uur gescand op
  ongeveer 60 gebruikelijke poorten (ssh, http, smb, rdp, docker, databanken, ...) en komt er een melding als er een
  nieuwe poort openstaat. Een privé-adres (willekeurig MAC van een gsm of laptop) heet zo; neemt een toestel met een
  naam een nieuw privé-adres met dezelfde hostnaam op dezelfde interface, en verdwijnt het oude adres binnen een
  halfuur uit de ARP-tabel (OPNsense houdt het er tot 20 minuten na het laatste antwoord in; een verlopen rij telt
  niet), dan houdt het zijn naam (melding alleen in 🔔). Zolang het wacht, staat het nieuwe adres als onbekend in de
  lijst, zonder melding; staan ze er na dat halfuur allebei nog, dan is het een nieuw apparaat, met die naam als hint.
  Geef je het intussen zelf een naam, dan blijft het daarbij.
  Meerdere nieuwe apparaten in één ronde geven één melding. Onbekende apparaten en de oude adressen van zo'n toestel
  die 30 dagen niet gezien zijn, verdwijnen, tenzij ze een naam, notitie of *volgen* hebben; met **vergeten** haal je
  er zelf een weg. Rechten voor de API-key:
  *Diagnostics: ARP Table* en *Services: DHCP: Leases* (of *Services: Kea DHCP*)
- **net → kaart**: een netwerkkaart van internet → OPNsense → NPM en de Proxmox-nodes met hun CT's en VM's, met de
  services erop, in live kleuren. Klik op een node, CT/VM, OPNsense of NPM en je ziet meteen wat er mee uitvalt (ook
  wat erop "draait"). Een service komt bij een CT/VM via "draait op", het IP in de url of het checkdoel (IP's uit
  ⟳ pve in de terminal), de NPM-host van zijn domein (uit de nachtelijke kopie van NPM) of een CT/VM met dezelfde naam
- **hersteltest** (mini dashboard van een PBS-tegel, of `Ctrl+K` → "hersteltest"): één keer per maand zet de homepage
  een CT uit PBS terug op een vrij ID (vanaf 9900), haalt de netwerkkaarten eraf, start hem, kijkt of hij na 30 s nog
  draait en verwijdert hem weer. Elke keer een andere CT, de langst niet geteste eerst. Het resultaat komt op de
  tijdlijn en in je meldingen. Staat standaard uit. Het gaat via de Proxmox-API, dus de PBS-datastore moet in Proxmox
  gekoppeld zijn (Datacenter → Storage → Add → Proxmox Backup Server). Het token heeft er meer voor nodig dan
  PVEAuditor: VM.Allocate, VM.Config.Disk, VM.Config.Network, VM.Config.Options, VM.PowerMgmt en
  Datastore.AllocateSpace op de doelopslag, Datastore.Audit op de PBS-opslag. Bevoorrechte (privileged) CT's en
  CT's met bind mounts kan alleen root@pam terugzetten: kies dan onder "instellingen" alleen de gewone CT's
- **api** (API-beheer, knop in de titelbalk of `Ctrl+K` → "api-beheer"): alle API's op één plek, per categorie (Proxmox
  en back-up, netwerk, media, downloads, ...). Een API heeft een adres, een aanmelding (sleutel in een header, Bearer,
  `?apikey=` in de url of gebruikersnaam en wachtwoord) en sleutels, die versleuteld bewaard worden en nooit naar de
  browser gaan. Eén API kan door meerdere tegels gebruikt worden (bv. één Proxmox-cluster voor elke node-tegel, met
  `node` in de instellingen van de tegel). Bij een tegel kies je de API onder **bewerken → Integratie en API**, of je
  koppelt hier veel tegels tegelijk.
  - **⚡ tegels herkennen**: tegels die op een bekende app lijken (Sonarr, Radarr, Lidarr, Readarr, Prowlarr, Bazarr,
    SABnzbd, Jellyfin/Emby, Plex, Tautulli, Overseerr/Jellyseerr, Audiobookshelf, Immich, Nextcloud, Paperless-ngx,
    Syncthing, Pi-hole v5, Traefik, Prometheus, Grafana, Glances, Healthchecks, changedetection.io, Frigate, Speedtest
    Tracker, Gitea/Forgejo, Vaultwarden) krijgen
    in één keer elk een eigen API met calls die meteen werken; je vult per tegel alleen de sleutel in. Tegels die hun
    sleutels nog zelf hebben (Proxmox, PBS, AdGuard, ...) verhuis je met één knop: tegels met hetzelfde adres en
    dezelfde sleutels delen daarna één API
  - **calls**: eigen endpoints per API. Kies methode en pad (met `{node}` of een andere instelling van de tegel), druk
    op ▶ probeer en klik in het antwoord op wat je wil zien: een waarde wordt een veld op de tegel, bij een lijst kies
    je "# aantal" of "▦ tabel" (een tabel in het mini dashboard). Per veld een formaat (bytes, procent, duur, datum,
    som of aantal over alle items met `*`, ...) en drempels voor geel en rood; is geel groter dan rood, dan is lager
    slechter (bv. vrije ruimte). Ook op de ingebouwde integraties kan je extra calls zetten (het pad komt dan na
    `/api2/json` bij Proxmox, `/api` bij Portainer, ...)
  - alles behalve GET is altijd een knop (actie) in het mini dashboard en in `Ctrl+K`, en vraagt een recente 2FA.
    Het adres, de soort of de aanmelding van een API met sleutels wijzigen vraagt ook een recente 2FA, tenzij je de
    sleutels opnieuw ingeeft. Een pad blijft altijd op het adres van de API
- **clusterforge** (een API van soort `clusterforge`, homepage-API v2): ClusterForge herkent zelf de apps op alle
  nodes (container, dienst, cluster) en de homepage maakt er vanzelf tegels van. Het snelst: op het lege dashboard
  (na de installatie of een fabrieksreset) stap 1 "Haal alles uit ClusterForge": adres van ClusterForge
  (`http://<IP van ClusterForge>:8080` of `https://clusterforge.<jouw domein>`) en een API-token (ClusterForge →
  Instellingen → Dashboard-API), en alle tegels staan er meteen. Of in **API-beheer** een API van soort
  *ClusterForge* met hetzelfde adres en token. Elke minuut haalt de worker de indeling op
  (`/api/dashboard/v2/homepage/layout`, met ETag) en maakt, wijzigt en verwijdert de tegels met
  `managed_by: clusterforge` in de groepen zoals ClusterForge ze indeelt; je eigen tegels blijven onaangeroerd. Elke
  tegel toont de velden die ClusterForge kiest (status, versie, Zabbix, CrowdSec, ...; lege velden zoals "0/0" niet)
  en het mini dashboard waar de app draait. Heeft de tegel een link, dan kijkt de homepage zelf of dat doel antwoordt
  (http-check: een dood doel staat rood met "doel antwoordt niet", ook als ClusterForge de app gezond vindt); zonder
  link vraagt de check `/apps/<app>?strict=1`. De homepage zet zelf recht: een naam als "302 Found" wordt de naam uit
  het adres, "X (X)" wordt X, twee tegels met hetzelfde publieke adres (via het cluster en via NPM) worden één tegel,
  en een tegel in "overig" krijgt een groep die bij de app past (Media, Infrastructuur, Domotica, Productiviteit, AI).
  Proxmox-tegels hangen vanzelf aan een Proxmox-API uit API-beheer met hun eigen node (gevonden op IP, naam of nummer:
  proxmox50 ↔ pve50); zonder Proxmox-API staan de cijfers van een app maar op één tegel, de andere tonen hun status.
  Eén tegel per app: dezelfde app via NPM én via Docker (zelfde app, naam zonder "(npm)"/"(Docker)") wordt één tegel,
  die op de publieke naam; verandert de sleutel (`readarr@npm` → `readarr@docker`), dan schuift dezelfde tegel mee.
  Apps met `gone` krijgen geen tegel. Twee verschillende publieke namen blijven twee tegels; Proxmox/PBS nooit samen. Veranderen de regels na een update, dan past de worker ze vanzelf toe op de bestaande
  tegels; **API-beheer → ⟳ ClusterForge-tegels ordenen** doet het meteen
  Bijsturen (verbergen, hernoemen, groep, icoon, velden) doe je in ClusterForge → Homepage-apps. `"sync": false` in
  de API zet het automatisch aanmaken uit; een tegel van type clusterforge met `app` werkt dan nog altijd
- **zabbix** (een tegel of API van soort `zabbix`): elke minuut haalt de homepage de hosts en open problemen uit
  Zabbix (5.4 en nieuwer). Elke tegel krijgt een stip "zbx": groen, of rood als een host onbereikbaar is of een
  probleem van ernst "gemiddeld" of hoger heeft (de muis erop toont welke). In het mini dashboard staan per host CPU,
  RAM, schijf /, uptime en ping met een grafiek van 24 u, de open problemen en een link naar Zabbix. Bij een tegel
  horen de hosts met hetzelfde IP of dezelfde DNS-naam als de tegel (een domein achter NPM via het doorstuuradres),
  of met dezelfde naam, plus de node waarop hij draait (de map uit ⟳ pve in de terminal, en "hangt af van"). Zelf
  kiezen of uitzetten kan onder **bewerken → Monitoring → Zabbix-hosts**. Nodig: een API-token in Zabbix
  (Gebruikers → API-tokens, voor een gebruiker die alle hosts mag lezen, bv. een eigen gebruiker in een groep met
  leesrechten op alle hostgroepen) en als adres de webinterface (`https://zabbix.example.com`, zonder
  `/api_jsonrpc.php`). Gebruikt alleen lezen: host.get, trigger.get, item.get en trend.get
- **clusterforge** (een tegel of API van soort `clusterforge`): de HA-clusters uit ClusterForge, via zijn
  alleen-lezen dashboard-API (`/api/dashboard/v1`). Adres: dat van ClusterForge zonder `/api`, bv.
  `http://<IP van ClusterForge>:8080`; geheim `token`: een API-token `cfa_…` uit ClusterForge (**Instellingen → Dashboard-API (homepage) →
  Token maken**, als beheerder; niets aangevinkt = alle clusters, ook nieuwe). Eén tegel toont:
  - zonder instelling `cluster`: alle clusters (gezond/totaal, nodes, incidenten, updates en het SOC-niveau). Het mini
    dashboard heeft een tabel met per cluster status, health score, nodes, VIP → node, database, incidenten, updates,
    herstarts, CrowdSec en firewall, de lijst "wat er mis is", het beveiligingsoverzicht, en **tegels per cluster**:
    in één keer een eigen tegel voor elk cluster (zelfde API en sleutels, hangt af van de ClusterForge-tegel)
  - met `cluster` = slug, naam of id: één cluster; de check (soort **api**) wordt rood zolang het cluster niet
    gezond is of een open incident heeft, met de reden erbij, dus je krijgt een melding zoals bij elke andere check
  - met `soc` = true: het beveiligingsoverzicht (niveau, score, aanvallen, bans, geblokkeerd verkeer, mislukte
    logins); alleen met een token voor alle clusters. Rood vanaf "verhoogd"
  - `link` (optioneel): het adres waarmee je ClusterForge in de browser opent (bv. `https://clusterforge.example.com`);
    de namen in het mini dashboard linken dan daarheen in plaats van naar het IP
  - met `node` = id of hostname: één node (status, online, IP, rol, updates, herstart); de check wordt rood als de
    node offline of down is, nooit in onderhoud. Nodes komen van `/api/dashboard/v1/nodes` (nieuwere ClusterForge)
  - **dashboard laten beheren door ClusterForge** (mini dashboard van de overzichtstegel → aanzetten met deze
    tegel): elke 5 minuten zet de homepage per cluster een groep op een eigen pagina "ClusterForge" (of een pagina
    die je kiest), met een tegel voor het cluster en een tegel per node, nodes zonder cluster in "Losse nodes". Nieuw
    in ClusterForge komt erbij, hernoemd of naar een ander cluster wordt bijgewerkt, weg in ClusterForge gaat weg.
    Alleen tegels met `cf_beheer` in de instellingen zijn van ClusterForge: je eigen tegels (ook in die groepen)
    blijven altijd, en van een beheerde tegel neemt ClusterForge alleen naam, link, omschrijving en groep (icoon,
    plaats, check en notities blijven van jou). Tegels die je al met "tegels per cluster" maakte worden overgenomen.
    Lukt het ophalen niet, dan verandert er niets; zou één ronde meer dan de helft van de beheerde tegels weghalen,
    dan wacht de worker en meldt hij het (**nu synchroniseren** doet het dan wel). Elke ronde met wijzigingen is een
    revisie, dus terug te zetten. Kent ClusterForge `/nodes` nog niet, dan komen er alleen groepen en clustertegels.
    Staat een node in ClusterForge in onderhoud, dan staat zijn tegel ook in onderhoud ("onderhoud (ClusterForge)"),
    zonder meldingen, tot ClusterForge het onderhoud weer opheft
  - **token testen** (in het beheer, en *test verbinding* in API-beheer): welke clusters het token ziet en of `/nodes`
    werkt, zonder iets te veranderen. Bij 401 of 403 zegt het waar je een nieuw token maakt
- **vaultx** (een tegel of API van soort `vaultx`): je wachtwoordkluis VaultX, via zijn lees-API voor dashboards
  (`GET /api/v1/stats`). Adres: rechtstreeks op IP, bv. `http://192.168.40.50` (Debian-container, nginx op poort 80) of
  `http://<IP>:8080` met Docker, zonder `/api`; `insecure` = true als je https met het zelfondertekende certificaat van
  VaultX gebruikt. Geheim `token`: een API-sleutel `vxk_…` (VaultX: klik rechtsboven op je naam → **API-sleutels voor je
  dashboard → Sleutel aanmaken**). Met een sleutel van een beheerder zie je heel VaultX, anders enkel je eigen account.
  De API geeft alleen tellingen, nooit wachtwoorden, namen of inhoud, en de sleutel kan niets wijzigen: er zijn dus
  geen acties. De tegel toont kluisitems, toestellen, sessies, logins van de laatste 24 uur (oranje bij mislukte) en
  de apps uit de catalogus (oranje bij onbeschermd of offline); het mini dashboard ook de kluis per soort, toestellen
  per soort, gebruikers, appcatalogus, NPM-koppelingen, notities en links. De check (soort **api**) wordt rood als de
  database van VaultX weg is, de sleutel verlopen of ingetrokken is, of een NPM-sync in VaultX mislukt.
  `link` (optioneel): het adres waarmee je VaultX in de browser opent (bv. `https://vaultx.example.com`)
- **projectstatus** (een tegel of API van soort `projectstatus`, sjabloon *Projectstatus (GitHub)*): per GitHub-repo
  de laatste release (of zonder release de laatste merge), het aantal open pull requests en de laatste uitrol. Adres
  `https://api.github.com` (een adres `https://github.com/<eigenaar>` of `…/<eigenaar>/<repo>` mag ook; GitHub
  Enterprise: `https://<server>/api/v3`). `repos`: `eigenaar/naam`, gescheiden door komma's (bv.
  `Jonasz1996/homepage, acme/vaultx`, hoogstens 20); of `owner` zonder `repos`: de laatst bijgewerkte repo's van
  die gebruiker of organisatie. Geheim `token`: een read-only token van GitHub (Settings → Developer settings →
  **Fine-grained tokens**, repository access = de gekozen repo's, enkel **Read-only** op Metadata, Contents, Pull
  requests, Deployments en Actions; of een klassiek token zonder scopes voor publieke repo's). Zonder token werkt het
  voor publieke repo's, maar dan geeft GitHub maar 60 verzoeken per uur. "Laatste uitrol" is de laatste deployment
  van de repo (GitHub Deployments, bv. environment `production`) en anders de laatste run van GitHub Actions op de
  standaardbranch; met `workflow` (bv. `deploy.yml`) telt alleen die workflow. GitHub wordt niet bij elke verversing
  gevraagd maar om de `refresh` minuten (standaard 10); is GitHub even weg, dan blijft tot een dag lang de vorige kopie
  staan met een oranje waarschuwing. Alleen GET-verzoeken, geen acties. De tegel toont per repo één regel (met één repo
  de velden apart), het mini dashboard de repo's met links, alle open pull requests (concept of klaar voor review),
  de laatste uitrol per repo en de resterende limiet van GitHub. De check (soort **api**) wordt rood als het token niet
  (meer) werkt, een repo niet te lezen is of de laatste uitrol mislukte (`alert_failed` = false zet dat laatste uit)
- **authentik** (een tegel of API van soort `authentik`, sjabloon *Authentik*): de login voor je apps, via de API v3
  met een API-token (Authentik: Directory → Tokens and App passwords → Create, soort API Token, van een account dat
  gebruikers, gebeurtenissen en outposts mag zien). De tegel toont de versie (oranje als er een nieuwere is), het
  aantal actieve gebruikers en de logins en mislukte logins van de laatste 24 uur; het mini dashboard ook de workers
  en per outpost of hij verbonden is, zijn versie en hoeveel providers erachter hangen. De check (soort **api**) wordt
  rood als het token niet werkt, er geen worker loopt of een outpost niet verbonden is (dan laten de apps achter
  forward-auth niemand meer binnen). Alleen lezen
- **ics** (een tegel of API van soort `ics`, sjabloon *Agenda (ICS)*): een agenda uit een ICS-feed, zoals de
  kalender-widget van homepage.dev: de eigen agenda op `https://agenda.example.com/ics`, of een iCal-link van
  Nextcloud, Google of Outlook. Adres: de url van de feed (`webcal://` mag ook; een sleutel in de url, `?token=…`,
  blijft staan). De feed wordt niet bij elke verversing opgehaald maar om de `refresh` minuten (standaard 15); is hij
  even weg, dan toont de tegel tot een dag lang de vorige kopie met een oranje waarschuwing. De tegel toont wat nu
  bezig is, de volgende afspraak en het aantal vandaag en de komende 7 dagen; het mini dashboard de komende
  afspraken (`days` dagen vooruit, standaard 14) met wanneer, wat en waar. Herhalingen (dagelijks, wekelijks,
  maandelijks, jaarlijks, met interval, aantal, einddatum, weekdagen zoals "laatste vrijdag"), uitzonderingen,
  verplaatste en geannuleerde afspraken tellen mee; `tz` (standaard `Europe/Brussels`) geldt voor afspraken zonder
  tijdzone. Geheimen alleen als de feed een login vraagt: `token` (Bearer) of `username`/`password` (basic). De check
  (soort **api**) wordt rood als de feed niet te halen is of geen agenda is (bv. een loginpagina van Authentik).
  Meer feeds in één tegel: `feeds` met extra adressen, één per regel (of als lijst) als `naam = url`, bv.
  `Sonarr = https://sonarr.example.com/feed/calendar/Sonarr.ics?apikey=…`, en `name` voor de eerste feed. De
  geheimen gelden alleen voor de eerste feed; een extra feed heeft zijn sleutel in de url. Het mini dashboard krijgt
  een kolom *agenda* met per feed een kleur; een extra feed die niet lukt geeft een waarschuwing
- **van buitenaf** (⚿ → van buitenaf): komt een bezoek via Cloudflare (NPM kreeg het met een `CF-Connecting-IP` van
  Cloudflare of een tunnel), met een vervalste header van Cloudflare of vanaf een publiek IP, dan staan de terminal
  (ook cronjobs starten of bewaken, rsyslog uitrollen, sleutels vastzetten), updates installeren, acties (aan/uit,
  Wake-on-LAN, zelfherstel, snapshots verwijderen, hersteltest, API-calls die iets veranderen, poortscan, API's
  instellen of calls uitproberen, een tegel met integratie maken, importeren of een ander adres geven, een nieuwe
  service maken of opruimen) en configuraties downloaden standaard uit. Die tegels en API's vragen van buitenaf ook altijd een verse 2FA-code,
  ook als acties op *altijd aan* staat, want ze halen iets op bij een adres in je netwerk. Kijken kan altijd;
  bovenaan staat dan "buiten". Per functie: uit, één uur aan (ook onderweg, met je 2FA-code) of altijd aan (alleen
  thuis). Aanzetten geeft een melding. Je LAN, VPN en Tailscale tellen als thuis, net als je eigen publieke IP (wie
  thuis via Cloudflare surft); extra thuisnetwerken (bv. je IPv6-voorvoegsel) stel je daar ook in, alleen thuis. Een
  vervalste header van Cloudflare telt altijd als van buitenaf en geeft een melding (zie Installeren → Cloudflare)
- **net → firewall**: welke IP's en poorten het dashboard echt gebruikt (uit de tegels, API-beheer, de SSH-hosts en
  de DNS-server), wat er binnenkomt, en een voorstel voor aliassen en regels in OPNsense voor de firewall tussen de
  VLAN's. Bovenaan staat of er een slot voor het dashboard stond bij het laatste bezoek van buitenaf: Cloudflare
  Access (header `Cf-Access-Jwt-Assertion`) of de forward-auth van Authentik in NPM (`X-authentik-username`)
- **hw → beveiliging**: een veiligheidscheck. Staat 2FA overal aan (ook via Authentik), is er een kopie van
  `secret.key` buiten de container, werkt de kopie van de back-up, zijn er sessies vanaf een publiek IP, wat staat
  er aan van buitenaf, stond er een slot voor het dashboard, is de SSH-sleutel vastgezet en hebben de Proxmox-tokens
  niet te veel rechten. Elk punt heeft een knop naar het venster dat het oplost
- **aandacht** (knop **!** in de titelbalk, `Ctrl+K` → "aandacht", of `/?open=aandacht`): alles wat nu je aandacht
  vraagt, gesorteerd op ernst: services down (een CT onder een node die down is, staat bij die node), back-ups en
  de hersteltest, de cluster, schijven en ZFS, opslag die volloopt, WAN en tunnels, de worker en back-up van het
  dashboard, Zabbix, cronjobs, updates (ook een mislukte installatie of een herstart die nodig is), certificaten die
  binnen 14 dagen verlopen, domeinen, tegels waarvan de API een fout geeft, sessies van buitenaf, nieuwe apparaten,
  oude snapshots en lopend onderhoud. Het leest wat de worker al bijhoudt en vraagt zelf niets aan je machines.
  Bovenaan het dashboard staan de rode en oranje punten (✕ verbergt ze tot er iets verandert). "negeren" verbergt
  een punt tot het verandert of opgelost is
- **instellingen** (! → instellingen, of `/?open=instellingen`): per functie of ze werkt, half ingesteld is (met wat
  er ontbreekt) of nog niet: Proxmox (ook welke rechten elk token mist), PBS, de hersteltest, OPNsense (ook de
  rechten voor apparaten en de config-kopie), NPM, Cloudflare, AdGuard, Wake-on-LAN (welke nodes nog geen
  MAC-adres hebben), de checks op je tegels, meldingen op je gsm, wie het dashboard zelf bewaakt, Zabbix, Home Assistant (welke nodes nog geen sensor hebben), schijven, domeinen, de webhooks
  van Proxmox, PBS en Home Assistant, Portainer, de SSH-login, hosts zonder bevestigde host key, cron, logs,
  nachtelijke updates en de beveiliging. Optionele functies die nog niet ingesteld zijn, staan grijs
- **proefmodus**: elke actie die een machine verandert, heeft een knop *proef* naast de echte knop. De proef toont
  wat er zou gebeuren, zonder het te doen: op welke machine, via SSH of welke API, als wie (de SSH-gebruiker, met of
  zonder `sudo -n`, of het token-ID van het Proxmox-actietoken), het exacte commando of de call, in welke volgorde,
  wat er gebeurt als een stap mislukt, en wat er vooraf nagekeken is (✓, ✕ of ? als het niet na te gaan is). Geen
  geheimen: wachtwoorden en token-geheimen staan nooit in een proef.
  - **updates** (`apt`): naast *installeren*, *toch zonder snapshot* en *terugdraaien*. Per machine de snapshot
    (`pct snapshot` via SSH op de node, of de Proxmox-API), het apt- of apk-commando (het volledige script staat
    erbij), welke services daarna nagekeken worden en hoe terugdraaien gaat. In `apt` → 's nachts tonen *proef van
    vannacht* en *wat zou er opgeruimd worden* wat de volgende nachtelijke run en het volgende opruimen zouden doen,
    ook welke machines de nachtelijke run overslaat (fysieke machines en nodes, daar kan geen snapshot, en het
    dashboard zelf)
  - **zelfherstel** (mini dashboard): per regel en in het formulier. Elke voorwaarde (aan, N× down, onderhoud,
    wachttijd, limiet per uur) en de call of het commando. De proef kijkt ook: via de Proxmox-API of de VM/CT nog
    bestaat en of een herstart een start wordt, in Portainer of de container nog bestaat, en via SSH of `sudo -n`
    werkt en hoe de dienst ervoor staat. Omdat die proef met de bewaarde login via SSH binnengaat, staat hij van
    buitenaf uit zoals de andere acties en komt hij in de audit-log. *nu testen (echt)* voert de actie echt uit
  - **PBS-sync** (hw → back-ups): naast *stap 1 en 2 zelf uitvoeren via SSH*, ook als die knop nog grijs is (de proef
    zegt dan waarom). Per PBS de `proxmox-backup-manager`-commando's met hun voorwaarden, wat er achterblijft als een
    stap mislukt, en de commando's om het ongedaan te maken. Met SSH-hosts loopt hetzelfde script op beide PBS'en in
    proefmodus: alleen de leescommando's (`user list`, `remote list`, `sync-job list`) gaan echt, elke wijziging wordt
    getoond als `+ proxmox-backup-manager ...`. Die proef meldt zich als root aan en komt daarom in de audit-log
  - **hersteltest**: naast *▶ nu testen*. Welke back-up en waarom, welk vrij ID (nagekeken voor de hele cluster), de
    vrije ruimte, de rechten van het actietoken en elke Proxmox-call in volgorde
  - **hw → snapshots**: naast *verwijderen*. Of de snapshot nog bestaat, met of zonder RAM-toestand, welke snapshots
    erna komen, en of een installatie hem nog nodig heeft om terug te draaien

  **Alleen proef** voor wat vanzelf loopt: de nachtelijke updates en het opruimen van hun snapshots (`apt` → 's
  nachts), een zelfherstelregel, en de maandelijkse hersteltest. Ze lopen dan zoals altijd (zelfde uur, wachttijd en
  limiet), maar zetten alleen op de tijdlijn wat ze zouden doen ("Proef: ..."), zonder melding of push. De laatste
  proef staat ook in het venster zelf. Zet het uit als de proef klopt; ! → instellingen toont zolang "half".
  Aanbevolen voor de eerste testronde op je echte nodes: eerst alles wat alleen leest, dan de proefknoppen en
  *alleen proef*, en pas daarna de echte acties.
- **diagnose** (! → *diagnose ↓*): één JSON-bestand om bij een foutmelding te voegen, in plaats van het probleem te
  beschrijven. Erin: de versies (ook PostgreSQL, TimescaleDB en de databasemigratie), de processen, de
  aandachtslijst, de instellingen-checklist, de fouten per tegel en per achtergrondtaak, webhooks, gsm's,
  zelfherstelregels, installaties van de laatste 7 dagen, cronjobs met een fout, de laatste 50 meldingen,
  tijdlijnregels en audit-regels, wat de proefmodus zou doen (de nieuwste proeven met hun plan, begrensd), de laatste
  5 runs van Nieuwe service (stappen, fouten en wat nog te doen is, zonder de invoer of de calls), hoe het laatste
  noodplan liep (wanneer, waarom het mislukte, welke bronnen mislukten of oud zijn; niet het document), de laatste
  200 logregels van de API, de worker en de syslog-ontvanger, en de laatste 50 fouten in je browser (niet opgevangen
  fouten, verworpen beloftes en mislukte API-verzoeken, het pad zonder querystring). Die laatste houdt alleen het
  tabblad bij (sessionStorage); ze gaan alleen mee met de diagnose en de server bewaart ze niet. Elk geheim dat het dashboard bewaart, is gemaskeerd (ook url-gecodeerd en als base64), net als
  alles wat op een token, sleutel of wachtwoord lijkt. IP-adressen, namen en gebruikersnamen staan er nog in: kijk
  het bestand na voor je het deelt. Vraagt je 2FA-code en staat van buitenaf uit zoals configuraties downloaden.
  De processen houden hun laatste logregels zelf bij, want de gebruiker `homepage` kan journald niet lezen. Wat vlak
  voor een crash gebeurde, staat soms alleen in journald: `journalctl -u homepage-worker -n 200` als root. Start het
  dashboard zelf niet meer: `homepage-diagnose` in de container (zie Bijwerken)
- **effecten** zoals in aiverslag: een achtergrond van punten en 0/1 die voor de muis wijken, een ripple op elke knop,
  bliksem en vonken bij een geslaagde actie (herstarten, wekken), een vuurbal met flits en schudden bij verwijderen
  en uitloggen, en een bliksem op het belletje als er een nieuwe storing binnenkomt. Uit te zetten met `Ctrl+K` →
  "effecten"; staat ook uit als je systeem "minder beweging" vraagt
- **eigen achtergrond** (Instellingen → Weergave): een afbeelding uploaden (PNG, JPEG, WebP, GIF of AVIF; groter dan
  1,5 MB verkleint de browser ze eerst, nginx neemt hoogstens 4 MB) of één keer laten ophalen van een adres (tot 12 MB,
  ook op je LAN; van buitenaf hoort dat bij *acties*). Ze staat in de database (tabel `achtergrond`), dus mee in de
  back-up. Met *effecten erboven* komen de radiale gloed, de scanlijnen en de punten van aiverslag over de foto;
  zonder alleen de foto. Dimmen (0-90%) en vervagen (0-20 px) houden de tegels leesbaar. Geldt voor elk toestel
- **huisstijl** (Instellingen → Huisstijl, plugins): een eigen **logo** (upload of van een adres; PNG, JPEG, WebP,
  GIF of AVIF, geen SVG, hoogstens 500 kB), een **naam** (titel van het tabblad) en een **accentkleur** uit het palet,
  met de kleurkiezer of als R, G en B, met een live voorbeeld; pas *opslaan* bewaart. Plugin *Huisstijl* uit: de
  gewone kleuren. Plugin *Loginscherm* aan: logo, naam en kleur ook op het loginscherm (de enige gegevens zonder
  login, `GET /api/openbaar/huisstijl`). Aanmelden met je eigen wachtwoord en 2FA, en de knop *Inloggen met
  Authentik*, zijn geen plugin en werken altijd. Plugins aan- of uitzetten vraagt een recente 2FA en komt in het
  auditlog. Het logo staat in de database (tabel `huisstijl_logo`, migratie 0039)
- **klok en weer** (Instellingen → Weergave): een klok bovenaan en het weer van nu met de minimum, maximum en kans op
  regen van vandaag, via Open-Meteo (zonder sleutel). De plaats zoek je op naam (Gent, Leuven); breedte- en lengtegraad
  invullen kan ook. De container moet `api.open-meteo.com` en `geocoding-api.open-meteo.com` bereiken
- **fabrieksreset** (Instellingen → Fabrieksreset, `/?open=reset`): wist alles in de database (tegels, pagina's,
  API's en geheimen, SSH-hosts en -sleutels, cronjobs, webhooks, gsm's, alle geschiedenis, instellingen, de
  achtergrond, het account en alle sessies) en begint opnieuw bij de eerste start: account met 2FA, dan een leeg
  dashboard met de eerste stappen. Aanmelden staat daarna weer op de standaard (*thuis zonder*). Vooraf: een volledige
  back-up downloaden (pg_dump zoals de dagelijkse, zonder logregels; terugzetten zoals in het noodplan, sectie 8) of
  alleen de tegels als YAML. Bevestigen met de zin `WIS ALLES`; alleen thuis, ook met een echte login nooit van
  buitenaf, en met aanmelden aan ook een verse 2FA. Blijft staan: `/etc/homepage` (secret.key, setup-code), de
  dagelijkse back-ups en de kopie buiten de container, en alles op je machines zelf (rsyslog, cronjobs,
  authorized_keys). De setup-code krijgt de browser die de reset deed meteen mee. Daarna zet **API-beheer → ↺ uit
  back-up** (of stap 3 op het lege dashboard) al je API's met hun sleutels en calls terug uit een dagelijkse back-up
  of de gedownloade `.dump` (alleen de API's; met dezelfde secret.key, anders komen ze zonder sleutels)
- **homepage-beheer** (als root in de container, voor als je niet meer binnen raakt): `homepage-beheer herstel
  <code>` (accountherstel. Op de inlogpagina klikt de gebruiker **Wachtwoord vergeten of kan niet inloggen?**, geeft
  zijn login in en krijgt een code `HR-XXXX-XXXX-XXXX-XXXX` met het commando erbij. De code is een token van de server
  voor een openstaand verzoek (24 uur, één keer bruikbaar); de login staat in dat verzoek, niet in de code, dus
  niemand verzint een code voor een andere naam. Voor elke login, ook een die niet bestaat, toont de pagina hetzelfde.
  De beheerder plakt de code: 2FA uit, alle sessies weg en meteen een tijdelijk wachtwoord dat 1 uur geldt (`--uren N`
  voor langer). Wie ermee inlogt, kiest eerst een eigen wachtwoord en stelt dan 2FA opnieuw in. Een gebruikersnaam
  in plaats van de code kan ook. Elke aanvraag en elke reset staat in het auditlog),
  `homepage-beheer 2fa-reset`
  (2FA-app kwijt: 2FA uit en alle sessies weg, daarna inloggen met je wachtwoord en een nieuwe QR-code scannen),
  `homepage-beheer wachtwoord` (nieuw wachtwoord), `homepage-beheer fabrieksreset` (zoals hierboven, vraagt `WIS
  ALLES`, toont de setup-code en herstart API en worker) en `homepage-beheer gebruikers`. Het neemt gebruiker,
  instellingen en Python over van de dienst van de API. Op een node van een homepage-cluster van ClusterForge staat
  het niet in `/usr/local/sbin`: start het uit de code, `bash <map van de homepage>/deploy/beheer.sh 2fa-reset`
- **forward-auth via NPM** (⚿ → authentik): staat Authentik als forward-auth voor het dashboard in NPM (proxy host →
  Advanced, het nginx-blok van Authentik), dan meldt het dashboard je meteen aan met je naam van Authentik. Het gelooft
  die naam alleen met het geheim dat NPM meestuurt (`X-Homepage-Forward-Secret`, de regels toont ⚿ na Opslaan); wie
  NPM overslaat, logt gewoon in. Een naam bij Authentik komt alleen binnen op een account waaraan jij hem koppelt
  (`akadmin=jonas`, of `jonas=jonas`; nooit vanzelf op dezelfde naam, en er komt nooit een account bij), en een
  groep bij Authentik naar een account voor wie er geen eigen heeft (`homepage-kijkers=huisgenoot`: een kijker, zonder
  2FA; NPM geeft de groepen door met `X-authentik-groups`; bij OIDC kies je de claim met *Groepen uit claim*,
  standaard `groups`). Komt iemand voor het eerst via een groep binnen, dan krijg je een melding; ⚿ → authentik toont
  wie al via een groep binnenkwam, en hoe lang hun sessie geldt (zoals elke sessie, of 1, 7 of 30 dagen). Zet
  aanmelden op *altijd met 2FA* om ook thuis aan te melden: met Authentik aan stuurt het loginscherm je dan ook thuis
  meteen door, je eigen wachtwoord en 2FA blijven de noodweg
- **tegels opruimen** (Beheer → Tegels opruimen): het archief (weg in ClusterForge) en tegels die al minstens 7 dagen
  down zijn (instelbaar, niet wat in onderhoud of gepauzeerd is) in één lijst; aanvinken, één keer bevestigen, weg. Een
  lopende check stilleggen vraagt zoals bij één tegel je 2FA. Een ClusterForge-tegel die daar nog bestaat, maakt de
  sync niet opnieuw tot je hem onderaan terugzet. Ook tegels met dezelfde link als een andere staan erin (de tegel
  waarvan de naam in de link staat blijft). Versies zet de indeling van daarvoor terug
- **runbooks** (Beheer → Runbooks): een bewaarde reeks stappen, elk een commando op een SSH-host uit de terminal
  (bv. eerst de CT's netjes stoppen met `pct shutdown 105 --timeout 120`, dan de nodes afsluiten). Per stap een
  time-out (5 s tot 30 minuten) en of de run stopt of verder gaat bij een fout; hoogstens 30 stappen. *proef* toont
  wat er zou lopen en of elke host bekend is en een bevestigde hostsleutel heeft, zonder iets uit te voeren.
  *▶ uitvoeren* vraagt je 2FA-code, loopt in de API (niet in je browser: het venster sluiten stopt niets) en toont per
  stap de exitcode, de duur en de laatste 4000 tekens uitvoer; *stoppen* breekt de lopende stap af. Herstart de
  homepage tijdens een run, dan staat die run op *onderbroken*. Van buitenaf alleen als *terminal* daar aan staat.
  Elke run staat in het auditlog; per runbook blijven de laatste 20 runs bewaard, en die kies je terug in de lijst
  naast de run. *dupliceren* maakt een kopie als nieuw runbook (bv. hetzelfde voor een andere node)
- **alleen-lezen accounts** (Instellingen → Beveiliging → *gebruikers*): voor huisgenoten. Je krijgt één keer een
  tijdelijk wachtwoord (72 uur geldig); bij de eerste login kiest de huisgenoot een eigen wachtwoord en stelt 2FA in.
  Zo'n account ziet de pagina's, de tegels, hun status en geschiedenis, en verder niets: geen acties, terminal,
  meldingen, Aandacht, instellingen of geheimen (de server geeft van een tegel geen instellingen, notities of
  checkdetails mee). De server werkt met een lijst van wat mag: een nieuwe functie is voor een kijker dicht tot ze
  op die lijst komt (`backend/app/viewer.py`). *opnieuw* geeft een nieuw tijdelijk wachtwoord en meldt het account
  overal af; *verwijderen* haalt het weg. Staat aanmelden thuis uit, dan is iedereen op je LAN nog altijd beheerder:
  een alleen-lezen account helpt dan alleen van buitenaf
- **vervaldatum van tokens** (API-beheer, ⏳ in de lijst): twee keer per dag vraagt het dashboard na wanneer de tokens
  van Proxmox (lees- en actietoken), PBS, Cloudflare (ook het Workers-token), Home Assistant, GitHub en Authentik verlopen.
  Aandacht toont een token dat binnen 30 dagen verloopt (rood vanaf 7 dagen); één melding 14 dagen vooraf en één
  als het verlopen is. Na een nieuw token gaat *Bewaren* het meteen na, of *⟳ nu nagaan* bij de API. NPM, OPNsense, Zabbix en AdGuard gebruiken een gebruiker of sleutel zonder vervaldatum
- **tijdzone** (`HOMEPAGE_TIMEZONE` in `homepage.env`, standaard `Europe/Brussels`): één tijdzone voor gepland
  onderhoud, het noodplan, meldingen, rapporten en cronjobs, los van die van de container (die vaak op UTC staat)
- **databaseverbindingen** (Aandacht → homepage → *db-verbindingen*): de zelfcontrole kijkt of `max_connections` van
  PostgreSQL ruim genoeg is voor wat API, worker en syslog kunnen openen (de pools uit `HOMEPAGE_DB_POOL_*`, standaard
  65) plus 10 voor psql en back-ups, en of er nu nog genoeg vrij zijn (waarschuwing boven 80%)
- **gsm**: onder 760 px breed zitten de knoppen van de titelbalk achter ☰, tegels staan met twee naast elkaar en
  vensters vullen het scherm. Respecteert de notch en de gebarenbalk
- **als app**: in Chrome op Android *Toevoegen aan startscherm* (op iOS via Delen). Eigen icoon, opent zonder
  adresbalk, met snelkoppelingen (lang drukken op het icoon) naar history, updates, net en terminal. Een service
  worker houdt de vormgeving offline beschikbaar; gegevens van `/api` worden nooit bewaard
- **Android-app (WebView)**: laad `https://homepage.example.com/` en zet `javaScriptEnabled`, `domStorageEnabled` en
  cookies aan (`CookieManager.setAcceptCookie(true)`). Third-party cookies zijn niet nodig:
  alles blijft op dezelfde site als Authentik op een subdomein staat. Rechtstreeks openen kan met
  `/?open=history`, `updates`, `network`, `devices`, `configs`, `webhooks`, `planned`, `api`, `cron`, `health` of `terminal`. Links naar andere services kan de app in dezelfde WebView
  openen (`shouldOverrideUrlLoading` false teruggeven voor `*.example.com`)

Optimalisaties:

- je blijft ingelogd zolang je het dashboard gebruikt (sessie verlengt zich, na 14 dagen niets doen moet je opnieuw inloggen)
- geen verzoeken naar de server zolang het tabblad verborgen is, bij terugkeren meteen verse status
- achter Cloudflare zien login-limiet, audit-log en meldingen het echte IP van de bezoeker (alleen als NPM het
  verzoek van Cloudflare of een tunnel kreeg)
- gzip, beveiligingsheaders op elke response, installeerbaar als app (manifest)
- de worker hergebruikt HTTP-verbindingen en ruimt verlopen sessies, oude audit-regels (1 jaar) en gelezen meldingen (30 dagen) op

## Uptime Kuma vervangen

Het dashboard doet alles wat je in Uptime Kuma gebruikte, zodat Kuma weg kan. Stap voor stap: [docs/checks.md](checks.md). Per tegel onder **✎ bewerken →
Monitoring**:

- **soorten checks**: HTTP(S), ping, TCP-poort (met *TLS* ook de handshake en de vervaldatum van het certificaat, voor LDAPS, SMTPS of IMAPS, en na STARTTLS voor SMTP, IMAP of POP3), DNS (A, AAAA, CNAME, MX, TXT, NS, SRV, CAA, PTR of SOA, via een gekozen DNS-server zoals AdGuard, met een
  verwacht antwoord), **push** (een script meldt zich, zie hieronder), **Docker-container** (draait hij en is hij niet
  unhealthy, via je Portainer-tegel) en **API van de tegel** (de API van de integratie met zijn eigen versleutelde
  sleutels, dus ook achter een login, met een pad en een JSON-veld naar keuze). Zoals Kuma ook **Redis, PostgreSQL,
  MySQL/MariaDB, MongoDB, RabbitMQ, SQL Server, Kafka, MQTT, websocket, een Minecraft-server, een Steam-gameserver en
  SNMP** (zonder wachtwoord: een server die om een login vraagt, draait wel; per protocol in
  [docs/checks.md](checks.md#per-protocol)), en elke check **omgekeerd** (gezond als hij niet lukt)
- **HTTP-opties**: goede statuscodes (`200-299,401`), woord op de pagina (of juist niet), JSON-veld met een
  verwachte waarde (ook `$.items[0].naam` zoals Kuma en Gatus), time-out, elke methode (GET, HEAD, POST, PUT, PATCH,
  DELETE, OPTIONS) met een body, eigen headers (geen wachtwoorden: daarvoor is de check "API van de tegel"),
  doorverwijzingen wel of niet volgen, certificaatfouten negeren, de cache omzeilen (een willekeurige `?_cb=`). Verwijst een pagina
  door naar een andere host (meestal de loginpagina van Authentik), dan is de tegel **down** ("Doorverwezen naar
  ... (loginpagina?)"): de check ziet dan de login, niet de app. `www.x` en `x` tellen als dezelfde host. Wil je
  het toch gezond: vink *doorverwijzing naar een andere host is gezond* aan, of test de doorverwijzing zelf (niet
  volgen, met een eigen regel zoals `302`)
- **zelfondertekend certificaat**: een https-adres op een privé-IP (Proxmox op `:8006`, PBS op `:8007`, een NAS)
  met een eigen certificaat is gezond met het label *zelfondertekend*. Op een naam, of als het certificaat verlopen
  is, blijft het down
- **wanneer down**: na 1 tot 10 mislukte checks op rij (standaard 3, bij push 1). Tussen de eerste fout en down
  staat de tegel oranje op *twijfel (1/3)*; met *bij twijfel opnieuw na* kijkt hij dan sneller opnieuw
- **melden**: hier en op je gsm, ook meteen via ntfy, alleen hier (🔔), of niet (alleen de tijdlijn), en per check
  een eigen **webhook** (Discord, Slack, Home Assistant) met een knop test. Zolang hij down is: nooit, elk uur,
  elke 4 uur of elke dag een herinnering. De melding over het certificaat kan per tegel uit
- **pauzeren** (in het mini dashboard, of in bewerken): de check loopt niet en meldt niets. Pauzeren, de meldingen
  uitzetten, de check weghalen of een tegel (groep, pagina) met een lopende check verwijderen (ook als alleen de
  check van buitenaf loopt) vraagt je 2FA en geeft een melding, zodat wie je sessie steelt niet stilletjes de
  bewaking uitzet. Hetzelfde geldt voor onderhoud
  beginnen of verlengen, gepland onderhoud aanzetten of verschuiven, een cronjob dempen, een webhook uitzetten,
  vernieuwen of weghalen, een logregel uitzetten, lager zetten of weghalen, een beveiligingspunt in **!** negeren,
  de meldingen over een certificaat uitzetten, een check onder een ouder hangen die down of in onderhoud is, of een
  tegel naar een groep slepen of verplaatsen met gepland onderhoud, ook als dat pas later loopt (ook via een oude
  versie terugzetten). Een tegel zonder lopende check telt ook als er een tegel met een lopende check onder hangt:
  onderhoud en een ouder die down is, gelden voor alles eronder. Een cronjob niet meer bewaken geeft alleen een
  melding. Een gepauzeerde check staat ter info in **!**, net als
  onderhoud dat met de hand gezet is en meer dan een dag loopt of voor veel services tegelijk geldt
- **uptime** over 24 u, 7 d, 30 d en 1 jaar in het mini dashboard, met de gemiddelde responstijd erbij; op de tegel als hij onder 99,9 % zakt
- **afhankelijkheden**: hangt een tegel af van een andere (CT op een node, container op Portainer), dan krijg je één
  melding voor de ouder. Is de ouder terug en het kind niet, dan alsnog een melding voor het kind. Faalt het grootste
  deel van alle checks tegelijk (netwerk of DNS van de container), dan één melding in plaats van honderd; zolang dat
  duurt, staat het bovenaan in **!**. Wat al apart als down gemeld was (een pc die meestal uit staat), telt daarvoor
  niet mee
- verander je wat een check bekijkt (ander type of adres), dan begint de status opnieuw, zonder oude down-status. Een
  push-check begint ook opnieuw na een ander interval of na hervatten: signalen van daarvoor tellen niet

**Push-monitors** (vervangt de push-monitors van Uptime Kuma). Kies bij een tegel als check *push* en maak in het
mini dashboard een push-adres. Een script, een automatisering in Home Assistant of de back-up van je VPS roept dat
adres aan, bv. `curl -fsS -m 10 "https://<dashboard>/api/push/<token>?status=up&msg=OK"`. Dat is dezelfde vorm als
in Kuma: in een bestaand script veranderen alleen de host en het token; `status=down`, `msg` en `ping` mogen erbij,
met GET of POST. Blijft het signaal langer uit dan het interval (minstens 60 s) plus wat speling (10 %, minstens
30 s), of meldt het script `status=down`, dan gaat de tegel down en krijg je een melding. Standaard werkt het adres
alleen thuis (LAN/VPN). Voor een VPS vink je *ook van buitenaf* aan; zet dan in Cloudflare Access of Authentik een uitzondering
voor `/api/push/*`. Het adres zelf is het geheim: met *nieuw adres* maak je een ander, en het oude werkt meteen niet
meer. Tokens komen niet in de logs van nginx en uvicorn in de container. NPM en Cloudflare schrijven het volledige
adres wel in hun eigen logs: zet in NPM bij de proxy host voor `/api/push/` de access log uit als je dat niet wil.

**Docker-containers**: kies *Docker-container (via Portainer)*, je Portainer-tegel en de container (de lijst komt uit
Portainer). Down als de container stopt of *unhealthy* is. De tegel hangt dan automatisch af van Portainer: valt
Portainer uit, dan één melding.

**Meldingen op je gsm (web push).** Het dashboard kan meldingen zelf naar je gsm of browser sturen, ook als het
tabblad dicht is: geen Telegram, ntfy of mail, maar de pushdienst die al in je browser zit (Google voor
Chrome/Android, Apple voor iPhone, Mozilla voor Firefox). Er verandert niets tot je het op een toestel aanzet: open
het belletje → **gsm** (of Ctrl+K → "meldingen op je gsm") en kies **Dit toestel meldingen laten krijgen**; dat vraagt
je 2FA-code. Per toestel kies je welke meldingen: alleen storingen en herstel, ook waarschuwingen, of alles. Herstel,
aanmeldingen vanaf een nieuw IP en het weekrapport komen altijd, en meer dan 10 per minuut worden samengevat in één
bericht. Per tegel kan je onder **bewerken → Monitoring → Melden** kiezen voor *alleen hier*: dan gaat die tegel nooit
naar je gsm. Op een iPhone moet het dashboard eerst als app op je beginscherm staan (Delen → Zet op beginscherm, iOS
16.4 of nieuwer); op Android werkt het in Chrome of als app via Toevoegen aan startscherm. Het werkt alleen via
https. De berichten zijn end-to-end versleuteld (RFC 8291). De server moet uitgaand 443 kunnen naar
`fcm.googleapis.com`, `*.push.apple.com` en `*.push.services.mozilla.com` (zie de firewall-weergave). Een tik op een bericht
opent het dashboard op de juiste plek. Meldt de pushdienst een toestel af, of lukt het afleveren drie keer niet, dan
zie je dat in het meldingencentrum en op je andere toestellen. Komt er 30 dagen niets aan op een toestel dat blijft
mislukken, dan zet het dashboard het uit, met een melding; zet het opnieuw aan in 🔔 → gsm. Valt de worker uit, dan
stuurt de API de meldingen.

**Het dashboard zelf bewaken.** De worker en de API houden elkaar in het oog: valt de worker uit, dan meldt de API
dat (en stuurt hij de meldingen naar je gsm); antwoordt de API niet meer, dan meldt de worker dat. Een check die
geen resultaat meer geeft, wordt grijs in plaats van op zijn laatste kleur te blijven staan. Na een herstart zegt
het dashboard hoe lang het stil was. Valt de hele container uit, dan kan het dashboard niets meer melden: dat moet
iets anders zien. Gebruik daarvoor Zabbix, met een web-scenario op `/api/healthz` (zonder login, alleen thuis;
antwoordt 200 als database, worker en checks lopen, anders 503):

1. In Zabbix: *Data collection → Hosts*, kies de host van de container (of de Zabbix-server) → *Web* → *Create web
   scenario*. Naam `homepage`, interval `1m`, en één stap met URL `http://<IP van de container>/api/healthz` en *Required
   status codes* `200`
2. Een trigger op die host: `last(/<host>/web.test.fail[homepage])<>0`, ernst *High*, met de meldingen die je in
   Zabbix al gebruikt
3. Laat de firewall Zabbix toe naar de container op poort 80. In **! → instellingen** staat de rij *Iemand die het
   dashboard zelf bewaakt* op groen zodra Zabbix het adres opvraagt

**Checks rechtstreeks, zonder DNS.** Een tegel als `https://jelly.example.com` wijst via DNS naar NPM. Zou elke
check die naam opvragen, dan stelt het dashboard elke minuut honderden DNS-vragen, en test het eigenlijk NPM in
plaats van de app. Met een NPM-tegel (type npm, adres `http://192.168.40.245:81`) haalt de worker daarom elke 5
minuten de proxy hosts op, en stuurt hij de checks rechtstreeks naar de server die NPM erachter gebruikt (bv.
`http://192.168.40.27:8096`). Hij stuurt dezelfde headers mee als NPM (`Host`, `X-Forwarded-Proto`), zodat de app
het niet merkt. Klik je op een tegel, dan opent nog altijd de naam.

- **HTTP** gaat zo rechtstreeks. Een doorverwijzing naar een andere naam achter NPM gaat ook rechtstreeks; een
  naam die NPM niet kent (een externe login) gaat zoals vroeger. De vervaldatum van het certificaat komt uit NPM,
  en een verlopen certificaat geeft een fout, zoals in de browser
- **via NPM, zonder DNS**: lukt rechtstreeks niet, dan gaat de check naar het IP van NPM (de host van de NPM-tegel)
  met de naam erbij: door NPM zoals vroeger, maar zonder DNS. De reden staat in het mini dashboard van de tegel:
  - het dashboard bereikt de server niet, meestal door de firewall tussen de VLAN's. Bereikt het hem later wel, dan
    schakelt de tegel vanzelf over zonder status te verliezen. Lukt verbinden met de server eens niet (bv. net
    verhuisd naar een ander IP), dan probeert de check het meteen via NPM
  - NPM doet zelf iets met de naam: de proxy host staat uit of offline, er staat een toegangslijst of eigen
    nginx-configuratie op (bv. de login van Authentik), een redirection- of 404-host, een locatie met een regex
  - het doel is geen IP-adres (een containernaam), NPM zelf (localhost) of een Docker-netwerk bij NPM (172.17.x)
  - https zonder passend certificaat in NPM, of http waarbij NPM naar https doorstuurt (na die doorverwijzing gaat
    de check wel rechtstreeks)
  - ping en TCP: die testten altijd NPM (de naam wijst ernaar), en dat blijft zo. Rechtstreeks zou een TCP-check
    down gaan als de server uitvalt, en na de volgende ronde weer "up" via NPM. Wil je de server zelf pingen of
    een poort erop testen, vul dan zijn IP in als doel
- **via de naam, met DNS** (zoals vroeger): een naam die NPM niet kent, een adres met een eigen poort
  (`https://naam:8443`), een naam die in meer dan één NPM staat, of als NPM zelf niet te bereiken is
- **firewall**: de container moet de servers zelf bereiken, niet alleen NPM. De NPM-tegel → *rechtstreeks* toont welke
  IP's en poorten niet lukken, en **net → firewall** geeft de regel voor OPNsense. Klik daarna op *nu vernieuwen*.
  Staat er *weigert de verbinding*, dan staat de service meestal uit (of luistert ze op een andere poort dan in
  NPM); alleen een firewallregel met *reject* geeft hetzelfde
- **NPM zelf**: een check die rechtstreeks gaat, ziet een storing van NPM niet meer. Geef de NPM-tegel daarom zijn
  eigen check (http op `http://192.168.40.245:81`)
- **uitzetten**: per tegel onder **✎ bewerken → Monitoring** (*zonder DNS*), of voor
  alles samen op de NPM-tegel. Uit = via de naam, met DNS, zoals vroeger. API-koppelingen (Zabbix, Portainer, ...)
  gebruiken altijd het adres dat je zelf invulde: zet daar een IP als je DNS wil sparen

**Check van buitenaf (Cloudflare Worker).** De checks hierboven lopen van binnenuit, rechtstreeks naar de server:
ze zien niet of een tegel ook van buitenaf werkt. Een tunnel die niet verbonden is, een fout in NPM of DNS, een
WAF-regel die alles tegenhoudt: thuis werkt dan nog alles. Een gratis Cloudflare Worker bekijkt de tegels die je
kiest daarom ook vanuit het netwerk van Cloudflare, zoals een bezoeker op het internet. Het dashboard roept de Worker
elke minuut aan (uitgaand 443 vanuit de container naar Cloudflare) met de tegels die het langst niet bekeken zijn; de
Worker haalt elk adres op en geeft de statuscode terug. De Worker belt nooit zelf naar het dashboard: er komt niets
binnen, en in NPM, Cloudflare Access of Authentik verandert niets. Hij haalt alleen https-adressen onder je eigen
domeinen op (`ALLOWED_SUFFIXES`) en geeft zonder het gedeelde geheim (`HOMEPAGE_TOKEN`) een kale 404.

Instellen in **Infrastructuur → Netwerk → check van buitenaf**, op een van twee manieren:

- **via Cloudflare zetten** (aanbevolen): maak in Cloudflare (My Profile → API Tokens → Create Token → Custom token)
  een apart API-token met alleen *Account → Workers Scripts → Edit*, voor je account. Zet het in API-beheer bij je
  Cloudflare-API (soort *Cloudflare Tunnel*, adres `https://api.cloudflare.com/client/v4`, zonder *zelfondertekend
  certificaat toestaan*, instelling `account` = account-id) als geheim `workers_token`, naast het leestoken voor de
  tunnels. Gebruikte je nog nooit Workers, open
  dan in Cloudflare één keer *Workers & Pages* en kies een naam onder workers.dev (bv. `jonas`). Vul in het venster
  de domeinen in (`example.com`), kies onder *voorstel* de tegels (aangevinkt zijn de namen die NPM kent zonder
  toegangslijst), bekijk de **proef** (welke calls, met welk token, het volledige script) en klik **In Cloudflare
  zetten** (2FA). Daarna kan het token weg (*token weghalen*): het is alleen nodig om de Worker opnieuw te zetten.
  Zolang het er staat, staat de rij *Check van buitenaf* in de instellingen-checklist op half
- **zelf plakken**, zonder token: vijf stappen in het venster (geheim maken, een Worker maken in Cloudflare, het
  script plakken, `HOMEPAGE_TOKEN` en `ALLOWED_SUFFIXES` invullen, het workers.dev-adres plakken en *testen en
  aanzetten*). Het geheim maakt je browser en je ziet het één keer. Een nieuw geheim wacht tot de Worker het kent:
  tot dan blijft het vorige gelden

Het gratis plan van Cloudflare volstaat: één verzoek per minuut (1.440 van de 100.000 per dag) met hoogstens 45
adressen, dus elke tegel om de 5 minuten, tot 225 tegels. Elke tegel in de lijst krijgt een klein bolletje (groen,
rood, of grijs als hij wacht op een check). Werkt een tegel thuis wel en van buitenaf niet, dan staat er
*thuis ok · buiten down*, met de reden (bv. *de Cloudflare Tunnel is niet verbonden (1033)*), en telt hij mee bij
*alleen problemen*.

Meldingen: een tegel gaat van buitenaf down na 2 mislukte checks na elkaar; dan één melding (volgens *Melden* van de
tegel) en één als hij terug is. Vallen er 3 of meer tegels om dezelfde reden uit, dan één melding voor allemaal;
faalt bijna alles van buitenaf, dan één melding over die massastoring. Niets als de check van binnenuit het al
meldde, als de tegel in onderhoud of gepauzeerd is, of als NPM of de tunnel al als down gemeld waren; is die reden
voorbij, dan begint de tegel opnieuw zonder melding. Werkt de Worker zelf niet (geheim fout, dagelijkse limiet op),
dan één waarschuwing. Wat stuk is, staat ook in **!**.

Staat er *Cloudflare houdt de check tegen met een uitdaging*: Bot Fight Mode, Under Attack of een WAF-regel daagt de
Worker uit. Maak bij een WAF-regel een *Skip*-regel voor deze verzoeken (veld `cf.worker.upstream_zone`, met de
waarde die Security → Events toont bij een tegengehouden check). Bot Fight Mode kan je op het gratis plan niet
overslaan: zet die uit als ze de checks tegenhoudt. De firewall moet de container uitgaand 443 laten doen naar
`api.cloudflare.com` en `*.workers.dev` (meestal al open: het publieke IP en de tunnels gaan ook via Cloudflare).

**Voor je Uptime Kuma uitzet**:

1. **! → instellingen → Checks op je tegels**: elke service die je in Kuma had, heeft hier een tegel met een check
   (de rij zegt welke tegels een adres hebben maar geen check, en welke checks een loginpagina zien)
2. push-monitors: maak ze hier en pas in je scripts host en token aan; elk script één keer laten lopen
3. meldingen op je gsm aanzetten (🔔 → gsm) en een test sturen
4. het web-scenario in Zabbix hierboven
5. wat Kuma nog elders deed: de Kuma-integratie in Home Assistant, de statuspagina en badges (die heeft het dashboard
   ook: [docs/statuspagina.md](statuspagina.md)), en de Kuma-webhook onder meldingen → webhooks
6. dan Kuma stoppen; bewaar zijn data een paar weken voor het geval je nog iets mist

## Installeren in een Proxmox-container

Container: Debian 13 (of 12), unprivileged, `nesting=1`, 2 cores, 2 GB RAM (nodig tijdens de eerste installatie, daarna ~300 MB), 5 GB disk, vast IP.
Kies een x86-node (niet de Raspberry Pi).

Eén commando als root in de lege container (installeert alles, haalt de code op en start de services):

```bash
apt update && apt install -y curl && bash <(curl -fsSL https://raw.githubusercontent.com/Jonasz1996/homepage/main/deploy/bootstrap.sh)
```

Het script vraagt de eerste keer welke versie je wil en onthoudt dat (in `/etc/homepage/kanaal`):

- **stabiel**: de laatste release (`vX.Y.Z`). Aanbevolen.
- **nieuwste**: wat net gebouwd is, om te testen (branch `nieuwste`, of `main` als die er niet meer is).

Zolang er nog geen release is, neemt het `nieuwste` zonder te vragen. Wisselen kan met `KANAAL=stabiel` of
`KANAAL=nieuwste` voor `bash <(curl ...)`. Hetzelfde commando opnieuw uitvoeren werkt alles bij.

Het script toont op het einde de **setup-code** voor het eerste account.
Maak daarna in Nginx Proxy Manager een proxy host (bv. `home.example.com` → `http://<IP van de container>:80`)
met SSL en "Websockets Support" aan.

Open het dashboard via zijn naam in NPM. Via NPM met HTTPS is de sessiecookie automatisch `Secure`
(`HOMEPAGE_COOKIE_SECURE=auto`). Geef bij de eerste installatie het IP van NPM mee:
`NPM_IP=192.168.40.245 bash <(curl ...)`; het komt in `/etc/homepage/homepage.env` (`HOMEPAGE_NPM_IP`).

nginx laat zelf alleen dit binnen: van NPM en van de container zelf alles, van je LAN alleen `/api/push/`,
`/api/hooks/` en `/api/healthz`, en de rest krijgt een 403 met uitleg. LAN zijn de privé-adressen, het IPv6-netwerk
van de container en wat je in `HOMEPAGE_LAN_NETS` zet, bv. je IPv6-voorvoegsel voor toestellen met een publiek
IPv6-adres in een ander VLAN: `HOMEPAGE_LAN_NETS=2a02:1810:abcd:1200::/56` (meer netwerken: gescheiden door spaties,
tussen aanhalingstekens). Zo kan niemand op het LAN NPM en Cloudflare omzeilen, en gaat je wachtwoord niet meer
onversleuteld over het LAN tussen je toestel en het dashboard. Alleen tussen NPM en de container is het nog gewone
http: zet ze in hetzelfde VLAN als dat voor jou telt. In **! → instellingen** staat dat als *Dashboard alleen via
NPM*. Eerst testen op `http://<IP>` voor er een host in NPM is: zet `HOMEPAGE_LAN_OPEN=1` in
`/etc/homepage/homepage.env`, voer `bash /opt/homepage/deploy/install.sh` uit, en zet het daarna terug op 0. Gaf je
bij de eerste installatie geen `NPM_IP` mee, dan neemt het script een adres dat niet bestaat (192.0.2.1) en laat het het LAN open tot jij
`HOMEPAGE_LAN_OPEN=0` zet. Een update van een installatie van voor deze regel laat het LAN ook open, want het IP van
NPM is dan nooit nagekeken: open het dashboard via zijn naam in NPM, en werkt dat, zet dan `HOMEPAGE_LAN_OPEN=0` en
voer `install.sh` opnieuw uit. Krijg je ook via NPM een 403, dan klopt `HOMEPAGE_NPM_IP` niet: zet het juiste IP en
voer `install.sh` opnieuw uit in de container (`pct enter <CTID>`). Wat install.sh koos, staat in
`/etc/homepage/nginx`.

De firewall van de container in Proxmox is een extra laag: laat dan poort 80 toe vanaf NPM én vanaf de machines die
push-monitors, webhooks of `/api/healthz` rechtstreeks aanroepen (Zabbix, Proxmox, PBS, Home Assistant, scripts),
en poort 443 voor wie https gebruikt (hieronder). Laat daarnaast poort 514 (udp en tcp) toe vanaf je LAN voor de logs.

**HTTPS op de container zelf.** install.sh maakt met openssl een eigen certificaat dat 9999 dagen geldig is (ruim
27 jaar), en nginx luistert daarmee ook op poort 443, met dezelfde regels als op poort 80. Het geldt voor de naam van
de container, `localhost`, 127.0.0.1, ::1 en elk IPv4-adres van de container (geen IPv6: dat voorvoegsel kan
veranderen). Een eigen CA ondertekent het. Die CA mag alleen voor die adressen en die namen tekenen
(nameConstraints; bij een naam ook voor namen eronder, zoals `iets.<naam van de container>`), en haar sleutel staat
in het geheugen (`/dev/shm`; zonder dat even naast de rest) en is weg zodra het certificaat ondertekend is: niemand
kan er een certificaat voor een andere site mee maken, ook niet wie later in de container raakt. Alles staat in
`/etc/ssl/homepage` (`homepage.crt`, `homepage.key` alleen voor root, `homepage-ca.crt`).

- In NPM mag de proxy host van het dashboard ook naar `https://<IP van de container>:443` wijzen (schema https):
  dan is ook het stuk tussen NPM en de container versleuteld. NPM controleert het certificaat niet. Laat in de
  firewall van de container dan ook 443 vanaf NPM toe. Ga je met `homepage-terugzetten` (of `KANAAL=stabiel`) naar
  een versie van voor 20 oktober 2026, zet NPM dan eerst terug op http en poort 80: die versie luistert niet op 443
- Geen waarschuwing in je browser of in Zabbix op `https://<IP>`: importeer `homepage-ca.crt` daar als vertrouwde
  basis-CA (Windows: dubbelklik → Certificaat installeren → Vertrouwde basiscertificeringsinstanties; Android:
  zoek in Instellingen naar "CA-certificaat"; Firefox heeft een eigen lijst). Download het thuis (LAN of VPN) via NPM
  op `https://<naam van het dashboard>/homepage-ca.crt`, als die naam thuis rechtstreeks naar NPM gaat (bv. via de
  DNS op je LAN). Van buitenaf en via Cloudflare geeft die link 404, want in de CA staan de naam en de adressen van
  de container. Of kopieer het uit de container (op de Proxmox-host:
  `pct pull <CTID> /etc/ssl/homepage/homepage-ca.crt homepage-ca.crt`). De vingerafdruk staat op het
  einde van install.sh en in `homepage-diagnose`: vergelijk ze voor je importeert (Windows toont de SHA-1, de rest
  meestal de SHA-256; install.sh geeft ze allebei)
- iPhone en iPad (elke browser) en Safari op een Mac aanvaarden geen servercertificaat dat langer dan 825 dagen
  geldig is, ook niet met een vertrouwde CA: daar blijft de waarschuwing. Chrome en Firefox op een Mac controleren
  zelf en zouden het met de geïmporteerde CA wel aanvaarden (niet nagekeken op een Mac). Via NPM (Let's Encrypt)
  speelt dat niet
- Rechtstreeks vanaf het LAN geldt hetzelfde als op poort 80: alleen met `HOMEPAGE_LAN_OPEN=1`
- Een nieuw certificaat maakt install.sh alleen als een van die namen of adressen ontbreekt (bv. een nieuw IP), het
  binnen 30 dagen verloopt, of een bestand ontbreekt of niet past. Het komt met een nieuwe CA, en install.sh zegt
  dat meteen, met de vingerafdruk van de vorige: verwijder die waar je ze importeerde en importeer de nieuwe (in de
  naam staan de datum en het uur). Lukt het niet, dan blijft het vorige, of luistert nginx zonder certificaat alleen
  op poort 80, met een waarschuwing. Ook als in de container al een ander programma op poort 443 luistert, blijft
  nginx op poort 80 en zegt install.sh het; het certificaat staat dan klaar

**Cloudflare.** De headers van Cloudflare (`CF-Connecting-IP` met het echte IP, `CF-IPCountry` met het land,
`Cf-Access-Jwt-Assertion` van Cloudflare Access) gelooft nginx alleen als het verzoek van NPM komt én NPM het zelf
van Cloudflare of een tunnel kreeg. Dat werkt voor allebei:

- een poortdoorverwijzing naar NPM via de proxy van Cloudflare (oranje wolk): NPM krijgt het verzoek van een adres
  van Cloudflare. Die adresblokken staan in `deploy/nginx-map.conf` (bron: https://www.cloudflare.com/ips)
- een Cloudflare Tunnel: cloudflared (in een CT of op de host van NPM) komt van een privé-adres bij NPM. Laat de
  tunnel naar NPM wijzen, niet rechtstreeks naar de container (die geeft dan een 403). Op de host van NPM mag dat
  `localhost`, het Docker-netwerk of het LAN-adres van NPM zelf zijn

Wie NPM rechtstreeks bereikt (poort 443 zonder Cloudflare, of vanaf het LAN) en zelf zo'n header meestuurt, bv. met
je eigen publieke IP om als thuis te tellen, telt als van buitenaf en geeft een melding "Vervalste Cloudflare-header"
(hoogstens één per uur). Het dashboard neemt dan het adres waarvan NPM het verzoek kreeg: van het internet is dat
het echte IP. NPM gelooft wel `X-Real-IP` van je LAN (en van Cloudflare), dus een toestel op je LAN kan NPM een
ander adres voorwenden: een adres van Cloudflare geeft niets (wie op het LAN zit, is toch thuis), een ander publiek
IP telt als vervalst. Daarom delen alle vervalste verzoeken één limiet op mislukte logins en bevestigingen, welk IP
ze ook tonen. Cloudflare haalt een `X-Real-IP` van de bezoeker weg; alleen een Worker kan er een meesturen. Wil je
dat NPM voor het dashboard nooit `X-Real-IP` gelooft, zet dan in NPM bij de proxy host van het dashboard onder
*Advanced* `set_real_ip_from 192.0.2.255/32;` (een adres dat nooit verbindt: zo vervangt die host de lijst die NPM
vertrouwt). De logs van NPM en een access list op die host zien dan het adres van Cloudflare of cloudflared in
plaats van dat van de bezoeker; het dashboard ziet nog altijd het echte IP.

De adressen van Cloudflare zijn van alle klanten van Cloudflare. Wil je zeker zijn dat alleen je eigen zone bij NPM
komt, gebruik dan alleen een Cloudflare Tunnel (geen poortdoorverwijzing naar 443) of Authenticated Origin Pulls.
Netwerk → *publiek* zegt in het kader *hoe het binnenkomt* hoe dat bij jou staat (uit de nachtelijke kopie van
OPNsense), en welke namen je zo langs Cloudflare Access heen bereikt.

Krijg je de melding voor je eigen bezoek via Cloudflare, dan heeft Cloudflare een nieuw adresblok. Dat hoort in
de repository: vul het aan in `deploy/nginx-map.conf` en werk bij (op het kanaal stabiel pas met een nieuwe
release). Een wijziging in `/opt/homepage` zelf verdwijnt bij de update. Tot dan kan het tijdelijk op de server:
voeg het blok toe in `/etc/nginx/conf.d/homepage-map.conf` en doe `nginx -t && systemctl reload nginx` (de
volgende update overschrijft dat bestand weer).

`X-authentik-username` (de forward-auth van Authentik in NPM) telt alleen van NPM en niet samen met een vervalste
header. NPM geeft hem op een host zonder forward-auth ook van de bezoeker door, dus het dashboard gebruikt hem
alleen voor de veiligheidscheck "slot voor het dashboard".

### Echt IP van de bezoeker achter NPM

Het dashboard neemt het adres van de bezoeker over van de proxy's in `HOMEPAGE_NPM_IP` (een lijst mag, bv. een
NPM-paar met failover: `192.168.1.5,192.168.1.6`) en `HOMEPAGE_TRUSTED_PROXIES`. Onder ClusterForge hoort
`HOMEPAGE_NPM_IP` in de homepage.env van de template (`/opt/cf-homepage/files/.cf/homepage.env` op elke node), niet in
de specificatie. Heeft de proxy host in NPM een eigen `location /` onder *Advanced*, dan zet NPM daar zijn eigen
proxy-headers niet meer: voeg `proxy_set_header X-Real-IP $remote_addr;`,
`proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;` en `proxy_set_header X-Forwarded-Proto $scheme;` toe.
Anders toont elke sessie en elke regel in het auditlog het adres van NPM; Aandacht meldt dat. Met
`HOMEPAGE_ALLEEN_VIA_PROXY=1` antwoordt de API rechtstreeks (zonder proxy, dus zonder TLS) alleen nog op
`/api/healthz`, `/api/ping`, push en webhooks.

### Beveiligingsheaders

De nginx van het dashboard zet de beveiligingsheaders zelf (`deploy/nginx-headers.conf`): `Content-Security-Policy`,
`X-Frame-Options DENY`, `Referrer-Policy same-origin`, `Permissions-Policy`, `Cross-Origin-Opener-Policy same-origin`,
`X-Content-Type-Options nosniff`, en geen versienummer in `Server` (`server_tokens off`, uvicorn
`--no-server-header`). Zet ze **niet** nog eens in NPM: geen `add_header` onder *Advanced* van de proxy host. Twee
waarden geven de browser `DENY, SAMEORIGIN` of twee CSP's (die dan allebei gelden). HSTS zet het dashboard
niet zelf: dat doet de reverse proxy (of ClusterForge) voor alle apps. Let op: een eigen `location /` onder *Advanced*
in NPM laat de HSTS-schakelaar van NPM weg; zet dan `add_header Strict-Transport-Security "max-age=31536000" always;`
in die location. NPM's eigen `Server: openresty` verberg je met `more_clear_headers Server;`
onder *Advanced*. Na een update: `sudo cp /opt/homepage/deploy/nginx-headers.conf /etc/nginx/snippets/homepage-headers.conf
&& sudo nginx -t && sudo systemctl reload nginx` (install.sh doet dat zelf; onder ClusterForge op elke node).

**Bewaar een kopie van `/etc/homepage/secret.key`.** Zonder die sleutel zijn de opgeslagen
wachtwoorden, API-sleutels en 2FA-geheimen onleesbaar.

### Noodplan instellen

Het noodplan gebruikt de tegels en API's die er al zijn: geen nieuwe rechten. Na de update:

1. Infrastructuur → Noodplan → *nu bijwerken*, en lees het één keer na: heeft elke VM en CT een IP en een MAC,
   staat bij elke node het management-IP (niet alleen "corosync-IP") en de architectuur, zijn de schijven met
   "niet in de back-up" de schijven die je verwacht, en staat er bij *Toegang zonder DNS* een IP voor elk systeem?
   Staat er "onbekend", dan gebruikt die tegel een DNS-naam die NPM niet kent: zet het IP in de tegel of de API
2. Zet de **kopie buiten de container** aan (Gezondheid › homepage zelf, met een wachtzin), op een machine die niet
   de node van het dashboard is (NAS of de PBS-Pi): `pct set <id> -mp0 /mnt/nas/homepage,mp=/mnt/homepage-backup`,
   `chown homepage: /mnt/homepage-backup` in de container en `systemctl restart homepage-worker`. Open daarna
   `noodplan.html` één keer vanaf je pc via de share (SMB/NFS), zonder het dashboard. De bestanden zijn leesbaar
   voor iedereen (0644), maar van de gebruiker `homepage` van een unprivileged CT (uid 100000+ op de host of NAS):
   weigert de share ze, regel de gebruikers of rechten van de share nu, niet tijdens een storing
3. Kijk één keer na dat `pvesh get /storage --output-format json` een `encryption-key` (vingerafdruk) toont voor een
   versleutelde PBS-opslag, en dat `pvesh get /nodes/<node>/status` `current-kernel.machine` toont (de architectuur)
4. Bewaar zelf wat het noodplan alleen aanwijst: de wachtzin van de kopie (in je wachtwoordmanager), een kopie van
   elke sleutel van een versleutelde PBS-opslag buiten de cluster (`proxmox-backup-client key paperkey
   /etc/pve/priv/storage/<id>.enc --output-format text` op een node, afgedrukt bij het noodplan), het wachtwoord of
   token waarmee Proxmox bij PBS komt, en de rootwachtwoorden. Is een PBS-opslag versleuteld en heb je geen kopie van
   de sleutel, dan is dat het eerste om op te lossen
5. Druk het af na grote wijzigingen (nieuwe node, nieuwe PBS, nieuw VLAN) en bewaar de afdruk bij de paperkey, op
   een veilige plek: er staan IP- en MAC-adressen in. Afdrukken uit de Android-app of op een iPhone lukt niet
   vanuit het venster: download het als html en druk het af vanuit je browser

## Bijwerken

Draait de homepage als cluster in ClusterForge (template `homepage`), dan nooit `bootstrap.sh`, `install.sh` of
`homepage-terugzetten` op een node: die stoppen meteen en veranderen niets. Bijwerken gaat in ClusterForge: het
homepage-cluster → kaart **Specificatie** → **Wijzigen…** → **Versie van de homepage** (een branch, tag of commit) →
**Toepassen**. ClusterForge bouwt dan elke node en zet de database één keer bij (`homepage-ctl.sh`).

Hetzelfde bootstrap-commando opnieuw, of:

```bash
bash /opt/homepage/deploy/bootstrap.sh
```

Zo verloopt een update:

1. terwijl het dashboard gewoon blijft draaien, worden de bibliotheken en de frontend gebouwd. De bibliotheken
   hebben vaste versies (`backend/requirements.lock`, dezelfde als in de tests) en krijgen een eigen venv per lock:
   `/opt/homepage/.venv-…`, met `.venv` als verwijzing naar de actieve. Verandert de lock niet, dan blijft de venv
   dezelfde. De frontend komt in `frontend/dist.new`
2. is er niet genoeg plaats in `/var/backups/homepage` voor een kopie van de database, dan stopt het hier
3. de diensten stoppen en het script maakt een kopie van de database (`voor-update-*.dump`, de laatste 2 blijven staan)
4. het schakelt over op de nieuwe venv en frontend (de vorige blijven staan) en werkt de database bij
5. het kijkt na of PostgreSQL genoeg verbindingen toelaat voor de diensten (`max_connections`, voor de pools uit
   `HOMEPAGE_DB_POOL_*` plus wat marge). Is het te weinig, dan zet het die hoger en herstart het PostgreSQL, maar
   alleen als de database in de container zelf draait; anders waarschuwt het
6. de diensten starten weer, en het kijkt na of ze blijven draaien: de API via `/api/ping`, de worker en de
   syslog-ontvanger zonder herstarten. Voor een dienst die niet draait, toont het het commando voor journald;
   reageert de API niet, dan eindigt het script met een fout (de nieuwe versie blijft staan)

Mislukt de kopie of het bijwerken van de database (of al iets daarvoor), dan wordt de update netjes afgebroken: de
vorige versie van de code, de bibliotheken en de frontend komt terug, de database is niet veranderd (alle migraties
lopen samen in één transactie) en de diensten draaien weer. Het script zegt wat er misliep: los dat op en voer de
update opnieuw uit. Pas als de database bijgewerkt is, onthoudt het de nieuwe versie (in `/etc/homepage/versie`).
Een onderbroken update (Ctrl+C, de SSH-verbinding valt weg) wordt net zo afgebroken; was de database op dat moment
al bijgewerkt, dan blijft de nieuwe versie staan en starten de diensten (voer de update dan nog eens uit).

Alles wat het script toont, staat ook in `/var/log/homepage/install-<datum>.log` (de 10 nieuwste blijven).

Loopt er iets mis, ook als het dashboard zelf niet start: `homepage-diagnose` in de container schrijft alles om het
na te gaan in één bestand, `/root/homepage-diagnose-<datum>.txt` (alleen voor root leesbaar): de versies, de status
en de laatste 100 regels uit journald van de drie diensten, PostgreSQL en nginx, `/api/ping` en `/api/healthz`,
schijf en geheugen, PostgreSQL (`max_connections`, verbindingen, `alembic_version`), de back-ups en kopieën van voor
een update, en het laatste install-log. Gemaskeerd zijn de waarden in `homepage.env` met SECRET, KEY, TOKEN of PASS
in de naam, `secret.key`, de setup-code en wat in de logs op een token, sleutel of wachtwoord lijkt. IP-adressen,
namen en gebruikersnamen staan er nog in: kijk het bestand na voor je het deelt.

Na de update toont het dashboard één keer wat er nieuw is en wat je zelf moet instellen (later: `Ctrl+K` →
"wat is er nieuw").

**Een update terugdraaien**: `homepage-terugzetten` in de container zet de vorige versie terug, met de database
van vlak voor die update en met de bibliotheken die die versie had (de venv van daarvoor blijft daarvoor staan). Wat
sinds die update in het dashboard veranderde, gaat verloren; de database van daarvoor wordt eerst nog bewaard als
`voor-terugzetten-*.dump` (alleen de laatste blijft staan). `homepage-terugzetten --lijst` toont welke kopieën er
zijn. Voor het iets stopt, kijkt het na wat kan mislukken: is de kopie leesbaar, is TimescaleDB hier geïnstalleerd
in de versie van de kopie (die staat ernaast in `.versie`; bij een oudere kopie de versie die nu draait), en is er
genoeg plaats. Zo niet, dan weigert het en is er niets veranderd. Stopt het terugzetten toch halverwege,
bijvoorbeeld omdat de frontend niet gebouwd kon worden, dan zegt het hoe het erbij staat: is de database al weg,
waar staat de bewaarde kopie en hoe zet je die zelf terug (met `runuser`). Zolang de database nog die van nu is,
starten de diensten weer. Los de fout op (`homepage-diagnose` zet alles om het na te gaan in één bestand) en voer
het opnieuw uit: het gaat verder met dezelfde bewaarde kopie. Het werkt vanaf de tweede update met deze versie van
het script. Het keurt een teruggezette database af bij elke fout van `pg_restore` behalve de onschuldige over de
extensie timescaledb (`homepage-herstelfouten`), en toont die fouten.

Een release maken (voor `stabiel`): zet de releasenotes in `docs/releases/vX.Y.Z.md` en de datum bij `## [X.Y.Z]` in
`CHANGELOG.md`, en duw daarna een tag `vX.Y.Z` op `main`, bv. `git tag v0.9.0 && git push origin v0.9.0`. De workflow
`release` maakt dan de release op GitHub met die notes, en `docker` bouwt de images voor die tag.

## Draaiboeken

Korte stappen voor wat af en toe moet, voor een homepage die als cluster in ClusterForge draait.

**Een nieuwe versie zetten.** ClusterForge → het homepage-cluster → **Specificatie** → **Wijzigen…** → **Versie van
de homepage** (een branch, tag of commit, bv. `v1.1.0`) → **Toepassen**. Herstart daarna op elke node de diensten,
de node met de VIP als laatste: `systemctl restart cf-homepage-api cf-homepage-worker`. Nakijken: zonder rode melding
*Nieuwe versie gebouwd, maar de API draait nog de oude* onder **!**, en `Ctrl+K` → "wat is er nieuw" toont de
nieuwe nummers met wat je zelf moet instellen.

**Een versie terugzetten.** Op dezelfde plaats de vorige branch, tag of commit invullen en toepassen, en de
diensten herstarten zoals hierboven. Databasemigraties gaan daarbij niet vanzelf terug. Voegde de nieuwe versie een
migratie toe (`backend/alembic/versions`), zet dan liever een versie met de fix, of de database van voor de update
terug (noodplan, *terugzetten*).

**Een node toevoegen of vervangen.** Voeg de node in ClusterForge toe aan het homepage-cluster (of vervang hem daar)
en zorg dat hij **dezelfde** `secret.key` krijgt als de andere nodes (in de map van de instellingen, bv.
`/etc/cf-homepage/secret.key` of `/etc/homepage/secret.key`): de nodes delen één database, en daarin staan het client
secret van Authentik en de API-sleutels versleuteld met die sleutel. Bouw dezelfde versie (Toepassen) en herstart op
de nieuwe node `cf-homepage-api cf-homepage-worker`. Nakijken: Infrastructuur → **Gezondheid** → *homepage zelf* →
tabel *nodes*: elke node met dezelfde code en dezelfde secret.key, client secret *leesbaar*, en een worker. ⚿ →
authentik → *Authentik nu testen* zegt hetzelfde. Een vervangen node die weg is: *vergeet* in die tabel (anders gaat
hij na 14 dagen vanzelf weg). Kijk ook de kolommen *klok* (binnen 30 s), *schijf vrij* en *VIP* na; een klok die
afwijkt: zie [ClusterForge](clusterforge.md#c-het-dashboard-als-cluster-in-clusterforge).

**Niet meer binnen.** Als root op een node: `bash <map van de homepage>/deploy/beheer.sh 2fa-reset` (2FA-app kwijt),
`… wachtwoord` (wachtwoord vergeten) of `… herstel <code>` (de code die de inlogpagina toont bij *Wachtwoord vergeten
of kan niet inloggen?*). `… gebruikers` toont welke accounts er zijn.

**Een huisgenoot laten meekijken.** Instellingen → Beveiliging → *gebruikers* → naam → *aanmaken*. Geef het tijdelijke
wachtwoord door (72 uur geldig); bij de eerste login kiest de huisgenoot een eigen wachtwoord en stelt 2FA in. Kwijt
of vergeten: *opnieuw*. Van buitenaf kan dat account alleen binnen als aanmelden van buitenaf aan staat.

**Een token verloopt** (⏳ in API-beheer, of een punt onder **!**). Maak in het systeem zelf een nieuw token met
dezelfde rechten (Proxmox VE: Datacenter → Permissions → API Tokens; PBS: Configuration → Access Control →
API Token; Cloudflare: My Profile → API Tokens →
*Roll*; Home Assistant: je profiel → Long-lived access tokens; GitHub: Settings → Developer settings → Fine-grained
tokens → *Regenerate*), plak het in API-beheer bij die API en *Bewaren*: het dashboard gaat dan meteen na wanneer het nieuwe token verloopt
(of later met *⟳ nu nagaan* onder de naam), en het punt onder **!** verdwijnt.

**Alles netjes afsluiten** (bv. voor werk aan de stroom). Maak één keer een runbook: eerst per node de CT's en VM's
(`pct shutdown <id> --timeout 120`, `qm shutdown <id> --timeout 180`, bij fout: verder), dan de nodes
(`shutdown -h now`), met de node van het dashboard zelf als laatste stap. Klik eerst *proef*: die zegt of elke host
bekend is en een bevestigde hostsleutel heeft. Terug aan: wekken met Wake-on-LAN vanuit de tegels.

**Aandacht zegt "db-verbindingen".** Zet `max_connections` van PostgreSQL hoger dan het getal in het punt (in
`postgresql.conf` van de database, daarna PostgreSQL herstarten), of zet `HOMEPAGE_DB_POOL_API` (standaard 20),
`HOMEPAGE_DB_POOL_WORKER` (40) en `HOMEPAGE_DB_POOL_SYSLOG` (5) lager in `homepage.env` en herstart API en worker.

## Opbouw

| Map | Inhoud |
| --- | --- |
| `backend/` | FastAPI, SQLAlchemy (async), Alembic-migraties, tests. De checks draaien in `app/monitoring/worker.py` (service `homepage-worker`) |
| `frontend/` | Svelte 5 + Vite. Kleuren en stijl staan in `src/app.css` |
| `deploy/` | Installatiescript, nginx-config, systemd-units |

De database is PostgreSQL (15 op Debian 12, 17 op Debian 13; de CI test beide). TimescaleDB wordt al geïnstalleerd
voor de ping- en uptime-historiek van fase 3.

## Ontwikkelen

```bash
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.lock   # vaste versies, zoals in productie
cd backend && ../.venv/bin/pytest            # tests op SQLite
HOMEPAGE_TEST_DATABASE_URL=postgresql+asyncpg://... ../.venv/bin/pytest   # tests op PostgreSQL

cd frontend && npm ci && npm run dev         # proxy't /api naar 127.0.0.1:8000
cd frontend && npm test                      # unit-tests (node:test), bv. de Markdown van de notities
```

**Tijdbommen zoeken**: draai de tests alsof het later is, zodat vaste datums in tests en code die aflopen meteen
opvallen (een vaste certificaatdatum van 1 december 2026 liet zo zes tests falen op die dag):

```bash
cd backend && TIJDREIS_DAGEN=400 ../.venv/bin/pytest      # Python-tijd 400 dagen later (time-machine, dev-extra)
cd frontend && npm run test:tijdreis                     # Date.now() en new Date() 400 dagen later
```

Tests die de tijd van Python vergelijken met die van de database of de schijf dragen `@pytest.mark.echte_klok` en
worden dan overgeslagen.

Een bibliotheek toevoegen of bijwerken: in `backend/pyproject.toml`, en daarna `backend/requirements.lock` (en
`requirements-dev.lock`) opnieuw maken, zoals bovenaan dat bestand staat. De tests en de CI controleren dat de lock
bij `pyproject.toml` past.

Zoals in productie, met TimescaleDB (de CI doet dit ook): het schema komt dan uit de migraties en de tests zetten
oude metingen in gecomprimeerde chunks.

```bash
HOMEPAGE_TEST_SCHEMA=migraties HOMEPAGE_TEST_DATABASE_URL=postgresql+asyncpg://... ../.venv/bin/pytest
```

Op PostgreSQL test `tests/test_migraties_met_gegevens.py` ook een update van een oude versie (migratie 0018) met
gegevens in elke tabel. De tests van de back-upscripts slaan over zonder `pg_dump`/`pg_restore` van dezelfde of een
nieuwere versie dan de server; met `HOMEPAGE_TEST_PG_CLIENT=verplicht` (zoals in de CI) falen ze dan.

Browsertests (Playwright) tegen een lege database, met de API op 127.0.0.1:8000 en de setup-code in
`HOMEPAGE_SETUP_TOKEN`: inloggen met 2FA, bewerkmodus, elk venster in de titelbalk en de gsm-weergave.

```bash
cd e2e && npm ci && npx playwright install chromium && HOMEPAGE_SETUP_TOKEN=... npx playwright test
```
