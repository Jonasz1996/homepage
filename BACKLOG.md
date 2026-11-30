# Backlog

Wat er nog op de plank ligt, belangrijkste eerst. Elk punt wordt een eigen PR (bovenop de vorige) met groene CI;
een afgewerkt punt krijgt [x] en het nummer van zijn PR. Is de lijst op, dan komt er een nieuwe ronde bovenaan.

Bijgehouden door Claude (thread "Bouw zelfstandig verder"). Vragen aan Jonas staan onderaan, gebundeld.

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

- Mergen: de stapel #63 → … → #82 en de PR's van deze backlog, in die volgorde (elk bovenop de vorige).
- Na het mergen: in NPM het forward-auth-blok van Authentik zetten voor het dashboard (#82); dat kan ik niet.
