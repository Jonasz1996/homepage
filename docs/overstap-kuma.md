# Overstappen van Uptime Kuma

De homepage vervangt Uptime Kuma: dezelfde soorten checks, push-adressen in hetzelfde formaat
(`/api/push/<token>?status=up&msg=OK&ping=`), meldingen hier en op je gsm, en een statuspagina met badges. Zo zet je
je monitors in één keer over.

## 1. Exporteren uit Kuma

In Uptime Kuma: **Settings → Backup → Export**. Je krijgt een JSON-bestand (`Uptime_Kuma_Backup_....json`). Het
bevat je monitors en meldingskanalen, met tokens: bewaar het niet op een gedeelde plek en wis het na de overstap.

## 2. Importeren

In de homepage: **Beheer → Dashboard bewerken → import**, kies het JSON-bestand, sleep het op het tekstvak of plak de inhoud en klik op importeren. Alles komt
op een nieuwe pagina *Uptime Kuma*; groepen uit Kuma worden groepen. Daarna kun je tegels verslepen naar hun
gewone pagina en de lege pagina weghalen.

Eerst kijken kan: **Voorvertoning** toont welke tegels er komen, met welke check, en welke monitors zonder check
meekomen en waarom. Er wordt dan nog niets bewaard. Vink uit wat je niet wilt: die monitors komen niet mee.

## Wat er meekomt

| Kuma | Homepage |
|---|---|
| HTTP(s) | HTTP-check, met *ignore TLS* (eigen certificaat), methode (ook PUT, PATCH, DELETE en OPTIONS), extra statuscodes, body, headers, time-out, *max redirects* 0 (niet volgen) en *cache buster* |
| HTTP(s) - Keyword | HTTP-check met woord, hoofdlettergevoelig zoals in Kuma (ook *invert keyword*: het woord mag er niet staan) |
| HTTP(s) - Json Query | HTTP-check met het JSON-pad (`$.status`) en bij *==* de verwachte waarde; een andere voorwaarde (`>`, *contains*) of een JSONata-functie niet |
| HTTP(s) - Browser Engine | gewone HTTP-check op hetzelfde adres |
| TCP Port | TCP-check `host:poort` |
| Ping | ping-check (3 pakketten, met pakketverlies), met de *packet size* en (Kuma 2.0) het aantal pakketten |
| DNS | DNS-check met het soort record (A, AAAA, CNAME, MX, TXT, NS, SRV, CAA, PTR, SOA), de eerste DNS-server en de poort |
| Push | push-check, met een **nieuw** adres (zie hieronder) |
| Redis, PostgreSQL, MySQL/MariaDB, MongoDB | dezelfde soort check op host:poort uit de verbindingsstring (zonder wachtwoord) |
| SQL Server | SQL Server-check op host:poort uit de verbindingsstring (zonder wachtwoord) |
| RabbitMQ | RabbitMQ-check (AMQP op 5672) op de host van de eerste node |
| Kafka Producer | Kafka-check op de eerste broker |
| MQTT | MQTT-check |
| SNMP | SNMP-check met de community, de OID en de verwachte waarde |
| SMTP | TCP-check, met TLS of STARTTLS zoals in Kuma |
| Steam Game Server, GameDig met een Source-spel (Counter-Strike, TF2, Rust, Valheim, ...) | gameserver-check |
| Game server (GameDig) met *minecraft* | Minecraft-check |
| WebSocket Upgrade | websocket-check (met *ignore TLS*) |
| Group | een groep |

Ook: het interval (minstens 15 s), *retries* (wordt *down na* retries + 1 mislukte checks), *heartbeat retry
interval* (sneller opnieuw bij twijfel), *resend notification every X heartbeats* (een herinnering zolang het down is,
omgerekend naar uren), *upside down* (wordt *omgekeerd*), of de monitor actief was (anders een gepauzeerde check) en
de **tags** (`naam` of `naam:waarde`, zoek ze met `#naam` in de zoekbalk).

**Wat niet meekomt, staat in de voorvertoning** bij de tegel, in het oranje: aanmelding (basic auth, NTLM, OAuth2,
een clientcertificaat), headers met een geheim (Authorization, een token, een cookie) en een JSON-voorwaarde die hier
niet bestaat. Wachtwoorden en sleutels komen nooit in een check: zet zo'n app als tegel met een integratie (de sleutels
versleuteld) of met de check *API van de tegel*. De melding bij een verlopend certificaat staat hier standaard aan,
ook als ze in Kuma uit stond.

**Meldingen per monitor**: een ntfy-melding in Kuma wordt *Melden: ook meteen via ntfy*; een webhook, Discord, Slack,
Mattermost, Rocket.Chat, Teams of Google Chat wordt de **webhook** van de check (de eerste per monitor). Telegram, mail
en de rest niet: die gaan hier via het meldingencentrum, web push en ntfy.

Niet mee: andere soorten (Docker container, GameDig-spellen zonder Source-query, gRPC, RADIUS, Tailscale Ping, ...): die worden gewone links en staan na het
importeren in de lijst *zonder check*. Een Docker-container check je hier via je Portainer-tegel (soort *container*).
De statuspagina van Kuma komt niet mee: stel ze opnieuw in ([Statuspagina](statuspagina.md)).

## 3. Push-adressen vervangen

De tokens van Kuma komen niet mee: elke push-check krijgt hier een eigen geheim adres. Open de details van de tegel
en kopieer het adres; in je script of cronjob verander je alleen de host en het token:

```
# was
curl -fsS "https://kuma.jbogaert.be/api/push/AbC123?status=up&msg=OK&ping="
# wordt
curl -fsS "https://homepage.jbogaert.be/api/push/<nieuw token>?status=up&msg=OK&ping="
```

Achter Authentik (forward-auth) heeft `/api/push/` een uitzondering nodig in NPM; zie [Openbare adressen](api.md).

## 4. Kuma uitzetten

Laat Kuma en de homepage een dag naast elkaar lopen. Kloppen de tegels (groen waar Kuma groen was) en komen de
push-signalen binnen, zet Kuma dan uit en wis het back-upbestand.
