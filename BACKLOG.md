# Backlog

Wat er nog op de plank ligt, belangrijkste eerst. Elk punt wordt een eigen PR (bovenop de vorige) met groene CI;
een afgewerkt punt krijgt [x] en het nummer van zijn PR. Is de lijst op, dan komt er een nieuwe ronde bovenaan.

Bijgehouden door Claude (thread "Bouw zelfstandig verder"). Vragen aan Jonas staan onderaan, gebundeld.

## Plugins (Jonas, 2026-12-07)

Elk punt is een plugin (aan/uit onder Instellingen → Huisstijl).

1. [x] **Huisstijl en loginscherm.** (#423)
2. [x] **Widgets, live status, webzoeken, tegels per groep, iconen raden, app installeren.** (#424-#429)
3. [x] **Cloud-apps monitoren.** (#432) Jonas checkt dit nu manueel. In één oogopslag op de homepage:
   - Cloudflare: verkeer, bedreigingen, Workers- en KV-quota, en de CrowdSec-worker;
   - Brevo: verzonden mails, bounces en het dagquotum van het gratis plan;
   - CrowdSec Console: stats en blocklists;
   - algemeen: gebruik en quota van gratis API-keys.
   Alleen read-only API-tokens die Jonas zelf invult, versleuteld opgeslagen (zoals de andere API-sleutels), nooit in
   de repo. Bouwen op wat er al is (Cloudflare-integratie, API-beheer), met widgets en Aandacht bij een bijna vol quotum.
   - Aanvulling (Jonas, 7/12): **eigen bronnen**, zoveel als hij wil ("heb zo veel accounts met gratis api keys").
     Per bron zelf in te stellen: URL en methode, headers (de key versleuteld), welk JSON-veld getoond wordt, het
     interval en een drempel voor het quotum. Eerst nakijken wat het API-venster (#22) en de eigen API-calls al kunnen.

## Ronde 34 (2026-12-01)

Tijdbestendig en robuust. Een test met een vaste datum (1 december 2026) faalde vandaag; alle tests 400 dagen later
draaien vond nog twee zulke tests en een echte bug: Aandacht crashte zodra er een punt over de nodes was.

1. [x] **Aandacht crasht bij een punt over de nodes.** (#413) Gebied `dashboard` bestond niet; nu `homepage`, en een onbekend gebied crasht nooit meer.
2. [x] **Tijdbommen in de tests.** (#414) Vaste datums relatief aan vandaag (Authentik-beheerders, domeinen).
3. [x] **TIJDREIS_DAGEN.** (#415) De backendtests alsof het later is (time-machine); `@pytest.mark.echte_klok` voor tests die de database- of schijfklok vergelijken.
4. [x] **npm run test:tijdreis.** (#416) Hetzelfde voor de frontendtests.
5. [x] **Cron en zomertijd.** (#417) Het uur dat wegvalt (02:30 eind maart): cron draait meteen na de overgang, de verwachte tijd ook.
6. [x] **Eén kapotte bron in Aandacht.** (#418) Wordt één punt "Een controle van Aandacht faalde"; de rest blijft werken.
7. [x] **Eén kapot deel in de diagnose.** (#419) Wordt `{"fout": soort}`; de rest van het bestand komt er wel.
8. [x] **Security: tests.** (#420) De tekst van een fout lekt niet via Aandacht of de diagnose.
9. [x] **e2e.** (#421) De diagnose heeft geen kapot deel en geen bronfout.
10. [x] **Docs, README en changelog.** (#422)

## Ronde 33 (2026-12-01)

De nodes nog beter in beeld: klok, schijf, VIP, en 2FA dat mislukt door een verkeerde klok.

1. [x] **Klok per node.** (#404) Hoeveel de klok van elke node afwijkt van de database; Aandacht boven 30 seconden.
2. [x] **Schijf en load per node.** (#405) De worker meldt vrije schijfruimte en load; kolommen in de tabel nodes.
3. [x] **Aandacht: schijf van een node bijna vol.** (#406) Minder dan 10 % of 2 GB vrij.
4. [x] **Welke node heeft de VIP.** (#407) Uit de sync van ClusterForge, gemarkeerd in de tabel nodes.
5. [x] **Ctrl+K: nodes.** (#408) Rechtstreeks naar Gezondheid → homepage zelf.
6. [x] **2FA-code fout en de klok loopt verkeerd.** (#409) Dan zegt het loginscherm dat het aan de klok kan liggen.
7. [x] **Security: tests.** (#410) Klok en schijf zonder vreemde waarden; niets van de node zonder login.
8. [x] **e2e.** (#411) Kolommen klok en schijf; Ctrl+K nodes.
9. [x] **Docs: de klok van een node.** (#412) NTP aanzetten (chrony of systemd-timesyncd), nakijken.
10. [x] **Docs, README en changelog.** (#412)

## Ronde 32 (2026-12-01)

Verder met het cluster van drie nodes: wie draait waar, wat gebeurde waar, en wat je bewaart.

1. [x] **Worker per node.** (#395) Elke worker meldt zich per node; de tabel *nodes* in Gezondheid toont de worker erbij.
2. [x] **Auditlog: op welke node.** (#396) Elke regel onthoudt de node die het verzoek afhandelde (migratie 0038); kolom in
   de tabel en in de CSV.
3. [x] **Gezondheid: een node vergeten.** (#397) Een node die weg is uit het cluster, meteen uit de tabel halen (vraagt 2FA).
4. [x] **⚿ → authentik: de laatste dagelijkse controle.** (#398) Wanneer en met welk resultaat.
5. [x] **Auditlog: hoe lang bewaren.** (#399) Instelbaar (30 dagen tot 10 jaar, standaard een jaar).
6. [x] **Login via Authentik mislukt: op welke node.** (#400) De foutmelding noemt de node, zodat je weet waar te kijken.
7. [x] **Security: tests.** (#401) Vergeten en bewaren alleen voor een beheerder met 2FA; geen sleutel in de nodes.
8. [x] **e2e.** (#402) Worker-kolom, node in het auditlog, bewaartermijn.
9. [x] **Draaiboek: een node toevoegen of vervangen.** (#403) Dezelfde secret.key, herstarten, nakijken in Gezondheid.
10. [x] **Docs, README en changelog.** (#403)

## Ronde 31 (2026-12-01)

Na de SSO-punten: de nodes van het cluster in één oogopslag, en wat er nog schuurde.

1. [x] **Nodes: draait elke node dezelfde versie?** (#385) Elke API meldt elk uur de inhoud van zijn code; Aandacht als een
   node na een update niet herstart werd of iets anders draait.
2. [x] **Gezondheid → homepage zelf: de nodes.** (#386) Per node versie, gestart, secret.key en client secret, laatst gemeld.
3. [x] **Diagnose: de nodes.** (#387) Het diagnosebestand bevat dezelfde tabel (zonder geheimen).
4. [x] **Elke dag het client secret nagaan.** (#388) De worker vraagt Authentik één keer per dag of het secret nog klopt
   (zoals de testknop); Aandacht als Authentik het weigert, bv. na een nieuw secret in Authentik.
5. [x] **Aandacht: redirect-URI over http.** (#389) Een login via Authentik met een http-redirect-URI terwijl het dashboard
   via https bereikt wordt.
6. [x] **Auditlog: van en tot.** (#390) Filter op datum, ook in de CSV.
7. [x] **Ctrl+K: recente zoekopdrachten wissen.** (#391) Een knopje *wis* in de rij.
8. [x] **Security: tests.** (#392) Nodes alleen voor een beheerder, nooit de sleutel zelf; datumfilter begrensd.
9. [x] **e2e.** (#393) Nodes in Gezondheid, auditlog op datum, recent wissen.
10. [x] **Docs, README en changelog.** (#394)

## SSO, van Jonas (2026-12-01)

Uit de SSO-migratie. Niet zelf uitrollen: alles via ClusterForge.

1. [x] **Authentik nu testen controleert ook het client secret.** (#382) Een token-uitwisseling met een ongeldige code:
   *invalid_client* = fout secret, *invalid_grant* = in orde. Niet alleen de discovery-URL.
2. [x] **Redirect-URI https achter NPM.** (#383) X-Forwarded-Proto van de lokale nginx respecteren, ook als uvicorn
   zonder `--proxy-headers` draait; de testknop waarschuwt bij http.
3. [x] **Client secret op alle nodes.** (#384) Elke node meldt zijn secret.key (vingerafdruk) en of hij het secret kan
   lezen; de testknop toont de nodes, Aandacht meldt een verschil.

## Ronde 30 (2026-12-01)

Het auditlog beter doorzoekbaar en meeneembaar, Ctrl+K dat onthoudt, en een ClusterForge-sync die stilvalt.

1. [x] **Auditlog: filteren op IP en gebruiker.** (#372) Wat deed dat ene IP, en wat deed die kijker? Met een kolom *wie*.
2. [x] **Auditlog als CSV.** (#373) Om te bewaren of in een rekenblad te bekijken, met dezelfde filters.
3. [x] **Auditlog sneller.** (#374) Een index op de soort (migratie 0037): filteren blijft snel met een groot log.
4. [x] **Ctrl+K onthoudt je laatste zoekopdrachten.** (#375) Leeg zoekveld: de laatste vijf, om aan te klikken.
5. [x] **Tegeldetails: adres kopiëren.** (#376) Eén knop naast het adres.
6. [x] **Aandacht: de ClusterForge-sync loopt niet meer.** (#377) Als de laatste poging al twee uur oud is (worker stil),
   niet alleen als ze mislukt.
7. [x] **Auditlog: klik op een IP of naam filtert daarop.** (#378) Zonder het over te typen. (`/api/healthz` blijft bewust
   alleen ja of nee zeggen, zonder versie.)
8. [x] **Security: tests.** (#379) CSV zonder formules (geen `=`-injectie), alleen voor een beheerder; filters begrensd.
9. [x] **e2e.** (#380) Auditlog filteren en CSV; recente zoekopdrachten in Ctrl+K.
10. [x] **Docs, README en changelog.** (#381)

## Ronde 29 (2026-12-01)

Ontkoppelen dat echt ontkoppelt, en API-tokens die je kunt beperken, vernieuwen en afremmen.

1. [x] **Authentik ontkoppelen meldt die sessies af.** (#361) Wie ontkoppelt, verwacht dat een login via dat Authentik-account
   meteen ophoudt; je eigen sessie (wachtwoord en 2FA) blijft.
2. [x] **Token beperken tot pagina's.** (#362) Een token voor een extensie op je gsm hoeft niet alles te zien: kies pagina's,
   zoals bij een kijker.
3. [x] **Token vernieuwen.** (#363) Een nieuw geheim met dezelfde naam en looptijd; het oude werkt meteen niet meer.
4. [x] **Token afremmen.** (#364) Een script in een lus: hoogstens 120 verzoeken per minuut per token, daarna 429.
5. [x] **Minder verkeer voor scripts.** (#365) `ETag` op de stand van de tegels: wie elke minuut vraagt en niets veranderde,
   krijgt 304.
6. [x] **Aandacht: token al 90 dagen niet gebruikt.** (#366) Wat niemand gebruikt, trek je beter in.
7. [x] **Tokennaam uniek per account.** (#367) Twee tokens *firefox* zijn niet uit elkaar te houden.
8. [x] **Voorbeelden in docs/api.md.** (#368) Een shellscript en een stukje JavaScript voor een extensie.
9. [x] **Security: tests.** (#369) Pagina-beperking ook op history en favorieten; vernieuwen vraagt een verse 2FA; afremmen per
   token, niet per IP.
10. [x] **e2e.** (#370) Token vernieuwen en beperken in ⚿.
11. [x] **Docs, README en changelog.** (#371)

## Ronde 28 (2026-12-01)

Je eigen login blijft het vangnet (SSO-principe), en API-tokens beter in beeld: wanneer ze vervallen, van waar ze komen
en wie ze heeft.

1. [x] **Authentik plat: niet doorsturen.** (#351) Antwoordt Authentik niet, dan stuurt het loginscherm van buitenaf je er niet
   heen maar zegt het dat en toont het meteen je eigen login (hoogstens één poging per 30 s).
2. [x] **Aandacht: niemand kan nog lokaal als beheerder aanmelden.** (#352) Met Authentik aan, maar geen beheerder met
   wachtwoord en 2FA: valt Authentik weg, dan kan niemand nog iets beheren.
3. [x] **Aandacht: API-token vervalt binnenkort.** (#353) Een week vooraf, zodat een extensie niet ongemerkt stopt.
4. [x] **Melding: token vanaf een nieuw IP.** (#354) Zoals bij een login vanaf een nieuw IP.
5. [x] **Beheerder ziet alle tokens.** (#355) In ⚿ → API-tokens ook die van andere accounts, en kan ze intrekken.
6. [x] **Curl-voorbeeld bij een nieuw token.** (#356) Meteen te kopiëren, met het adres van dit dashboard.
7. [x] **Wat een token mag lezen, op één plek.** (#357) In docs/api.md, met een test die elk adres met een token probeert.
8. [x] **Security: tests.** (#358) Token van een verwijderd account, intrekken door een beheerder in de audit, de
   Authentik-check volgt geen omleiding.
9. [x] **e2e.** (#359) Authentik plat op het loginscherm; curl-voorbeeld en tokens van iedereen.
10. [x] **Docs, README en changelog.** (#360)

## Ronde 27 (2026-12-01)

Aanmelden zonder Authentik ook voor scripts (SSO-principe), groepen die te veel rechten geven, en de certificaatdrempel
overal.

1. [x] **API-tokens, alleen lezen.** (#341) `Authorization: Bearer hp_…` voor extensies en scripts: ziet wat een kijker
   ziet, alleen GET, sha256 in de database, migratie 0035.
2. [x] **API-tokens beheren in ⚿.** (#342) Maken (verse 2FA, één keer zichtbaar, optioneel vervaldatum), laatst gebruikt,
   intrekken.
3. [x] **Aandacht: Authentik-groep naar een beheerder.** (#343) OIDC of forward-auth: iedereen in die groep is dan die
   beheerder.
4. [x] **Certificaatbadge volgt de drempel.** (#344) Oranje vanaf `cert_days` van de check.
5. [x] **Certificaat in de details en op de tegel volgt de drempel.** (#345)
6. [x] **Sneltoetsen.** (#346) Pijltjes in Ctrl+K, `-#tag`, `is:down` en *naar de inhoud* in het overzicht (?).
7. [x] **Nachtrust zichtbaar.** (#347) Het meldingencentrum zegt wanneer alleen rood meteen komt.
8. [x] **Security: tokens.** (#348) Vervallen bij accountherstel en 2fa-reset; een token maakt geen tokens; een kijker
   ook niet; fout token afgeremd.
9. [x] **e2e.** (#349) Token maken, lezen, intrekken; sneltoetsen.
10. [x] **Docs, README en changelog.** (#350)

## SSO-principe (Jonas, 2026-12-01)

Authentik is een toevoeging, geen vervanging: lokale login (wachtwoord + 2FA) blijft altijd werken, en SSO maakt of
koppelt nooit vanzelf een account.

- [x] **Forward-auth koppelt niet meer vanzelf op dezelfde naam.** Alleen de lijst naam=account of een groep; een
  geweigerde naam koppel je in ⚿ → forward-auth met één knop. Wie al op dezelfde naam binnenkwam, wordt bij de update een
  expliciete koppeling (migratie 0034), zodat niemand buitenvalt.
- [x] **Eigen login is een gewone keuze.** Het loginscherm noemt het niet meer "noodweg"; een test bewaakt dat
  wachtwoord + 2FA werkt met OIDC en forward-auth aan, thuis en van buitenaf, in elke stand van aanmelden.
- [x] **Docs:** het principe in docs/authentik.md. (alle drie #333)

## Ronde 26 (2026-12-01)

Rust 's nachts, een eigen certificaatdrempel, en het dashboard bruikbaar met een schermlezer en het toetsenbord.

1. [x] **ntfy: nachtrust.** (#330) Tussen twee uren (bv. 23 tot 7) alleen rood meteen; oranje wacht op de samenvatting.
2. [x] **Web Push volgt de nachtrust.** (#331) Dezelfde uren ook voor meldingen op de gsm: 's nachts alleen rood.
3. [x] **Checks: certificaatdrempel per check.** (#332) Hoeveel dagen vooraf *Aandacht* waarschuwt (standaard 14), per tegel, zoals
   de drempel per monitor in Uptime Kuma.
4. [x] **Toegankelijkheid: storingen voorlezen.** (#334) Een tegel die down gaat of herstelt, wordt via een `aria-live`-regio
   gemeld aan een schermlezer.
5. [x] **Toegankelijkheid: de stand als tekst.** (#335) Ook *werkt* staat (onzichtbaar) op de tegel, zodat de stand niet alleen
   een kleur is.
6. [x] **Toegankelijkheid: pijltjes in Ctrl+K.** (#336) ↓ vanuit het zoekveld naar de resultaten, ↑/↓ ertussen, Escape terug.
7. [x] **Security: nachtrust en drempel gevalideerd.** (#337) Foute uren of dagen geven 422; een kijker kan ze niet wijzigen (test).
8. [x] **Toegankelijkheid: "naar de inhoud".** (#338) Een link die bij Tab als eerste verschijnt en de kopbalk overslaat.
9. [x] **Tests: e2e.** (#339) Pijltjes in Ctrl+K en de link naar de inhoud.
10. [x] **Docs, README en changelog.** (#340)

## Ronde 25 (2026-12-01)

Zoeken op de stand van een tegel, homepage.dev-bladwijzers en Dashy als export, en tokens die nooit verlopen.

1. [x] (#320) **Zoeken: `is:down` en co.** In Ctrl+K `is:down`, `is:up`, `is:onderhoud`, `is:pauze` en `is:zondercheck`, ook samen met
   `#tag` (zoals de filters van GitHub); na `is:` staan ze om aan te klikken.
2. [x] (#321) **Import: `bookmarks.yaml` van homepage.dev.** Naast `services.yaml` ook de bladwijzers (groepen met links, `abbr`, `href`,
   `icon`).
3. [x] (#322) **Export als `conf.yml` van Dashy.** Zoals de export voor homepage.dev: sections met items en `statusCheck`, zonder
   geheimen.
4. [x] (#323) **SSO: API-tokens zonder vervaldatum in Authentik.** Tokens (API en app-wachtwoorden) die nooit verlopen, in het mini
   dashboard, in het oranje.
5. [x] (#324) **Statuspagina: storing in de titel.** Bij een storing heet het tabblad *(1 storing) Thuis*, bij onderhoud
   *(onderhoud) Thuis*: zichtbaar in een vastgezet tabblad zonder te kijken.
6. [x] (#325) **ClusterForge: herstart en updates als tag.** Een node die een herstart nodig heeft of security-updates wacht, krijgt
   `#herstart` of `#updates`, zodat je ze in één keer vindt (en in onderhoud zet).
7. [x] (#326) **Security: de Dashy-export en de bladwijzer-import.** Geen headers, webhooks, notities of SNMP-community in de export;
   alleen http(s)-links uit de bladwijzers (tests).
8. [x] (#327) **Hulp in Ctrl+K.** `help` toont kort (met voorbeelden om aan te klikken) wat `#tag`, `-#tag`, `is:` en `?zoekterm` doen.
9. [x] (#328) **Tests: e2e.** `is:down` en de hulp in Ctrl+K.
10. [x] (#329) **Docs, README en changelog.**

## Ronde 24 (2026-12-01)

Tags beheren (hernoemen, weghalen, uitsluiten, exporteren), Homer als bron, en open apps in Authentik.

1. [x] (#310) **Tag hernoemen of weghalen.** In Ctrl+K bij `#tag`: *hernoemen…* en *tag weghalen* voor alle tegels in één keer (een
   versie, dus terug te zetten). Tags die ClusterForge zet, blijven.
2. [x] (#311) **Export van één tag.** *Exporteren* kan ook alleen de tegels met een tag (`?tag=media`), bv. om ze naar een andere
   homepage over te zetten.
3. [x] (#312) **Import uit Homer.** `config.yml` van Homer: de groepen onder `services` met naam, URL, logo of icoon, subtitle en tag.
4. [x] (#313) **SSO: apps zonder beleid in Authentik.** Een applicatie zonder policy, groep of gebruiker eraan is open voor elke
   gebruiker van Authentik; in het mini dashboard, in het oranje.
5. [x] (#314) **Zoeken: `-#tag` sluit uit.** `#media -#test` toont de mediategels die geen test zijn.
6. [x] (#315) **ClusterForge: rol van een node als tag.** primary, replica, ...: zo toont `#primary` na een failover meteen de
   nieuwe.
7. [x] (#316) **Bug/security: een foute tag.** Onderhoud of hernoemen met een tag van meer dan 32 tekens of met vreemde tekens
   geeft een duidelijke 422; een kijker kan geen van beide (test).
8. [x] (#317) **Statuspagina: tegels van een tag weer uitvinken.** Naast *alle met die tag kiezen* ook *uitvinken*.
9. [x] (#318) **Tests: e2e.** Tag hernoemen en weghalen in Ctrl+K, en `-#tag`.
10. [x] (#319) **Docs, README en changelog.**

## Ronde 23 (2026-12-01)

Tags aan het werk zetten (onderhoud, statuspagina), Glance als bron, en wat bij terugzetten terugkomt.

1. [x] (#300) **Onderhoud per tag.** Zoek op `#tag` en zet alle tegels met die tag in één keer in onderhoud (zoals per groep),
   met dezelfde 2FA-vraag als het stillegging is.
2. [x] (#301) **Versies: wat terugzetten doet.** Vóór het terugzetten toont de vraag wat er verandert t.o.v. nu (tegels die
   terugkomen, verdwijnen, ...).
3. [x] (#302) **Statuspagina: tegels per tag.** In de instellingen van de statuspagina alle tegels met een tag in één keer
   toevoegen.
4. [x] (#303) **Import uit Glance.** `glance.yml`: de widgets *monitor* (sites met checks) en *bookmarks* (links), per pagina.
5. [x] (#304) **ClusterForge: omgeving als tag.** De omgeving van een cluster (prod, test, ...) als tag op de cluster- en
   nodetegels.
6. [x] (#305) **SSO: providers zonder app in Authentik.** Een provider die aan geen applicatie hangt (vergeten of half
   opgeruimd) in het mini dashboard.
7. [x] (#306) **Bug: tags met een spatie.** `#media server` zoekt nu op tag *media* en tekst *server*; een tag met een spatie
   is te vinden als `#media_server` (en zo vult de lijst hem ook in).
8. [x] (#307) **Performance: een ClusterForge-sync zonder wijziging schrijft niets.** Test die de UPDATE's telt.
9. [x] (#308) **Tests: e2e.** Onderhoud voor een tag, en de vraag bij terugzetten met de wijzigingen.
10. [x] (#309) **Docs, README en changelog.**

## Ronde 22 (2026-12-01)

Verder met tags, versies die tonen wat er veranderde, en Homarr als bron om over te stappen.

1. [x] (#290) **Versies: wat veranderde.** Bij elke versie een samenvatting t.o.v. de vorige: tegels erbij, weg, hernoemd,
   verplaatst, andere URL, check of tags (zoals de geschiedenis van Homarr en Dashy's config-diff).
2. [x] (#291) **Zoeken: alle tags.** Alleen `#` in het zoekveld toont alle tags met hun aantal; klikken zoekt erop.
3. [x] (#292) **Details: tag aanklikken.** Een tag in de details zoekt meteen op `#tag`.
4. [x] (#293) **ClusterForge: tags van een node.** De tags die een node in ClusterForge heeft, komen ook op zijn tegel.
5. [x] (#294) **Import uit Homarr.** De config (JSON) van Homarr: apps met naam, URL, icoon en statuscheck, in hun
   categorieën.
6. [x] (#295) **HTTP: woord hoofdlettergevoelig.** Een optie zoals Kuma (daar is het woord altijd hoofdlettergevoelig); de
   Kuma-import zet ze aan.
7. [x] (#296) **SSO: blueprints in Authentik.** Blueprints met een fout (status error) in het mini dashboard, in het oranje.
8. [x] (#297) **Bug/security: een import neemt geen ClusterForge-merken over.** `cf_beheer`, `cf_tags` en de andere
   `cf_`-sleutels uit een oude export maken een tegel niet stil "beheerd" (dubbels of weggehaald bij de sync).
9. [x] (#298) **Tests: e2e.** `#` toont de tags, een tag in de details aanklikken zoekt erop, en de samenvatting in Versies.
10. [x] (#299) **Docs, README en changelog.**

## Ronde 21 (2026-12-01)

Tags op tegels (Uptime Kuma, Dashy en Homarr kennen ze; hier nog niet), en de laatste velden van Kuma.

1. [x] (#280) **Tags op tegels.** Per tegel labels (media, kritiek, kelder): in het formulier, bij dupliceren, in de export en
   import en in de versies. Migratie 0033.
2. [x] (#281) **Zoeken op tag.** `#media` in het zoekveld bovenaan en in Ctrl+K toont de tegels met die tag; de tags staan
   als kleine labels bij de tegel in de details.
3. [x] (#282) **Import: tags uit Kuma en Dashy.** De tags van een Kuma-monitor (naam of naam:waarde) en de `tags` van een
   item in Dashy komen mee.
4. [x] (#283) **ClusterForge: tags op de beheerde tegels.** `clusterforge` en de slug van het cluster, zodat `#clusterforge`
   alles van ClusterForge toont.
5. [x] (#284) **Ping: pakketgrootte.** Zoals Kuma (packetSize): grotere pakketten vinden een MTU-probleem. Ook uit de
   Kuma-import, samen met het aantal pings (Kuma 2.0) en de poort van een DNS-monitor.
6. [x] (#285) **SSO: imitaties en policy-fouten in Authentik.** Een beheerder die zich als iemand anders aanmeldt
   (`impersonation_started`) en fouten in policies of property mappings komen in de tabel *verdacht en fouten*.
7. [x] (#286) **Security: tags blijven binnen.** Tags gaan niet naar de statuspagina, de badges of de Atom-feed, en een kijker
   ziet en vindt alleen tags van de pagina's die hij mag zien (test).
8. [x] (#287) **Performance: zoeken op tag zonder extra vraag.** De tags zitten al in `/api/layout`: het zoekveld filtert
   in de browser; een test eist dat de layout niet groter wordt dan nodig (geen lege lijsten in de export).
9. [x] (#288) **Tests: e2e voor tags.** Een tag geven in het formulier, opslaan, en met `#tag` in het zoekveld terugvinden.
10. [x] (#289) **Docs, README en changelog.**

## Ronde 20 (2026-12-01)

De rest van een HTTP-monitor van Uptime Kuma, en nog wat SSO, ClusterForge en opruimwerk.

1. [x] (#270) **JSON-pad zoals Kuma en Gatus.** `$.data.status` en `items[0].naam` werken nu niet (alleen `data.status`);
   en de Kuma-import neemt het pad en de verwachte waarde van een json-query-monitor over (nu: een kale HTTP-check).
2. [x] (#271) **HTTP: PUT, PATCH, DELETE en OPTIONS.** Kuma kent elke methode; hier alleen GET, HEAD en POST. Een body mag
   ook bij PUT, PATCH en DELETE.
3. [x] (#272) **Kuma-import: de rest van een HTTP-monitor.** Body (JSON, form of tekst), headers, time-out, geen
   doorverwijzingen volgen (maxredirects 0), sneller opnieuw bij twijfel (retryInterval) en herinneringen
   (resendInterval). De melding bij een verlopend certificaat staat hier al standaard aan (in Kuma standaard uit).
4. [x] (#273) **Security: wat niet meekomt uit Kuma, zegt de voorvertoning.** Aanmelding (basic auth, NTLM, OAuth, mTLS) en
   headers met een geheim komen niet mee: dat staat bij de tegel in de voorvertoning, in plaats van stil weg te vallen.
5. [x] (#274) **Check: cache-buster.** Zoals Kuma 2.0: een willekeurige parameter achter het adres, zodat een cache (Cloudflare,
   NPM) geen oude pagina geeft. Ook uit de Kuma-import.
6. [x] (#275) **SSO: verdachte verzoeken in Authentik.** In het mini dashboard: verdachte verzoeken, configuratiefouten en
   uitzonderingen van de laatste 24 uur (de events `suspicious_request`, `configuration_error` en
   `system_exception`), oranje als er zijn.
7. [x] (#276) **ClusterForge: alles in Aandacht op een rij.** `docs/clusterforge.md` met een tabel van elk punt dat ClusterForge
   in ! Aandacht kan zetten (sync, nodes, failovers, SOC, onbeschermd, incidenten), en een test die eist dat elk in de
   tabel staat.
8. [x] (#277) **Bugs: ruff C4 en SIM.** Overbodige list()/dict()-aanroepen en omslachtige if's, en de regels aan in CI.
9. [x] (#278) **Tests: ruff PT.** De pytest-stijlregels voor de tests (raises zonder match, parametrize met een tekst, ...).
10. [x] (#279) **Docs, README en changelog.** docs/checks.md (methodes, JSON-pad, cache-buster), docs/overstap-kuma.md (wat er
    van een HTTP-monitor meekomt).

## Ronde 19 (2026-12-01)

Badges en de laatste stukjes van Uptime Kuma.

1. [x] **Badge: certificaat.** Zoals Kuma (cert-exp): hoeveel dagen het certificaat van de tegel nog geldt, groen,
   oranje onder 14 dagen, rood onder 3.
2. [x] **Badge: periode.** Uptime over `?dagen=1`, `7` of `30` en responstijd over `?uur=1` of `24` (Kuma: duration).
3. [x] **Badge: eigen label.** `?label=` vervangt de naam van de tegel op de badge (Kuma: label).
4. [x] **SNMP v1.** Naast v2c: oude printers en UPS'en spreken alleen v1.
5. [x] **Kuma-import: GameDig-servers.** Een GameDig-monitor voor een Source-spel (Counter-Strike, TF2, Garry's Mod,
   Rust, ARK, ...) wordt een gameserver-check, niet langer een link zonder check.
6. [x] **Formulier: soorten in groepen.** De lijst is lang geworden: web, netwerk, databases, berichten, spellen en
   toestellen, overig.
7. [x] **Tests: nu testen voor elk soort.** De knop *nu testen* geeft voor elk soort check een nette fout tegen een
   dichte poort, nooit een 500.
8. [x] **Docs: badges.** docs/statuspagina.md en docs/api.md met de nieuwe badge en de parameters.
9. [x] **Statuspagina-instellingen: alle badges.** De lijst met badge-adressen om te kopiëren toont ook de
   certificaatbadge.
10. [x] **README en changelog.**

## Ronde 18 (2026-12-01)

Verder richting Uptime Kuma 2.0: de soorten checks die daar nog wel bestaan.

1. [x] **DNS: SRV, CAA, PTR en SOA.** Kuma kent die records; de DNS-check nu alleen A, AAAA, CNAME, MX, TXT en NS.
2. [x] **RabbitMQ-check.** AMQP 0-9-1: de server antwoordt op de protocolkop met Connection.Start (bereikbaar, met de
   versie als notitie). Poort 5672.
3. [x] **SQL Server-check.** TDS PRELOGIN: de server antwoordt met zijn versie. Poort 1433.
4. [x] **Kafka-check.** ApiVersions: een broker die antwoordt, is bereikbaar. Poort 9092.
5. [x] **Gameserver-check (Steam/Source).** A2S_INFO over UDP, met de challenge; notitie met spelers en map. Poort 27015.
6. [x] **SNMP-check.** v2c GET van sysUpTime (of een eigen OID), met community; de community gaat niet mee in een
   export en is niet zichtbaar voor kijkers.
7. [x] **Kuma-import: de nieuwe soorten.** sqlserver, rabbitmq, kafka-producer, snmp, steam en de DNS-records worden
   een check van het juiste type, in plaats van een tcp-check of niets.
8. [x] **Tests: rommel als antwoord.** Elk protocol krijgt een afgebroken of onzinnig antwoord: altijd een duidelijke
   fout, nooit een crash of "Interne fout".
9. [x] **UX: wat telt als bereikbaar.** Onder het type in het formulier één regel per protocol (bv. "MySQL: de server
   stuurt zijn handshake; een login-fout telt als draait").
10. [x] **Docs: per protocol.** Tabel in docs/checks.md met poort, wat er gevraagd wordt en wat bereikbaar betekent;
    README bijgewerkt.

## Ronde 17 (2026-12-01)

1. [x] **Bug: omgekeerd keert geen instelfout om.** Een omgekeerde check zonder doel of met een fout doel is nu groen;
   een instelfout moet een fout blijven.
2. [x] **UX: de laatste webhook-fout in het mini dashboard.** Lukt de webhook van een check niet, dan zie je bij de
   tegel wanneer en waarom.
3. [x] **Aandacht: een webhook die blijft falen.** Een webhook die al een uur faalt, staat in ! Aandacht.
4. [x] **Performance: webhooks tegelijk.** Eén trage webhook (time-out 10 s) houdt de andere niet meer op.
5. [x] **Ontbrekende feature: MongoDB-check.** Zoals Kuma: een `hello` zonder login.
6. [x] **Kuma-import: meldingen per monitor.** Een ntfy-melding in Kuma wordt *ook meteen via ntfy*, een webhook,
   Discord of Slack wordt de webhook van de check.
7. [x] **Tests: protocollen met TLS.** Redis, MQTT en wss:// tegen een lokale TLS-server (certificaat, insecure).
8. [x] **Statuspagina: responstijd.** Naast de uptime de gemiddelde responstijd van 24 uur, als je dat aanzet.
9. [x] **Docs: Uptime Kuma vervangen.** De README en docs/checks.md met de nieuwe soorten, omgekeerd en meldingen per
   check.
10. [x] **Security: geen webhook naar link-local.** Een webhook naar 169.254.x.x (metadata van een cloud) of naar het
    dashboard zelf wordt geweigerd.

## Ideeën van Jonas (2026-11-30), eerst

Wat al bestaat, staat erbij; alleen wat ontbreekt wordt gebouwd.

J1. [x] (#84) **Eén persoonlijk startscherm met zoeken over alle apps.** Bestaat: Ctrl+K zoekt over tegels, vensters en
   acties. Ontbreekt: een zoekveld bovenaan de pagina zelf (ook op de gsm, zonder toetsenbord), dat tegels van alle
   pagina's live filtert en met Enter de eerste opent, en per gebruiker een rij favorieten bovenaan.
J2. [x] (#85) **Tegels met live info in plaats van alleen up/down.** Bestaat: mini-dashboards voor Proxmox, PBS, AdGuard,
   NPM, OPNsense, Home Assistant, Zabbix, ClusterForge, *arr, Plex, Jellyfin, SABnzbd, ... Ontbreekt: downloadclients
   (qBittorrent, Transmission, NZBGet: actief, snelheid, wachtrij), en op elke tegel van een CT/VM de laatste
   back-up uit PBS en open alarmen uit Zabbix, ook zonder eigen integratie. Gedaan: ⛁ back-up op de tegel,
   qBittorrent/NZBGet/pyLoad. Transmission niet (vraagt een sessie-header die de koppelingen nog niet kennen).
J3. [x] (#86) **Tegels vanzelf uit NPM en ClusterForge, dode tegels vanzelf weg.** Bestaat: ClusterForge maakt en
   archiveert zijn tegels; NPM meldt nieuwe proxy hosts en importeren kan met de hand. Ontbreekt: een nieuwe proxy
   host in NPM wordt vanzelf een tegel (opt-in, in een groep "Nieuw"), en een tegel die al N dagen down is gaat
   vanzelf naar het archief (opt-in, met melding), zodat Tegels opruimen alleen het archief nog moet wissen.
J4. [x] (#87) **Gsm-vriendelijke weergave als PWA.** Bestaat: installeerbare PWA, mobiele lay-out, web push. Ontbreekt:
   een compacte lijstweergave op de gsm (naam, status, ms op één regel, groepen inklapbaar), het zoekveld uit J1
   bovenaan, en snelkoppelingen in het app-icoon (Aandacht, Meldingen, Zoeken).

## Ronde 16 (2026-12-01)

1. [x] **Bugs: ruff LOG, PIE en RSE.** Vooral `log.exception` buiten een except (dan staat er een lege stacktrace in de
   log); de rest is opruimen.
2. [x] **SSO: accounts zonder tweede factor in Authentik.** Het mini dashboard toont welke actieve accounts geen
   authenticator (TOTP, WebAuthn, ...) hebben.
3. [x] **ClusterForge: open incidenten in Aandacht.** Een cluster met een open incident van niveau hoog of kritiek
   staat in Aandacht, met het cluster en het aantal.
4. [x] **Ontbrekende feature: exporteren naar homepage.dev.** De pagina's als `services.yaml` van homepage.dev, om
   tegels te delen met wie dat gebruikt.
5. [x] **UX: zoeken in de voorvertoning.** Een zoekveld boven een lange voorvertoning (bv. honderden bladwijzers).
6. [x] **Security: export in de auditlog.** Elke export (alles, een pagina of homepage.dev) komt in de auditlog.
7. [x] **Tests: iconen.** Unit tests voor `icons.js`: mdi-, si-, sh-, dashboard-icons en adressen.
8. [x] **UX: het icoon in de voorvertoning.** Elke tegel in de voorvertoning toont zijn icoon, zodat je ziet of het
   klopt.
9. [x] **Performance: de check van de Authentik-tegel tegelijk.** De check (elke minuut) doet vier vragen na elkaar;
   nu tegelijk.
10. [x] **Docs: importeren en exporteren bijwerken.** Export naar homepage.dev, zoeken en iconen in de voorvertoning.

## Ronde 15 (2026-12-01)

1. [x] (#226) **Ontbrekende feature: bladwijzers importeren.** Het HTML-bestand dat Firefox, Chrome en Edge exporteren: mappen
   worden groepen, bladwijzers tegels.
2. [x] (#227) **Importeren: tegels die al bestaan.** De voorvertoning markeert tegels waarvan het adres al op het dashboard
   staat en vinkt ze standaard uit, zodat een tweede import geen dubbels maakt.
3. [x] (#228) **UX: na het importeren naar de nieuwe pagina.** Na een import opent de pagina waar de tegels kwamen.
4. [x] (#229) **SSO: beheerders in Authentik.** Het mini dashboard toont wie beheerder (superuser) is en welke actieve
   accounts al 90 dagen niet inlogden.
5. [x] (#230) **Performance: het mini dashboard van Authentik tegelijk ophalen.** Een tiental vragen na elkaar wordt
   tegelijk (met een grens), zodat het venster sneller opent.
6. [x] (#231) **ClusterForge: onbeschermde nodes in Aandacht.** Meldt het SOC nodes zonder bescherming (CrowdSec of
   firewall), dan een punt in Aandacht.
7. [x] (#232) **Bugs: ruff PERF en TRY400.** Kleine prestatiefouten en `log.error` in een except die de stacktrace verliest.
8. [x] (#233) **Tests: e2e voor Dashy en export pagina.** Een conf.yml van Dashy importeren, en een pagina exporteren en weer
   importeren.
9. [x] (#234) **Docs: elke instelling van een integratie gedocumenteerd.** Een test dat elke `config_help`-sleutel in
   `docs/integraties.md` staat, en de ontbrekende aanvullen. (Alles stond er al; nu bewaakt een test het.)
10. [x] (#235) **Docs: Authentik-rechten bijwerken.** De rechtentabel en de tegelsectie in `docs/authentik.md` volgen nr. 4 en 5.

## Ronde 14 (2026-12-01)

1. [x] (#216) **Bugs: ruff BLE.** Elke `except Exception` nakijken: waar een fout stil verdwijnt, loggen of nauwer vangen.
2. [x] (#217) **Bugs: ruff RUF012.** Lijsten en dicts als standaard op een klasse worden door alle objecten gedeeld: nakijken
   of er een wordt aangepast, en ze als ClassVar of tuple vastleggen. (Gevonden: nergens aangepast; nu ClassVar.)
3. [x] (#218) **Opruimen: ruff RUF100.** Ongebruikte `noqa` weghalen en de regel aanzetten, zodat er geen verouderde
   uitzonderingen blijven staan.
4. [x] (#219) **Ontbrekende feature: importeren uit Dashy.** De `conf.yml` van Dashy (sections met items) wordt pagina's,
   groepen en tegels, met de statuscheck van Dashy als HTTP-check.
5. [x] (#220) **UX: één pagina exporteren.** Naast de hele export ook één pagina, om ze te delen of te verhuizen.
6. [x] (#221) **SSO: mislukte taken in Authentik.** Systeemtaken van Authentik die mislukken (bv. een LDAP-sync of het
   opruimen) in het mini dashboard en in het oranje; oude en nieuwe versies van Authentik.
7. [x] (#222) **ClusterForge: een melding als het beveiligingsniveau verandert.** Naast Aandacht: een melding (en push bij
   kritiek) als het SOC-niveau stijgt of weer daalt.
8. [x] (#223) **Tests: e2e voor de importgrens.** Een te groot bestand geeft de fout in het importvenster, en er komt niets.
9. [x] (#224) **Docs: importeren.** `docs/importeren.md`: alle formaten (homepage.dev, eigen export, Kuma, Dashy), de grenzen
   en het uitvinken in de voorvertoning.
10. [x] (#225) **UX: een hele groep uitvinken in de voorvertoning.** Een vinkje bij de groep zet al zijn tegels aan of uit.

## Ronde 13 (2026-12-01)

Eerst nakijken of het al bestaat; bestaat het, dan staat dat erbij en komt er iets anders in de plaats.

1. [x] (#206) **SSO: de laatste geslaagde logins in Authentik.** In het mini dashboard de laatste 10 logins: wie, wanneer en
   van welk IP. Zo zie je een login op een vreemd uur of van een vreemd adres.
2. [x] (#207) **SSO: waar de mislukte logins vandaan komen.** Per IP het aantal mislukte logins van de laatste 24 uur (de 5
   grootste), zodat je ziet of het één adres is dat blijft proberen.
3. [x] (#208) **ClusterForge: een verhoogd beveiligingsniveau in Aandacht.** Staat het beveiligingsoverzicht (SOC) van
   ClusterForge op verhoogd of kritiek, dan een punt in Aandacht, met de reden.
4. [x] (#209) **Bugs: ruff DTZ.** Datums zonder tijdzone opsporen (now() zonder tz, strptime zonder %z) en rechtzetten waar
   het een verkeerde tijd kan geven. (Gevonden: geen echte fout. Lokale tijd bewust in cron, ZFS-scrub, ics; nu expliciet
   met astimezone() of een noqa met reden. DTZ staat aan in CI.)
5. [x] (#210) **Bugs: ruff PLW.** Een variabele die zichzelf toekent, een lusvariabele die overschreven wordt: nakijken en
   oplossen wat echt fout kan gaan. (Gevonden: geen echte fout; twee overbodige lambda's en een dubbele toekenning opgeruimd. PLW staat aan,
   behalve global voor caches en het normaliseren van een lusvariabele.)
6. [x] (#211) **UX: een bestand in het importvenster slepen.** Een bestand op het tekstvak laten vallen, in plaats van eerst
   *bestand kiezen*.
7. [x] (#212) **Security: een grens op importeren.** Een import van tienduizenden tegels kan het dashboard traag maken: een
   grens op het aantal tegels per import, met een duidelijke fout.
8. [x] (#213) **Docs: de rechten van het Authentik-token.** In `docs/authentik.md` een tabel: welk recht, en wat de tegel
   ermee toont. Zonder een recht valt alleen dat deel weg.
9. [x] (#214) **Test: alle soorten monitors van Kuma.** Een test die elke soort van Uptime Kuma door de import haalt: welke een
   check worden en welke wegvallen, zodat er niets onverwacht verdwijnt.
10. [x] (#215) **UX: in de voorvertoning kiezen wat je importeert.** Per tegel een vinkje: wat je uitvinkt, komt niet mee.

## Ronde 12 (2026-12-01)

Eerst nakijken of het al bestaat; bestaat het, dan staat dat erbij en komt er iets anders in de plaats.

1. [x] (#196) **SSO: de laatste mislukte logins in Authentik.** In het mini dashboard van de Authentik-tegel een tabel met de
   laatste 10 mislukte logins: wanneer, welke gebruikersnaam en van welk IP. Zo zie je meteen of de drempel van
   ronde 11 een aanval is of iemand die zijn wachtwoord vergat.
2. [x] (#197) **SSO: certificaten in Authentik die verlopen.** Authentik bewaart certificaten (voor de outposts, SAML, OIDC).
   Verloopt er een binnen 30 dagen, dan een veld op de tegel en een punt in Aandacht, zoals Tokenverval.
3. [x] (#198) **ClusterForge: de nodes in het mini dashboard van een cluster.** Een tabel met de nodes van het cluster:
   online, status, rol, updates en herstart, met een link naar de node in ClusterForge.
   (Eerst gepland: een node die lang offline is in Aandacht. Dat bestond al: de nodetegel is dan down, en een tegel
   die down is staat in Aandacht met "al ...", behalve in onderhoud.)
4. [x] (#199) **SSO: de apps in Authentik.** In het mini dashboard een tabel met de applicaties in Authentik: naam, provider
   (proxy, OIDC, SAML, LDAP) en de link. Zo zie je welke apps achter de login zitten.
   (Eerst gepland: een DNS-check met een verwacht antwoord. Dat bestond al via `expect`.)
5. [x] (#200) **UX: een voorvertoning bij de Kuma-import.** Voor het bewaren: welke tegels erbij komen, met welke check, en
   welke monitors overgeslagen worden en waarom.
6. [x] (#201) **Security: ruff S (bandit).** De security-regels van ruff aanzetten en nakijken: subprocess, tempfiles, hashes,
   XML, ... Echte problemen oplossen, de rest met uitleg uitzetten.
   (Eerst gepland: inlogpogingen per IP beperken. Dat bestond al.)
7. [x] (#202) **Performance: de outposts van Authentik tegelijk.** De Authentik-tegel vraagt de gezondheid van elke outpost
   na elkaar op; tegelijk (met een grens) is sneller bij veel outposts.
   (Eerst gepland: gzip in nginx. Dat stond al aan.)
8. [x] (#203) **Docs: de nieuwe checks.** `docs/checks.md` bijwerken met pakketverlies, de header-check en de CSV van de
   geschiedenis. (Pakketverlies en de header-check stonden er al; erbij: de CSV en een tabel met alle velden.)
9. [x] (#204) **Test: elk veld van een check staat in de docs.** Een test die eist dat elk veld van CheckIn in
   `docs/checks.md` staat, zoals de test voor de integraties.
10. [x] (#205) **Test: e2e voor de Kuma-import.** Een Kuma-back-up importeren in de browser geeft de tegels met hun checks.

## Ronde 11 (2026-12-01)

1. [x] (#185) **Overstap: een back-up van Uptime Kuma importeren.** Het JSON-bestand uit Kuma (Settings → Backup → Export)
   wordt tegels met checks: http, keyword, port, ping, dns en push (die krijgt een nieuw push-adres). Zo gaat Kuma
   uit zonder alles over te tikken.
2. [x] (#186) **Security: Permissions-Policy.** nginx stuurt ook `Permissions-Policy` (geen camera, microfoon, locatie, ...),
   naast de CSP en de andere headers.
3. [x] (#189) **Check: een verwachte header.** Een HTTP-check kan ook nakijken dat een header een waarde bevat (bv.
   `server` bevat `nginx`, of `x-authentik-...`), zoals de header-conditie van Gatus.
4. [x] (#190) **UX: de geschiedenis van een tegel als CSV.** In de details een link *CSV* met tijd, status, ms en fout van de
   gekozen periode, om in een rekenblad te openen.
5. [x] (#192) **ClusterForge: een VIP die blijft wisselen.** Drie of meer failovers van hetzelfde cluster in 24 uur: dan staat
   het in Aandacht ("VIP van X wisselde 4 keer"), want dan klopt er iets niet met keepalived of het netwerk.
   (Eerst gepland: een node in onderhoud. Dat bestond al sinds ronde 5 nr. 2.)
6. [x] (#193) **SSO: drempels voor mislukte logins.** De Authentik-tegel wordt rood vanaf een instelbaar aantal mislukte
   logins in 24 uur (standaard 25, een mogelijke aanval), oranje daaronder. (Eerst gepland: een verouderde outpost.
   Dat toonde de tegel al sinds ronde 9 nr. 1.)
7. [x] (#194) **Bugs: ruff ASYNC.** Blokkerende calls in async-code (open(), time.sleep, subprocess) opsporen met de
   ASYNC-regels en oplossen wat echt blokkeert.
8. [x] (#188) **Docs: overstappen van Uptime Kuma.** `docs/overstap-kuma.md`: exporteren, importeren, wat er meekomt en wat
   niet, en de push-adressen in je scripts vervangen.
9. [x] (#187) **Test: de security-headers van nginx.** Een test die `deploy/nginx-headers.conf` leest en eist dat CSP,
   nosniff, Referrer-Policy, Permissions-Policy en frame-ancestors erin staan.
10. [x] (#191) **Test: e2e voor de CSV.** De link in de details geeft een CSV met een kopregel en de juiste kolommen.

## Ronde 10 (2026-11-30)

1. [x] (#175) **Check: ping met pakketverlies.** Nu stuurt een ping-check één pakket. Voortaan 3 (instelbaar 1-10): de tegel
   toont het gemiddelde en het verlies, en boven een drempel (standaard 50 %) krijgt hij het label *verlies*, zoals
   de pakketverlies-grafiek van SmokePing.
2. [x] (#176) **UX: een tegel dupliceren.** In bewerkmodus bij een tegel *dupliceren*: zelfde check, groep en instellingen,
   naam met "(kopie)", zonder push-adres of geschiedenis, zoals bij Homarr.
3. [x] (#177) **SSO: verval van het Authentik-token.** Bij een Authentik-koppeling met `token_identifier` leest Tokenverval de
   vervaldatum van dat token, zodat het in Aandacht komt voor het verloopt.
4. [x] (#178) **ClusterForge: de laatste failovers in het mini dashboard.** De laatste 10 VIP-wissels per cluster, met tijd en
   van welke naar welke node.
5. [x] (#179) **Integraties: sjablonen voor Speedtest Tracker, Gitea/Forgejo en Vaultwarden.** Laatste
   down/up/ping, aantal repo's en of Vaultwarden `/alive` antwoordt.
6. [x] (#180) **Bugs: ruff-bugbear aan.** Regels `B` in CI, en oplossen wat het vindt (veranderlijke standaardwaarden, lussen
   met late binding, `except` zonder `from`).
7. [x] (#181) **Docs: de openbare adressen.** `docs/api.md`: welke adressen zonder login werken (push, hooks, healthz, badges,
   statuspagina, feed), wat ze terugsturen en welke limieten ze hebben.
8. [x] (#182) **Security-test: geen openbaar adres buiten de lijst.** Een test die alle routes zonder login opvraagt en faalt als
   er een antwoordt die niet in `docs/api.md` staat.
9. [x] (#183) **Test: e2e voor een DNS-check met TXT.** In het formulier TXT kiezen, een waarde invullen, opslaan en terugzien.
10. [x] (#184) **Performance: geen dubbele statusrondes.** Twee tabbladen van dezelfde gebruiker vragen de status elk apart op;
    de server geeft binnen 2 seconden hetzelfde antwoord uit een kleine cache.

## Ronde 9 (2026-11-30)

1. [x] (#165) **SSO: een Authentik-tegel.** Integratie `authentik` met een API-token: versie, outposts en of ze gezond zijn,
   aantal gebruikers en mislukte logins van de laatste 24 uur, zoals de Authentik-widget van homepage.dev.
2. [x] (#166) **Performance: een ICS-feed één keer lezen.** Tegel, mini dashboard en check lezen dezelfde feedtekst nu elk
   opnieuw; de gelezen afspraken bewaren zolang de tekst niet verandert.
3. [x] (#167) **Check: DNS met meer soorten records.** Naast A en AAAA ook CNAME, MX, TXT en NS, met een verwachte waarde,
   zoals de DNS-monitor van Uptime Kuma.
4. [x] (#168) **Check: traag.** Een drempel in ms: is een HTTP- of TCP-check trager, dan krijgt de tegel het label *traag*
   (oranje), zonder down te gaan, zoals `[RESPONSE_TIME] < 500` bij Gatus.
5. [x] (#169) **Security: nu testen niet als poortscanner.** `/api/checks/proef` hoogstens 20 keer per minuut per gebruiker.
6. [x] (#170) **ClusterForge: een failover melden.** Gaat de VIP van een cluster naar een andere node, dan een melding en een
   regel op de tijdlijn ("VIP van X: node A → node B").
7. [x] (#171) **UX: sneltoetsen met `?`.** Een venstertje met de sneltoetsen van het dashboard (Ctrl+K, /, Esc, ...).
8. [x] (#172) **Docs: overzicht van de integraties.** `docs/integraties.md`: per soort wat de tegel toont en welke
   instellingen en sleutels hij vraagt.
9. [x] (#173) **Test: elke integratie staat in de docs.** Elke soort uit het register heeft uitleg bij zijn instellingen en
   staat in `docs/integraties.md`.
10. [x] (#174) **Test: de kleur van een feed in het mini dashboard.** Een kleur in een cel wordt alleen als `#rrggbb` getoond,
    andere tekst niet (geen CSS uit de instellingen in de pagina).

## Ronde 8 (2026-11-30)

1. [x] (#155) **Performance: het changelog niet in de eerste lading.** `changelog.js` is 86 kB tekst in de hoofdbundel; het
   dashboard heeft bij het laden alleen het hoogste nummer nodig. De tekst pas laden als er iets te tonen is.
2. [x] (#156) **Check: STARTTLS.** Een TCP-check met TLS kan ook eerst STARTTLS doen (SMTP op 587, IMAP op 143, POP3 op
   110), zoals de SMTP-monitor van Uptime Kuma.
3. [x] (#157) **UX: een check nu testen in het formulier.** Bij bewerken → check een knop *nu testen* die de check één keer
   uitvoert met wat er nu ingevuld staat, zonder op te slaan.
4. [x] (#158) **ClusterForge: welke tegels kwamen erbij of gingen weg.** De melding na een ronde en het beheer noemen de
   namen, niet alleen de aantallen.
5. [x] (#159) **SSO: e2e voor een groep met gekozen pagina's.** Via forward-auth binnen als kijker van een groep, met één
   gekozen pagina: alleen die pagina, en de geschiedenis van een andere tegel geeft niets.
6. [x] (#160) **Statuspagina: uptime over 30 dagen.** Naast 24 uur en 7 dagen, zoals de statuspagina van Uptime Kuma.
7. [x] (#161) **Security: test op de CSP.** `script-src` zonder `unsafe-inline` of `unsafe-eval`, `frame-ancestors 'none'`,
   en geen inline scripts in de gebouwde `index.html`.
8. [x] (#162) **Docs: handleiding checks.** `docs/checks.md`: de soorten checks, wanneer down, meldingen, TLS en
   certificaten, push-checks, en Uptime Kuma vervangen.
9. [x] (#163) **e2e: TLS in het checkformulier.** Een TCP-check met TLS en een naam op het certificaat opslaan en terugzien.
10. [x] (#164) **Agenda: meerdere feeds in één tegel.** Een ICS-tegel met meer dan één adres (bv. de eigen agenda en die van
    Sonarr), samen in één lijst met per feed een kleur, zoals de kalender-widget van homepage.dev.

## Ronde 7 (2026-11-30)

1. [x] (#146) **Statuspagina: gepland onderhoud vooraf.** Vensters uit Beheer → Gepland onderhoud van de komende 7 dagen
   voor tegels op de pagina staan erop ("zondag 03:00-04:00: Films"), zoals de geplande onderhouden van Statuspage.
2. [x] (#147) **ClusterForge: welke tegels zouden weggaan.** Houdt de veiligheidsrem tegels tegen, dan toont het beheer hun
   namen, zodat je weet wat *nu synchroniseren* weghaalt.
3. [x] (#148) **SSO: een kijker ziet alleen gekozen pagina's.** Per kijker-account (ook dat van een Authentik-groep) kies je
   welke pagina's hij ziet, zoals de rechten per board in Homarr.
4. [x] (#149) **UX: de statuspagina ook licht.** Een bezoeker met een licht systeemthema krijgt een lichte pagina.
5. [x] (#150) **ClusterForge: clustertegels kritiek voor ntfy.** Een vinkje in het beheer: storingen van beheerde
   clustertegels komen meteen via ntfy, niet pas in de samenvatting.
6. [x] (#151) **Check: TCP met TLS.** Voor LDAPS, SMTPS, IMAPS en dergelijke: verbinding, handshake en hoe lang het
   certificaat nog geldt, zoals de TLS-optie van Uptime Kuma.
7. [x] **Performance: de statuspagina uit de uurtotalen.** Bestaat al: `rollup.totals` neemt de hele uren uit de
   uurtotalen (7 dagen en de balk van 30 dagen). Alleen de gekozen tegels optellen kan, maar `IN` met `GROUP BY
   service_id` raakt een bekende fout van TimescaleDB op gecomprimeerde chunks; dat laten we zonder echte Timescale
   om te testen.
8. [x] (#152) **Docs: handleiding back-ups.** `docs/backups.md`: PBS, dekking per CT/VM, sync, de hersteltest en de
   kopie buiten de container, uit de README naar één plek.
9. [x] (#153) **Test: wat een kijker in het zoeken krijgt.** Een kijker krijgt via `/api/search` geen notities, geheimen of
   logregels.
10. [x] (#154) **e2e: de lijstweergave op de gsm.** Op gsm-breedte: de compacte lijst, groepen inklappen en het zoekveld.
    De knop werd al getest op desktopbreedte; nu ook de standaard op een smal scherm, inklappen en niets opzij.

## Ronde 6 (2026-11-30)

1. [x] (#137) **Bug: onderhoud uit ClusterForge toont een schuivende eindtijd.** Het onderhoud dat ClusterForge zet
   (#128) schuift elke ronde een uur op; de statuspagina en de tegel toonden "tot 22:05", en vijf minuten later
   "tot 22:10". Nu "onderhoud (ClusterForge)" op de tegel en geen eindtijd op de statuspagina.
2. [x] (#138) **SSO: hoe lang een sessie via een groep geldt.** Wie zonder eigen account via een Authentik-groep binnenkomt,
   krijgt nu even lang een sessie als jij. Instelbaar in ⚿ → authentik (bv. 1 dag), zodat zo iemand geregeld opnieuw
   langs Authentik moet.
3. [x] (#139) **ClusterForge: token testen ook in API-beheer.** Dezelfde test als in het beheer (#124), bij de API van soort
   ClusterForge, ook als het beheer niet aan staat.
4. [x] (#140) **Statuspagina: uitleg bij een storing.** Een korte tekst bij een storing ("NAS vervangen, werkt weer"), zoals
   de incidenten van Uptime Kuma: in het venster van de statuspagina, op de pagina en in de feed.
5. [x] **Kalender uit een iCal-adres.** Bestaat al: soort `ics` (sjabloon *Agenda (ICS)*, README onder ics), met
   herhalingen, uitzonderingen, tijdzones en webcal://. Niets te bouwen.
6. [x] (#141) **Test: het changelog klopt.** Nummers uniek en aflopend, een geldige datum, en geen lege titels: een
   dubbel nummer betekent dat iemand "wat is er nieuw" mist.
7. [x] (#142) **Performance: Weergave laadt zijn delen tegelijk.** Achtergrond, thema, klok en weer en de zoekmachine komen
   nu na elkaar; tegelijk opent het venster sneller.
8. [x] (#143) **Docs: de functielijst in de README bijwerken.** Ronde 4 en 5 (feed, secties, zoekmachine, weer op naam,
   onderhoud uit ClusterForge, groepen) staan nog niet in *Functies*.
9. [x] (#144) **UX: tip in het zoekveld.** Vindt het zoekveld niets, dan de tip "?vraag zoekt op het web" met een knop die
   dat meteen doet.
10. [x] (#145) **Security: het hele dashboard niet in zoekmachines.** Ook de loginpagina en de rest krijgen noindex (nu alleen
    de openbare routes, #133); /status volgt de instelling.

## Ronde 5 (2026-11-30)

1. [x] (#127) **Test: een kijker in de browser.** Een e2e-test logt in als kijker via een Authentik-groep, laadt het
   dashboard en zet een favoriet: geen enkel verzoek naar de API mag een fout geven. Een knop of venster die een kijker
   toch ziet, valt zo meteen op (zoals de bug van #117).
2. [x] (#128) **ClusterForge: onderhoud van een node wordt onderhoud op de tegel.** Staat een node in ClusterForge in
   onderhoud, dan staat zijn beheerde tegel in onderhoud (geen alarm, oranje op de statuspagina), en weer uit als
   ClusterForge het onderhoud stopt. Je eigen onderhoud op die tegel blijft van jou.
3. [x] (#129) **Authentik: wie al via een groep binnenkwam.** ⚿ → authentik toont de namen die via een groep binnenkwamen
   (#119), met groep en wanneer, en *vergeten*: dan geeft de volgende login weer een melding.
4. [x] (#130) **Weer: plaats zoeken op naam.** Een naam typen (Gent, Leuven) in plaats van breedte- en lengtegraad, via de
   geocoding van Open-Meteo (geen sleutel). Pas bij *zoeken*, en alleen die naam gaat naar buiten.
5. [x] (#131) **Zoekveld: zoekmachine kiezen.** DuckDuckGo (standaard), Google, Startpage, of je eigen SearXNG (adres), in
   Weergave. Zoals homepage.dev.
6. [x] (#132) **Statuspagina: secties.** De tegels op de pagina in groepen met een kop (bv. "Media", "Thuis"), zoals de groepen
   op de statuspagina van Uptime Kuma. Zonder secties blijft het zoals nu.
7. [x] (#133) **Security: openbare routes niet in zoekmachines.** `X-Robots-Tag: noindex` op `/status` en `/api/openbaar/`
   (uit te zetten), en een test op de headers van elke openbare route (nosniff, geen cookie).
8. [x] (#134) **Performance: gzip voor JSON, de feed en SVG in nginx.** Nakijken welke types nginx comprimeert en
   `application/json`, `application/atom+xml` en `image/svg+xml` toevoegen; een test op de nginx-config.
9. [x] (#135) **Handleiding meldingen.** `docs/meldingen.md`: het meldingencentrum, web push, ntfy, het dagelijkse
   overzicht, minder meldingen (per tegel, onderhoud, gepland onderhoud, afhankelijkheden), en wat waar terechtkomt.
   Stille uren bestaan niet als aparte functie: gepland onderhoud dekt dat.
10. [x] (#136) **e2e voor ronde 4.** De feed-link op /status, het veld *Groepen uit claim*, en de knop *token testen*.

## Ronde 4 (2026-11-30)

1. [x] (#117) **Bug: een kijker via een groep ziet zijn sessies niet.** Wie via een Authentik-groep als kijker binnenkomt
   (zonder 2FA in het dashboard, dat mag), krijgt bij ⚿ → sessies "2FA vereist", terwijl een kijker zijn sessies mag
   zien en afmelden. Bij nakijken erger: ook de tegels zelf gaven "2FA vereist". Opgelost voor alles.
2. [x] (#118) **Test: elke regel voor kijkers bestaat.** Elke (methode, pad) in `viewer.ALLOWED` moet bij een echte route
   passen: een tikfout in een regel valt anders pas op als een kijker iets mist.
3. [x] (#119) **Melding bij een eerste login via een groep.** Komt iemand voor het eerst via een Authentik-groep binnen (per
   groep en naam bij Authentik), dan een melding met naam, groep en IP. Zoals een nieuw toestel.
4. [x] (#120) **OIDC: naam van de groepen-claim instelbaar.** Standaard `groups`; sommige providers gebruiken `roles`.
5. [x] (#121) **Statuspagina als feed.** `/api/openbaar/status.atom`: de storingen als Atom-feed, om te volgen in een
   feedlezer, zoals de abonnementen van Statuspage. Zelfde regels als de pagina.
6. [x] (#122) **Op het web zoeken vanuit het zoekveld.** Begint de zoekterm met `?`, dan opent Enter DuckDuckGo met de rest,
   zoals de zoek-widget van homepage.dev. Er gaat niets naar buiten tot je Enter drukt.
7. [x] (#123) **Weer: vandaag min/max en kans op regen.** Uit dezelfde vraag aan Open-Meteo.
8. [x] (#124) **ClusterForge: token testen.** Een knop in het beheer die zegt welke clusters het token ziet en of `/nodes`
   werkt, zoals *Authentik nu testen*.
9. [x] (#125) **Overzicht meten.** Zoals Aandacht (#115): hoe lang elk deel van `/api/overzicht` duurt, in de diagnose.
10. [x] (#126) **Handleiding statuspagina.** `docs/statuspagina.md`: aanzetten, tegels en namen, bericht, badges, de feed,
    de uitzonderingen in NPM en wat er nooit op komt.

## Ronde 3 (2026-11-30)

1. [x] (#107) **Sessies via een groep intrekken als de koppeling verdwijnt.** Haal je `homepage-kijkers=huisgenoot` weg (OIDC of
   forward-auth), dan blijven de sessies die via die groep binnenkwamen nu geldig tot ze verlopen. De sessie onthoudt
   de groep (migratie 0032) en wordt meteen ingetrokken; ⚿ → sessies toont *via groep …*.
2. [x] (#108) **Badge met de responstijd.** `/api/openbaar/badge/<id>/ping.svg` met de gemiddelde responstijd van het laatste
   uur, zoals Kuma (groen, oranje boven 500 ms, rood boven 2 s).
3. [x] (#109) **Statuspagina: storingen van de laatste 7 dagen.** Onder de tegels een korte lijst: welke tegel, van wanneer
   tot wanneer down, zonder foutmeldingen of adressen. Zoals de incidenten van Kuma.
4. [x] (#110) **Docker-label-tegels: container weg.** Verdwijnt een container met labels uit Portainer, dan staat zijn tegel
   in Tegels opruimen als *container weg* (niet vanzelf wissen).
5. [x] (#111) **ClusterForge-nodes in Aandacht.** Een node met beveiligingsupdates of *reboot nodig* (al in de nodes van
   ClusterForge) komt in Aandacht, per cluster gebundeld.
6. [x] (#112) **Handleiding ClusterForge.** `docs/clusterforge.md`: de koppeling, beheerde tegels, wat de sync doet, de
   veiligheidsrem, en het dashboard bijwerken via ClusterForge (niet met bootstrap).
7. [x] (#113) **Inloggen met Authentik: "laatst aangemeld" en een test.** Zoals bij forward-auth: wie het laatst via OIDC
   binnenkwam (naam, account, groep), en een knop die de discovery en de sleutels van Authentik nu controleert.
8. [x] (#114) **Klok en weer bovenaan (opt-in).** Zoals de info-widgets van homepage.dev: tijd en het weer van Open-Meteo
   (geen sleutel nodig), één regel boven de tegels, uit te zetten in Weergave.
9. [x] (#115) **Aandacht meten.** Eerst bedoeld als 15 s cache, maar Aandacht wordt maar elke 2 minuten per tabblad
   gevraagd (via /api/overzicht): een cache zou vooral een opgelost punt laten staan. Wel: per bron meten hoe lang
   ze duurt, trager dan 1 s in de log, en de tijden in de diagnose (traagste eerst).
10. [x] (#116) **e2e voor de nieuwe stukken.** Statuspagina met bericht en 30-dagenbalk, de groepen bij ⚿ → authentik, en
    het vinkje voor Docker-labels in Tegels opruimen.

## Ronde 2 (2026-11-30)

1. [x] (#97) **Openbare routes begrenzen.** `/api/openbaar/*` (statuspagina, badges) zonder login: hoogstens 120
   verzoeken per minuut per IP, daarna 429. Een README op een drukke wiki of iemand die blijft vragen, kan de
   database dan niet bezighouden.
2. [x] (#98) **Test: elke route zonder login staat op een lijst.** Een test die alle routes zonder `current_user` of
   sessie opsomt en vergelijkt met een vaste lijst (login, push, hooks, healthz, openbaar). Een nieuwe open route
   valt zo meteen op, zoals de lijst van routes die van buitenaf uit staan.
3. [x] (#99) **Klik op een melding van opruimen of een webhook opent het juiste venster.** "3 tegels naar het
   archief" opent Tegels opruimen, een webhook zonder tegel het venster Webhooks. (NPM opende al de NPM-tegel.)
4. [x] (#100) **Statuspagina: 30 dagen per tegel en berichten.** Een balk met 30 dagen (groen/oranje/rood per dag), zoals
   Uptime Kuma, en een vrij bericht bovenaan (bv. gepland onderhoud).
5. [x] (#101) **Inloggen met Authentik (OIDC): groepen → account.** Zoals bij forward-auth (#90): de groepen uit het
   ID-token (`groups`) koppelen aan een account, voor wie geen eigen gekoppeld account heeft.
6. [x] (#102) **Transmission.** Sjabloon met de sessie-handdruk (409 en `X-Transmission-Session-Id`), die de eigen calls
   nog niet kennen.
7. [x] (#103) **Tegels uit Docker-labels.** Zoals homepage.dev: containers in Portainer met labels `homepage.name`,
   `homepage.group`, `homepage.href`, `homepage.icon` worden tegels (opt-in, zoals NPM in #86).
8. [x] (#104) **ClusterForge-sync in Aandacht.** Lukt de sync van de ClusterForge-tegels een uur niet, dan staat dat in
   Aandacht met de laatste fout en wanneer het laatst lukte.
9. [x] (#105) **Minder verkeer bij het pollen.** `/api/layout` met ETag: verandert er niets, dan 304 en geen JSON.
10. [x] (#106) **README: inhoud bovenaan en verwijzingen naar docs/.** De README is meer dan 1000 regels; een
    inhoudstafel en een korte lijst naar de handleidingen.

## Ronde 1 (2026-11-30)

1. [x] (#83) **Widgets: tijdslimiet per integratie.** Eén trage API (bv. een node die niet antwoordt) houdt nu heel
   `/api/widgets` op, dus alle mini-dashboards. Per tegel een limiet; wie te laat is, krijgt "te traag" en de rest
   komt meteen.
2. [x] (#88) **Openbare statuspagina (vervanger van de statuspagina van Uptime Kuma).** Opt-in, alleen-lezen, geen
   login: gekozen tegels met up/down, uptime 24 u/7 d en lopend onderhoud. Geen adressen, fouten of notities.
3. [x] (#89) **Statusbadges.** `/api/badge/<sleutel>.svg` per tegel (up/down, uptime), voor een README of wiki, zoals
   Kuma. Alleen voor tegels die op de statuspagina staan.
4. [x] (#90) **Authentik-groepen → rol.** Forward-auth geeft ook `X-authentik-groups` door: een groep (bv.
   `homepage-kijkers`) maakt van een onbekende naam een alleen-lezen login op een gekoppeld kijkersaccount, een
   andere groep beheerder. Zonder groep: zoals nu.
5. [x] (#92) **Afmelden ook bij Authentik.** Na "afmelden" ook de sessie bij Authentik beëindigen (OIDC
   end_session_endpoint), anders ben je via Authentik meteen terug binnen.
6. [x] (#91) **Sessies tonen hoe je aanmeldde.** ⚿ → sessies: wachtwoord, Authentik (OIDC) of forward-auth (NPM), zodat
   een vreemde sessie opvalt.
7. [x] (#93) **ClusterForge: één tegel verbergen.** In de details van een beheerde tegel "verbergen" (zoals opruimen,
   maar voor één tegel), en de verborgen lijst ook in ClusterForge-beheer, met terugzetten.
8. [x] (#94) **e2e-tests voor de nieuwe vensters.** Tegels opruimen (aanvinken, bevestigen, weg) en de gegroepeerde
   meldingen (×N, groep gelezen) in Playwright.
9. [x] (#95) **Handleiding Authentik.** `docs/authentik.md`: OIDC-login, forward-auth in NPM (stap voor stap met het blok
   van Authentik), thuis ook aanmelden, noodweg, en wat te doen als je jezelf buitensluit.
10. [x] (#96) **Waarschuwingen in de tests weg.** `HTTP_422_UNPROCESSABLE_ENTITY` is verouderd in Starlette
    (`HTTP_422_UNPROCESSABLE_CONTENT`), en wat pytest nog meer meldt.

## Vragen aan Jonas (gebundeld)

- Mergen: de stapel #63 → … → #82, daarna #83 → … → #116 en verder (elk bovenop de vorige, in die volgorde).
- Na het mergen: in NPM het forward-auth-blok van Authentik zetten voor het dashboard (#82); dat kan ik niet.
- Als je klok en weer aanzet (#114): in OPNsense de container naar api.open-meteo.com:443 laten (als uitgaand verkeer
  beperkt is), en voor *plaats zoeken* (#130) ook geocoding-api.open-meteo.com:443.
