# Authentik en het dashboard

Drie manieren om met Authentik aan te melden, van eenvoudig naar volledig. Je eigen wachtwoord met 2FA blijft altijd
de noodweg. Alles staat in het dashboard onder **⚿ Beveiliging → authentik**.

| | Wat | Waar je het instelt |
|---|---|---|
| A | **Inloggen met Authentik (OIDC)**: een knop op het loginscherm, van buitenaf ook meteen | Authentik (provider) + ⚿ → authentik |
| B | **Forward-auth via NPM**: Authentik staat vóór het dashboard, het dashboard meldt je vanzelf aan | Authentik (proxy provider + outpost) + NPM + ⚿ → authentik |
| C | **Groepen**: wie in een groep bij Authentik zit, komt binnen op een gekozen account (bv. alleen-lezen) | ⚿ → authentik (OIDC en/of forward-auth) |

Je kan A en B samen gebruiken. C werkt met allebei, elk met een eigen lijst.

**Altijd zo (SSO-principe):** Authentik is een *toevoeging*. Je eigen login (gebruiker, wachtwoord en 2FA) blijft
altijd werken, ook als Authentik of NPM plat ligt, en geen instelling zet die uit. Inloggen via Authentik maakt nooit
een account aan, en koppelt nooit vanzelf op dezelfde naam: OIDC koppel je zelf onder ⚿ → authentik, forward-auth via
de lijst *naam bij Authentik = account* (een naam die geweigerd werd, kan je daar met één knop aan je eigen account
koppelen).

---

## A. Inloggen met Authentik (OIDC)

1. **Authentik → Applications → Providers → Create → OAuth2/OpenID Provider**
   - Client type: *Confidential*. Kies een *Signing key* (anders zijn de tokens niet ondertekend).
   - Redirect URI: `https://homepage.jbogaert.be/api/auth/oidc/callback` (het dashboard toont het exacte adres onder ⚿
     → authentik). Achter NPM is dat https: het dashboard neemt het schema over uit X-Forwarded-Proto (van NPM, via
     de nginx in de container). Staat er toch http, dan zegt *Authentik nu testen* het; vul dan de basis-URL in.
   - **Subject mode: Based on the User's hashed ID.** Met username of e-mail weigert het dashboard te koppelen: een
     naam kan later van iemand anders zijn.
   - Wil je dat Authentik zegt dat je een tweede factor gebruikte (de standaard in het dashboard), zet dan een
     *Authenticator validation stage* in je login-flow. Dan staat `amr` met `mfa` in het ID-token.
2. **Applications → Create**: naam *homepage*, slug `homepage`, provider van stap 1.
   Bestaat de applicatie al (bij Jonas: `homepageoidc`), dan is de issuer
   `https://auth.jbogaert.be/application/o/homepageoidc/` en de client-id die van de provider van die applicatie.
3. **Dashboard → ⚿ → authentik**: issuer `https://auth.jbogaert.be/application/o/homepage/`, client-id, client secret,
   aanzetten, opslaan.
Het loginscherm toont dan je eigen formulier (gebruiker, wachtwoord, 2FA) en de knop *Inloggen met Authentik*. Met de
plugin *Loginscherm* (Instellingen → Huisstijl) staan je logo, naam en accentkleur erbij.

4. **Koppel je account**: log in met wachtwoord en 2FA en kies ⚿ → authentik → *Koppel Authentik-account*. Doe dat
   op het adres uit de redirect-URI. Het dashboard onthoudt je vaste ID bij Authentik, niet je naam.

Met *Authentik nu testen* (onder Opslaan) ziet het dashboard meteen of de discovery en de sleutels van Authentik
bereikbaar zijn, en of Authentik de client-id en het client secret aanvaardt. Dat laatste gaat met een
token-uitwisseling met een code die niet bestaat: Authentik controleert eerst de client (fout secret: *invalid_client*)
en pas daarna de code (*invalid_grant*, dus het secret klopt). Er ontstaat zo geen sessie of token.
De worker doet dezelfde controle elke dag: vernieuwt iemand het secret in Authentik, dan staat *Authentik weigert het
client secret* rood in **!** Aandacht, nog vóór een login mislukt. Begint een login via Authentik met een redirect-URI
over http (niet localhost), dan staat dat oranje in Aandacht tot een login weer over https loopt. Daarna heeft het loginscherm een knop *Inloggen met Authentik*; onder ⚿ → authentik staat wie het
laatst zo binnenkwam. Van buitenaf stuurt het loginscherm je er meteen heen
(⚿ → van buitenaf → aanmelden *thuis zonder*); thuis ook als aanmelden op *altijd met 2FA* staat.

**Afmelden** stuurt je na het dashboard ook langs Authentik (het *end session*-adres uit de discovery), anders was je
via Authentik meteen terug binnen.

---

## B. Forward-auth via NPM

Authentik zit dan vóór het dashboard: NPM vraagt bij elk verzoek aan de outpost van Authentik of je aangemeld bent.
Het dashboard meldt je daarna vanzelf aan met de naam die Authentik doorgeeft. Het gelooft die naam alleen samen met
een geheim dat alleen NPM kent; wie NPM overslaat (bv. rechtstreeks op het IP) moet gewoon inloggen.

1. **Authentik → Providers → Create → Proxy Provider**, *Forward auth (single application)*, external host
   `https://homepage.jbogaert.be`. Maak er een application bij en zet die in je outpost (de *embedded outpost* is
   goed).
2. **Dashboard → ⚿ → authentik → forward-auth via NPM**: aanvinken, opslaan. Je krijgt één keer een geheim en een
   stukje nginx. Kwijt? *nieuw geheim* (het oude werkt dan niet meer).
3. **NPM → Proxy Hosts → homepage → Advanced**: plak het blok van Authentik voor nginx (Authentik → Applications → je
   provider → *Nginx (Proxy Manager)*). Zet het stukje van het dashboard **binnen `location /`**, onder de
   `auth_request_set`-regels. Het ziet er ongeveer zo uit:

   ```nginx
   location / {
       proxy_pass          $forward_scheme://$server:$port;
       auth_request        /outpost.goauthentik.io/auth/nginx;
       error_page          401 = @goauthentik_proxy_signin;
       auth_request_set    $auth_cookie $upstream_http_set_cookie;
       add_header          Set-Cookie $auth_cookie;
       auth_request_set    $authentik_username $upstream_http_x_authentik_username;
       auth_request_set    $authentik_groups $upstream_http_x_authentik_groups;

       # het stukje uit het dashboard:
       proxy_set_header X-Homepage-Forward-Secret "<geheim>";
       proxy_set_header X-authentik-username $authentik_username;
       proxy_set_header X-authentik-groups $authentik_groups;
   }
   # ... en de blokken location /outpost.goauthentik.io en @goauthentik_proxy_signin van Authentik
   ```

4. **Uitzonderingen zonder login**, ook in Advanced, als je ze gebruikt:

   ```nginx
   # Push-monitors, webhooks (Proxmox, PBS, ...) en de healthcheck voor Zabbix: die loggen niet in.
   location ~ ^/api/(push|hooks)/ { proxy_pass $forward_scheme://$server:$port; }
   location = /api/healthz        { proxy_pass $forward_scheme://$server:$port; }
   # De openbare statuspagina en badges (Instellingen → Openbare statuspagina).
   location ~ ^/(status$|api/openbaar/|assets/|favicon\.svg$|manifest\.webmanifest$) {
       proxy_pass $forward_scheme://$server:$port;
   }
   ```

5. Test: open het dashboard in een privévenster. Authentik vraagt je aan te melden, daarna sta je meteen op het
   dashboard. Onder ⚿ → authentik staat *Laatst aangemeld: jouw-naam als jonas*; ⚿ → sessies toont *via
   forward-auth (NPM)*.

**Een andere naam bij Authentik** (bv. `akadmin`) dan in het dashboard: zet `akadmin=jonas` bij *Naam bij Authentik =
account hier*. Een beheerder moet 2FA hebben in het dashboard; de eerste gevaarlijke actie (terminal, updates, ...)
vraagt die code toch nog.

**Afmelden** stuurt je naar `/outpost.goauthentik.io/sign_out` op hetzelfde adres: dan ben je ook bij de outpost
afgemeld.

**Ook thuis altijd aanmelden**: ⚿ → van buitenaf → aanmelden op *altijd met 2FA*. Via NPM kom je dan meteen binnen
via Authentik; op het IP (zonder NPM) met je eigen wachtwoord en 2FA.

---

## C. Groepen bij Authentik → account

Voor wie geen eigen account in het dashboard heeft, bv. een huisgenoot die alleen de tegels mag zien:

1. ⚿ → gebruikers: maak een alleen-lezen account, bv. `huisgenoot`.
2. Authentik → Directory → Groups: maak `homepage-kijkers` en zet de mensen erin.
3. ⚿ → authentik → forward-auth: bij *Groep bij Authentik = account hier* `homepage-kijkers=huisgenoot`, opslaan.
4. Staat in NPM de regel `proxy_set_header X-authentik-groups $authentik_groups;` (het stukje van het dashboard heeft
   hem sinds deze versie; anders zelf toevoegen).

**Met OIDC (A)** gaat het net zo: ⚿ → authentik → *Groep bij Authentik = account hier*. De groepen komen uit de claim
`groups` van het ID-token; Authentik zet die er standaard in (scope *profile*). Authentik moet ook dan een tweede
factor melden (`amr`), tenzij je dat uitzette.

Wie geen eigen account heeft maar in die groep zit, komt binnen als `huisgenoot`, alleen-lezen. Een kijker heeft daar
geen 2FA voor nodig: hij kan niets veranderen. Een groep die naar een beheerder wijst, kan ook, maar dat account moet
2FA hebben. Een eigen account (naam of koppeling) gaat altijd voor de groep; de eerste groep in de lijst die past,
wint. Haal je een groep uit de lijst (of laat je hem naar een ander account wijzen), dan is wie via die groep
binnenkwam meteen afgemeld; ⚿ → sessies toont *groep …* bij zo'n sessie.

**Welke pagina's een groep ziet**: ⚿ → gebruikers → *pagina's* bij het account waar de groep naar wijst (bv.
`huisgenoot`). Vink de pagina's aan die het mag zien; niets aangevinkt is alle. De status, de geschiedenis en de
favorieten volgen: tegels op een andere pagina bestaan voor dat account niet. Een kijker krijgt van een tegel nooit de
foutmelding of de notitie. Wil je twee groepen verschillende pagina's geven, laat ze dan naar twee accounts wijzen
(één per regel: `homepage-gezin=gezin` en `homepage-gasten=gast`).

---

**Hoe lang een sessie via een groep geldt**: ⚿ → authentik → *Sessie via een groep geldt*. Standaard zoals elke
sessie (en die verlengt bij gebruik). Met 1, 7 of 30 dagen verlengt ze niet: daarna opnieuw langs Authentik. Korter
maken geldt meteen ook voor wie al binnen is.

**Wie al via een groep binnenkwam**: de eerste keer dat een naam via een groep binnenkomt, krijg je een melding (naam,
groep, account en IP). ⚿ → authentik toont onderaan de lijst. Met *vergeten* krijg je bij de volgende login van die
naam weer een melding.

### Andere tegels per groep (plugin Tegels per groep)

Elke groep komt uit op een alleen-lezen account. Per account kies je in ⚿ Beveiliging → gebruikers:

- **pagina's**: welke pagina's het account ziet;
- **tags** (plugin *Tegels per groep*, aan/uit onder Instellingen → Huisstijl): alleen de tegels met een van die tags.

Zo ziet bijvoorbeeld de groep `homepage-gezin` (→ account `gezin`, tag `#gezin`) alleen Plex en Jellyfin, en de groep
`homepage-lab` (→ account `lab`, tag `#lab`) alleen de servers. Status, geschiedenis en favorieten volgen dezelfde
keuze. Een beheerder ziet altijd alles; staat de plugin uit, dan gelden alleen de pagina's.

## Zonder Authentik: API-tokens voor extensies en scripts

Een browserextensie of script kan niet via Authentik aanmelden en heeft geen 2FA-app. Daarvoor maak je in
**⚿ → API-tokens** een token (met een verse 2FA). Het komt één keer in beeld; stuur het mee als
`Authorization: Bearer hp_…`.

- Een token kan alleen **lezen**, en alleen wat een kijker ziet: de tegels en hun status
  (`GET /api/layout`, `GET /api/overzicht?delen=status`). Geen acties, instellingen, sessies of terminal, ook niet met
  het token van een beheerder.
- Kies of het na zoveel dagen vervalt. ⚿ toont wanneer en vanaf welk IP het laatst gebruikt werd; *intrekken* maakt het
  meteen ongeldig. Accountherstel en `homepage-beheer 2fa-reset` trekken alle tokens van dat account in.
- Een fout token telt als mislukte poging per IP; te veel geeft een tijdje 429.
- Een token vanaf een ander IP dan de vorige keer geeft een melding (hoogstens eens per dag per IP) en een regel in de
  audit. Aandacht waarschuwt een week voor een token vervalt, en nog een week erna.
- Een beheerder ziet met *ook de tokens van andere accounts* die van iedereen (bv. een kijker voor een extensie) en
  kan ze intrekken; de eigenaar krijgt een melding.
- Bij een nieuw token staat meteen een `curl`-voorbeeld. Welke adressen een token mag lezen: [api.md](api.md).
- Beperk een token tot enkele pagina's (aanvinken bij het maken): het ziet dan alleen die tegels, en nooit meer dan het
  account zelf. *Vernieuwen* geeft een nieuw geheim met dezelfde naam, pagina's en looptijd; het oude werkt meteen niet
  meer. Een naam kan maar één keer per account.
- Hoogstens 120 verzoeken per minuut per token (daarna 429). Aandacht meldt ook een token dat al 90 dagen niet gebruikt
  werd. Voorbeelden voor een script en een browserextensie staan in [api.md](api.md).
- Aandacht waarschuwt ook als een groep bij Authentik naar een beheerder wijst: iedereen in die groep komt dan binnen
  als die beheerder. Een alleen-lezen account is daar de veilige keuze.

## Je eigen login als vangnet

- **Authentik antwoordt niet**: het loginscherm stuurt je van buitenaf dan niet door, maar zegt *Authentik reageert
  niet* en toont meteen je eigen login. Het vraagt dat hoogstens om de 30 seconden na (2 seconden wachten).
- **Ontkoppelen** (⚿ → authentik) meldt ook de sessies af die via dat Authentik-account binnenkwamen; je eigen sessie
  met wachtwoord en 2FA blijft.
- **Niemand kan nog zonder Authentik beheren**: staat OIDC of forward-auth aan en heeft geen enkele beheerder een eigen
  wachtwoord met 2FA, dan is dat rood in Aandacht. Een kijker telt niet mee.

## Jezelf buitengesloten?

- **Authentik plat of fout ingesteld**: ga naar `https://homepage.jbogaert.be/?lokaal` (geen doorsturen naar
  Authentik) en log in met je wachtwoord en 2FA. Laat NPM je niet door omdat forward-auth faalt: zet in NPM het
  Advanced-blok van de proxy host even leeg (rechtstreeks op het IP laat het dashboard alleen de container zelf toe).
- **Wachtwoord of 2FA-app kwijt**: op de container als root
  - `homepage-beheer herstel <code>` met de code van *Wachtwoord vergeten of kan niet inloggen?* op het loginscherm,
  - `homepage-beheer 2fa-reset [naam]` of `homepage-beheer wachtwoord [naam]`.
  - Op een node van de homepage-cluster van ClusterForge: `bash <map van de homepage>/deploy/beheer.sh ...`.
- **Forward-auth uitzetten zonder browser**: het geheim uit NPM halen is genoeg; zonder geheim gelooft het dashboard
  niemand en moet je gewoon inloggen.
- **Koppeling met Authentik kwijt** (gebruiker opnieuw aangemaakt, issuer veranderd): log in met wachtwoord en 2FA en
  koppel opnieuw onder ⚿ → authentik.

## Authentik zelf op een tegel

Een tegel van soort `authentik` (api → + API → sjabloon *Authentik*, met een API-token) toont de versie, de gebruikers
en de (mislukte) logins van de laatste 24 uur, en in het mini dashboard of elke outpost verbonden is. Zet de check op
*API van de tegel*: hij wordt rood als een outpost wegvalt, nog voor iemand merkt dat de apps niet meer opengaan.

Mislukte logins: de tegel is oranje zodra er een is, en rood (ook de check, dus een melding) vanaf 25 in 24 uur, een
mogelijke aanval. Die drempel zet je met de instelling `failed_err` bij de API. Het mini dashboard toont de laatste 10
mislukte logins: wanneer, welke naam er getypt werd en van welk IP, en daarboven de laatste 10 geslaagde logins. Zo
zie je of het een aanval is of iemand die zijn wachtwoord vergat.

*Mislukte logins per IP* telt de mislukte logins van de laatste 24 uur per adres (de 5 grootste), met de namen die er
vanaf dat adres geprobeerd werden. Vijf of meer van hetzelfde adres staat in het oranje.

Verloopt het API-token, dan staat het 30 dagen vooraf in Aandacht (Tokenverval). Vul daarvoor bij de API de instelling
`token_identifier` in: de *Identifier* van het token in Directory → Tokens and App passwords. Leeg werkt ook, zolang het
account maar één API-token ziet (een admin ziet ze allemaal, dan wordt er niet geraden).

Ook de certificaten in Authentik (van de outposts, SAML en OIDC) staan in Tokenverval: verloopt er een binnen 30 dagen,
dan komt het in Aandacht. Het mini dashboard toont het certificaat dat het eerst verloopt. Daarvoor moet het token de
certificaten mogen zien (recht `view_certificatekeypair`, een beheerder kan het altijd). Zonder dat recht valt het weg.

Het mini dashboard toont ook de applicaties in Authentik: naam (met de link om ze te openen), de soort provider (proxy,
OIDC, SAML, LDAP) en de naam ervan. Een applicatie zonder provider staat in het oranje: die laat niemand binnen. Daarvoor
heeft het token het recht `view_application` nodig.

Mislukte systeemtaken (bv. een LDAP-sync, het versturen van een outpost-update of het opruimen) staan in het mini
dashboard als *mislukte taken* in het oranje, met een tabel: welke taak, wanneer en het laatste bericht. Dat werkt met
nieuwe (2025.8+) en oudere versies van Authentik. Mag het token de taken niet zien, dan valt het weg.

**Verdacht en fouten (24 uur)**: verzoeken die Authentik verdacht vindt (`suspicious_request`, bv. een ongeldig of
vervalst token), configuratiefouten (`configuration_error`, bv. een app zonder flow) en uitzonderingen
(`system_exception`), wie inlogt **als een ander** (`impersonation_started`) en fouten in een policy of property mapping
(`policy_exception`, `property_mapping_exception`). Het veld *verdacht 24u* is oranje zodra er één is, met een tabel: wanneer, welke soort, wie, van
welk IP en het bericht. Daarvoor volstaat het recht `view_event`.

**Blueprints met een fout**: een ingeschakelde blueprint met status *error* (bv. een eigen flow die niet meer klopt na
een update) staat als *blueprints met fout* in het oranje, met een tabel: naam, pad en wanneer hij laatst lukte.
Daarvoor volstaat het recht `view_blueprintinstance`.

**Providers zonder applicatie**: een provider die aan geen applicatie hangt (ook niet als backchannel) doet niets,
maar kan nog een client secret of certificaat bevatten. Ze staan als *providers zonder app* in het oranje, met een
tabel: naam en soort. Ruim ze op in Authentik (Applications → Providers) of hang ze aan een applicatie. Daarvoor
volstaat het recht `view_provider`.

**Open voor iedereen**: een applicatie met een provider maar zonder binding (geen policy, groep of gebruiker eraan, of
alleen bindings die uit staan) laat in Authentik elke gebruiker binnen. Soms is dat zo bedoeld (een wiki voor het hele
gezin), vaak is het vergeten. Ze staan als *open voor iedereen* in het oranje, met een tabel *apps zonder beleid*.
Beperk ze in Authentik bij Applications → je app → *Policy / Group / User Bindings*. Daarvoor is ook het recht
`view_policybinding` nodig.

**Tokens zonder vervaldatum**: API-tokens en app-wachtwoorden met *Expiring* uit blijven altijd geldig, ook als het
script of de app waarvoor ze dienden al lang weg is. Ze staan als *tokens zonder vervaldatum* in het oranje, met een
tabel: token, soort, van wie en de beschrijving. Tokens die Authentik zelf beheert (outposts) tellen niet. Geef ze een
vervaldatum of verwijder ze in Authentik (Directory → Tokens and App passwords). Daarvoor volstaat `view_token`.

Het mini dashboard toont ook wie **beheerder** (superuser) is, met de laatste login, en welke actieve accounts al
**90 dagen niet inlogden** (of nooit). Een vergeten account met een wachtwoord is een risico: zet het uit in Authentik
(Directory → Users → Deactivate). Serviceaccounts tellen niet mee.

Accounts **zonder tweede factor** (geen TOTP, WebAuthn/passkey, Duo, sms of e-mail; herstelcodes tellen niet) staan
in een eigen tabel, beheerders eerst en in het rood. Het veld *zonder 2FA* is rood zodra een beheerder er geen heeft.
Leg een tweede factor op met een *Authenticator Validation*-stap in je login-flow, of laat het account er zelf een
toevoegen (User settings → MFA Devices).

Het venster stelt zijn vragen aan Authentik tegelijk (hoogstens 4), zodat het snel opent, ook met veel outposts of
gebeurtenissen.

### Welke rechten het token nodig heeft

Het eenvoudigst: een eigen account (bv. `homepage`, type *service account*) met een rol die de rechten hieronder heeft,
en daarvan een API-token. Een beheerder (superuser) kan alles. Mist het token een recht, dan valt alleen dat deel
weg; de rest van de tegel blijft werken.

| Recht in Authentik (RBAC) | Wat de tegel ermee toont |
|---|---|
| geen (elk geldig token) | versie, en of de API antwoordt (check *API van de tegel*) |
| `authentik_core.view_user` | aantal actieve gebruikers, de beheerders en de accounts die 90 dagen niet inlogden |
| `authentik_stages_authenticator_totp.view_totpdevice` en `authentik_stages_authenticator_webauthn.view_webauthndevice` (en voor Duo, sms en e-mail hetzelfde) | de accounts zonder tweede factor |
| `authentik_events.view_event` | (mislukte) logins van 24 uur, de laatste logins, mislukte logins per IP, rood bij een aanval, verdachte verzoeken en fouten |
| `authentik_outposts.view_outpost` | outposts en of ze verbonden zijn, rood als er een wegvalt |
| `authentik_crypto.view_certificatekeypair` | certificaten in het mini dashboard en in Tokenverval |
| `authentik_core.view_application` | de tabel met applicaties |
| `authentik_policies.view_policybinding` (met `view_application`) | welke apps voor elke gebruiker open staan |
| `authentik_core.view_token` | het verval van het eigen API-token in Tokenverval, en de tokens die nooit verlopen |
| `authentik_tasks.view_task` (of oudere versies: `authentik_events.view_systemtask`) | mislukte systeemtaken |
| superuser (systeeminfo) | het aantal workers |

Rechten geef je in Authentik bij Directory → Roles → je rol → *Assigned global permissions*. Zet de rol daarna op een
groep waar het service account in zit.

## Wat het dashboard controleert

- OIDC: handtekening van het ID-token (JWKS), issuer, audience, nonce, PKCE en (standaard) `amr` met een tweede factor.
  Alleen een gekoppeld account (vaste ID) komt binnen.
- Forward-auth: de naam en groepen tellen alleen met het juiste geheim (`X-Homepage-Forward-Secret`, versleuteld
  bewaard, vergeleken in constante tijd). Een fout geheim telt als poging en staat in het auditlog.
- Elke aanmelding staat in het auditlog met de methode (wachtwoord, authentik, forward) en eventueel de groep.
