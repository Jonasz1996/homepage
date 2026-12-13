# De openbare statuspagina

Een pagina zonder login op `/status`, zoals de statuspagina van Uptime Kuma. Je kiest zelf welke tegels erop staan en
onder welke naam. Bezoekers zien alleen of het werkt, de uptime en de storingen. Ze zien niets over hoe je netwerk in
elkaar zit.

Standaard staat de pagina uit. Zolang ze uit staat, geven `/status`, de badges en de feed een 404.

---

## Aanzetten

1. **Instellingen → Openbare statuspagina**.
2. Vink *statuspagina aan* aan. Geef een titel en, als je wil, een uitleg bovenaan.
3. Vink de tegels aan die erop moeten. Per tegel kan je een **naam op de pagina** geven, bv. "Films" in plaats van
   "plex-lxc-104". Laat je het leeg, dan komt de naam van de tegel erop.
4. *Opslaan*. Open `/status` in een privévenster om te zien wat een bezoeker ziet.

Per tegel kan je ook een **sectie** geven, bv. "Media" of "Thuis": tegels met dezelfde sectie staan samen onder die
kop, zoals de groepen op de statuspagina van Uptime Kuma. Geef je geen enkele tegel een sectie, dan is het één lijst.

Een tegel die je later verwijdert, verdwijnt vanzelf van de pagina. De tegels staan in dezelfde volgorde als in het
dashboard.

---

## Wat erop staat

- **Bovenaan** de totale stand: *alles werkt*, *storing* (met het aantal) of *onderhoud*.
- **Per tegel**:
  - up, down, onderhoud of `?` (nog geen check, of de check is gepauzeerd);
  - de uptime over 24 uur, 7 dagen en 30 dagen;
  - een balk van 30 dagen, één streepje per dag (UTC);
  - in onderhoud: tot wanneer.
- **Storingen van de laatste 7 dagen**: welke tegel, van wanneer tot wanneer, en hoe lang. Lopende storingen staan
  bovenaan. Er staan er hoogstens 20.
- **Uitleg bij een storing** (optioneel): onderaan het venster staan de storingen van de week. Zet er een korte tekst
  bij ("schijf vervangen, werkt weer"), dan staat die onder de storing en in de feed. Leeg maken haalt ze weg.
- **Gepland onderhoud**: wat de komende 7 dagen begint, uit **Beheer → Gepland onderhoud**, voor de tegels op de
  pagina (een venster op een groep telt voor de gekozen tegels in die groep). Er staat van wanneer tot wanneer en de
  namen op de pagina, niet de naam van het venster. Hoogstens 20.
- **Tegels per tag**: het filter boven de lijst kent ook `#tag`, en *alle met die tag kiezen* vinkt in één keer alle
  tegels met een tag aan; *uitvinken* haalt ze er in één keer weer af (daarna nog Opslaan). De tags zelf komen nooit
  op de pagina.
- **Bericht bovenaan** (optioneel): bv. "Zaterdag 9:00-10:00 gepland onderhoud aan de NAS". Je kiest de soort *info*,
  *onderhoud* of *storing*, en daar hangt de kleur van af. Laat je het leeg, dan staat er geen bericht.

De pagina volgt het systeemthema van de bezoeker: licht of donker.

Bij een storing staat die ook in de titel van het tabblad (*(1 storing) Thuis*), bij onderhoud *(onderhoud) Thuis*:
zo zie je het in een vastgezet tabblad zonder ernaar te kijken.

Een open pagina ververst elke minuut. De server berekent ze hoogstens elke 30 seconden opnieuw, hoeveel bezoekers
er ook zijn.

---

## Responstijd

Met *gemiddelde responstijd van 24 uur tonen* staat naast de uptime van elke tegel hoe snel hij gemiddeld antwoordde
(buiten onderhoud), zoals op een statuspagina van Uptime Kuma. Standaard uit. Op een gsm valt het weg, net als de
uptime.

---

## Zoekmachines

Standaard vraagt het dashboard zoekmachines om `/status`, de badges en de feed niet op te nemen (`noindex`). Een badge
in een README of wiki blijft gewoon zichtbaar. Wil je dat `/status` wel gevonden wordt, vink dan *mag in
zoekmachines* aan. De badges, de feed en de rest van het dashboard (loginpagina, API) blijven altijd `noindex`.

---

## Wat er nooit op komt

- Adressen, IP's, poorten of URL's van tegels.
- Foutmeldingen (bv. `ConnectError 192.168.40.50`), notities, groepen en pagina's.
- Tegels die je niet aanvinkte, ook niet in de storingen.
- Responstijden (behalve op de ping-badge, als je die zelf ergens plaatst).

Een test (`test_statuspagina.py`) controleert dat bij elke wijziging.

---

## Badges

Per tegel op de pagina zijn er vier badges (SVG), zoals in Uptime Kuma, bv. voor een README of wiki:

| Badge | Adres | Kleur |
|---|---|---|
| status | `/api/openbaar/badge/<id>.svg` | groen up, rood down, oranje onderhoud, grijs `?` |
| uptime (24 uur) | `/api/openbaar/badge/<id>/uptime.svg` | groen vanaf 99%, oranje vanaf 95%, anders rood |
| ping (gemiddelde, laatste uur) | `/api/openbaar/badge/<id>/ping.svg` | groen onder 500 ms, oranje onder 2 s, anders rood |
| certificaat (dagen geldig) | `/api/openbaar/badge/<id>/certificaat.svg` | groen vanaf 14 dagen, oranje vanaf 3, anders rood; grijs `—` zonder certificaat |

Parameters (ronde 19):

- `?label=Mijn tekst`: een eigen tekst links op de badge (hoogstens 40 tekens), in plaats van de naam van de tegel.
- `uptime.svg?dagen=7` of `?dagen=30`: de uptime over 7 of 30 dagen (standaard 24 uur).
- `ping.svg?uur=24`: de gemiddelde responstijd over 24 uur (standaard het laatste uur).

De certificaatbadge toont wat de check zag: een HTTPS-check, of een TCP- of protocolcheck met TLS.

De markdown vind je in het venster: zet een vinkje bij de tegel, *Opslaan*, en klik dan op **badge** naast de tegel.
Op de badge staat de naam die je voor de pagina koos.

---

## De feed

De storingen en het bericht bovenaan staan ook in een Atom-feed op `/api/openbaar/status.atom`, zoals de abonnementen
van Statuspage. Plak dat adres in een feedlezer (bv. FreshRSS, Miniflux of Thunderbird). Onderaan `/status` staat
ook een link *volgen (feed)*.

- Je krijgt een item als een storing begint, en een nieuw item als ze voorbij is, met hoe lang ze duurde.
- Het bericht bovenaan is ook een item. Verander je de tekst, dan wordt het een nieuw item.
- Voor de feed gelden dezelfde regels als voor de pagina: alleen de gekozen tegels, met hun naam op de pagina.

---

## Van buitenaf

Bezoekers van buitenaf komen pas op `/status` als NPM (of de tunnel) dat doorlaat. Staat Authentik als forward-auth
voor het dashboard, zet dan in NPM (Advanced) een uitzondering zonder login, zoals in
[Authentik, B stap 4](authentik.md#b-forward-auth-via-npm):

```nginx
location ~ ^/(status$|api/openbaar/|assets/|favicon\.svg$|manifest\.webmanifest$) {
    proxy_pass $forward_scheme://$server:$port;
}
```

- `/status` is de pagina zelf, `/api/openbaar/` de gegevens, de badges en de feed.
- `/assets/`, het icoon en het manifest zijn de bestanden van de pagina. Daar staat geen enkel gegeven in.

Al het andere blijft achter Authentik. De routes onder `/api/openbaar/` antwoorden hoogstens 120 keer per minuut per
IP. Vraagt iemand vaker, dan krijgt die een 429 (*probeer zo opnieuw*).

Wil je de pagina alleen thuis? Laat de uitzondering in NPM dan gewoon weg.

---

## Problemen

- **"Er is hier geen statuspagina."**: de pagina staat uit. Zet ze aan in Instellingen → Openbare statuspagina.
- **Van buitenaf kom je op de login van Authentik, of de pagina blijft leeg**: de uitzondering in NPM ontbreekt of
  is onvolledig (zie hierboven; zonder `/assets/` laadt de pagina niet).
- **Een tegel staat op `?`**: die tegel heeft geen check, of de check is gepauzeerd. Geef hem een check in het
  dashboard.
- **Een badge geeft 404**: de tegel staat niet (meer) op de pagina, of de pagina staat uit.
- **De uptime toont `—`**: er zijn nog geen checks in die periode, bv. net na het toevoegen.
