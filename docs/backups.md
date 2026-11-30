# Back-ups

Het dashboard maakt zelf geen back-ups van je VM's en CT's: dat doen Proxmox en PBS. Het kijkt wel na of elke VM en
CT in een back-up zit, of die back-ups lukken, of er een tweede kopie is, en of je ze kan terugzetten. En het maakt
een back-up van zichzelf.

| | Waar | Wat |
|---|---|---|
| ⛁ | **hw → back-ups** | per VM/CT: in welke job, op hoeveel PBS'en, hoe oud, laatst teruggezet |
| ✓ | **back-ups (PBS)** op de PBS-tegel | per VM/CT de laatste back-up en de verify |
| ⇄ | **PBS-sync** (hw → back-ups) | een tweede PBS die elke nacht een kopie ophaalt |
| ↺ | **hersteltest** (mini dashboard van een PBS-tegel) | één keer per maand echt een CT terugzetten |
| 🏠 | **homepage zelf** (hw) | de database van het dashboard, elke nacht, en een kopie buiten de container |

Wat **nu** mis is (een VM in geen enkele job, een mislukte back-up) staat onder **! Aandacht**.

---

## Is alles gedekt? (hw → back-ups)

Elk half uur, per VM en CT:

- in welke **back-upjob** van Proxmox hij zit;
- op **hoeveel PBS'en** een kopie staat (ook in namespaces) en hoe oud de nieuwste is;
- wanneer hij voor het laatst met de **hersteltest** teruggezet is.

Kleuren:

- **rood**: in geen enkele job (dan komen er ook geen nieuwe back-ups), of op geen enkele PBS. Ook in **!** en in de
  knop hw.
- **oranje**: maar op één PBS, of een gestopte VM/CT zonder job.

Op de tegel van een CT of VM staat ⛁ met de laatste back-up, ook zonder integratie.

Rechten: het leestoken van Proxmox (PVEAuditor) en per PBS een tegel met DatastoreAudit.

---

## Lukken de back-ups? (de PBS-tegel)

Per VM/CT de laatste back-up en de verify-status:

- **oranje** als de laatste back-up ouder is dan 26 uur;
- **rood** bij een mislukte back-up of verify, of na 3 dagen niets.

Elk half uur kijkt de worker, en een nieuw probleem komt één keer in het meldingencentrum. Wil je het meteen weten,
laat Proxmox en PBS dan ook hun eigen meldingen sturen via een webhook (◉ → webhooks, zie
[Meldingen](meldingen.md)).

---

## Een tweede kopie (PBS-sync)

Onder **hw → back-ups** stelt het dashboard voor dat je tweede PBS elke nacht een kopie ophaalt van de PBS waar
Proxmox naartoe schrijft: welke datastores, een uur waarop geen back-up loopt, en of het past.

1. Lees het voorstel.
2. Plak de `proxmox-backup-manager`-commando's (een gebruiker `homepage-sync@pbs` met alleen leesrecht op de bron, een
   remote en een sync-job op het doel), of kies de knop die ze zelf via SSH uitvoert. Daarvoor staan beide PBS'en als
   SSH-host in de terminal, als root. De knop vraagt je 2FA-code, staat van buitenaf uit en komt in het auditlog.
3. Zet op het doel ook een prune-job, anders blijft de kopie groeien.

Een sync die al bestaat, ziet het dashboard alleen als het PBS-token ook de rol RemoteAudit op `/remote` heeft.

---

## Kan je terugzetten? (de hersteltest)

Een back-up die je nooit terugzette, is een hoop. Eén keer per maand zet de hersteltest een CT uit PBS terug op een
vrij ID (vanaf 9900), haalt de netwerkkaarten eraf, start hem, kijkt of hij na 30 s nog draait, en verwijdert hem
weer. Elke keer een andere CT, de langst niet geteste eerst. Het resultaat komt op de tijdlijn en in je meldingen.

Aanzetten: mini dashboard van een PBS-tegel → **hersteltest** (of `Ctrl+K` → "hersteltest"). Standaard staat hij uit.

Wat het nodig heeft:

- de PBS-datastore gekoppeld in Proxmox (Datacenter → Storage → Add → Proxmox Backup Server);
- een token met meer dan PVEAuditor: `VM.Allocate`, `VM.Config.Disk`, `VM.Config.Network`, `VM.Config.Options`,
  `VM.PowerMgmt` en `Datastore.AllocateSpace` op de doelopslag, `Datastore.Audit` op de PBS-opslag. Gebruik er een
  apart token voor, niet het leestoken.

Bevoorrechte (privileged) CT's en CT's met bind mounts kan alleen root@pam terugzetten: kies dan onder
*instellingen* alleen de gewone CT's.

---

## Het dashboard zelf

- **Elke nacht om 03:30** (`homepage-backup`) een dump van de database in `/var/backups/homepage`, zonder de
  logregels (de tabel is er na het terugzetten wel, maar leeg). De 5 nieuwste blijven.
- **Elke 1e van de maand om 04:15** (`homepage-backuptest`) zet de container de nieuwste dump echt terug in een
  tijdelijke database, kijkt of je account erin zit, telt de rijen en gooit de database weer weg. Het resultaat staat
  in hw → homepage zelf. Meteen testen: `systemctl start homepage-backuptest`.
- **Een kopie buiten de container**: elk uur de nieuwste dumps naar `/mnt/homepage-backup`, met `secret.key`
  versleuteld met een wachtzin die nergens bewaard wordt. Koppel er een NAS-share, PBS-opslag of USB-schijf aan:

  ```sh
  pct set <id> -mp0 /mnt/nas/homepage,mp=/mnt/homepage-backup   # op de Proxmox-node
  chown homepage: /mnt/homepage-backup                            # in de container
  systemctl restart homepage-worker
  ```

  Terugzetten staat in `LEESMIJ.txt` in die map. Zit de container al in een back-up van PBS, dan zitten de dumps en
  `secret.key` daar ook in.

Zonder `secret.key` zijn de sleutels van je API's niet te lezen: bewaar de wachtzin buiten het dashboard (bv. in
je wachtwoordkluis). Het noodplan (Infrastructuur → Noodplan) zegt welke sleutels je nodig hebt en waar ze liggen.

---

## Problemen

- **Een VM staat rood "in geen enkele job"**: voeg hem toe aan een back-upjob in Proxmox (Datacenter → Backup).
- **"Op geen enkele PBS" terwijl er wel back-ups zijn**: het dashboard heeft voor die PBS geen tegel met
  DatastoreAudit, of de back-ups staan in een namespace die het token niet mag zien.
- **De hersteltest faalt met een rechtenfout**: het token mist een van de rechten hierboven; **! → instellingen**
  zegt welk.
- **De kopie buiten de container meldt een verouderde sleutel**: `secret.key` veranderde (bv. na een herinstallatie).
  Stel de wachtzin opnieuw in.
