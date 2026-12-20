#!/usr/bin/env bash
# De eenklik-zelfupdate uit Beheer → Over & updates, als root (homepage-zelfupdate.service, gestart door
# homepage-zelfupdate.path zodra de API een aanvraag in $DIR/aanvraag.d legt). Niet voor een node van ClusterForge.
#
#   1. kopie van /etc/homepage (secret.key, homepage.env, ...) naar /var/backups/homepage/config-voor-zelfupdate-*.tar.gz
#   2. de gevraagde release (een tag) ophalen van de origin van /opt/homepage, nooit van een ander adres
#   3. install.sh: bouwt, maakt een kopie van de database (voor-update-*.dump), migreert, start de diensten.
#      Mislukt dat voor de database bijgewerkt is, dan zet install.sh zelf alles terug.
#   4. healthcheck: /api/healthz moet binnen 3 minuten ok antwoorden
#   5. mislukt 3 of 4 nadat de database al bijgewerkt was: automatisch homepage-terugzetten --ja (vorige code + de
#      database van vlak voor de update) en /etc/homepage terug uit de kopie van stap 1.
#
# Met de hand (als root) kan ook: homepage-zelfupdate --tag v1.2.3
# Status voor het dashboard: $DIR/status.json en $DIR/log (alleen root schrijft, groep homepage leest).

# Alles tussen { en }: install.sh zet onderweg een nieuwe versie van dit script op deze plaats.
{
set -euo pipefail

# De paden zijn alleen voor de test (tests/test_zelfupdate_echt.py) aan te passen; de dienst zet ze nooit.
DIR=${HOMEPAGE_ZU_DIR:-/var/lib/homepage-zelfupdate}
INBOX=$DIR/aanvraag.d
APP_DIR=${HOMEPAGE_ZU_APP:-/opt/homepage}
CONF_DIR=${HOMEPAGE_ZU_CONF:-/etc/homepage}
BK=${HOMEPAGE_ZU_BK:-/var/backups/homepage}
LOCK=${HOMEPAGE_ZU_LOCK:-/run/homepage-zelfupdate.lock}
HEALTH_URL=${HOMEPAGE_HEALTH_URL:-http://127.0.0.1/api/healthz}
HEALTH_SEC=${HOMEPAGE_HEALTH_SEC:-180}

[ "$(id -u)" -eq 0 ] || { echo "Voer uit als root."; exit 1; }
install -d -m 750 -o root -g homepage "$DIR"
install -d -m 770 -o root -g homepage "$INBOX"

TAG="" ID="" DOOR=""
if [ "${1:-}" = "--tag" ]; then
  TAG=${2:-}; ID=hand-$(date +%s); DOOR=root
else
  # De aanvraag van de API: alleen een gewoon bestand (geen link), alleen de regels die we kennen.
  f=$INBOX/aanvraag
  if [ -L "$f" ]; then rm -f "$f"; exit 0; fi
  [ -f "$f" ] || exit 0
  TAG=$(head -c 2048 "$f" | sed -n 's/^tag=//p' | head -1)
  ID=$(head -c 2048 "$f" | sed -n 's/^id=//p' | head -1 | tr -cd 'a-z0-9-' | head -c 40)
  DOOR=$(head -c 2048 "$f" | sed -n 's/^door=//p' | head -1 | tr -cd 'A-Za-z0-9._@-' | head -c 60)
  rm -f "$f"
  # Halve aanvragen van de API (.aanvraag.*) die blijven liggen: na een uur weg.
  find "$INBOX" -mindepth 1 -maxdepth 1 -mmin +60 -delete 2>/dev/null || true
fi

# Status als JSON, atomair (eerst een nieuw bestand, dan hernoemen): de groep homepage mag de map niet beschrijven.
START=$(date -Iseconds)
VAN=$(sed -n 's/^versie=//p' "$CONF_DIR/versie" 2>/dev/null || true)
json() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g' | tr -d '\000-\037'; }
status() {  # toestand stap bericht
  local tmp eind=""
  [ "$1" = bezig ] || eind=$(date -Iseconds)
  tmp=$(mktemp "$DIR/.status.XXXXXX")
  printf '{"id":"%s","tag":"%s","van":"%s","door":"%s","toestand":"%s","stap":"%s","bericht":"%s","start":"%s","eind":"%s"}\n' \
    "$(json "$ID")" "$(json "$TAG")" "$(json "$VAN")" "$(json "$DOOR")" "$1" "$2" "$(json "${3:-}")" "$START" "$eind" > "$tmp"
  chgrp homepage "$tmp" && chmod 640 "$tmp"
  mv -f "$tmp" "$DIR/status.json"
}

exec 9>"$LOCK"
flock -n 9 || { echo "Er loopt al een zelfupdate."; exit 1; }

# Het log: alles van deze keer (het venster toont het einde).
LOGTMP=$(mktemp "$DIR/.log.XXXXXX")
chgrp homepage "$LOGTMP" && chmod 640 "$LOGTMP"
mv -f "$LOGTMP" "$DIR/log"
exec > >(exec tee -a "$DIR/log") 2>&1
say() { printf '\n==> %s\n' "$*"; }

if [ -e /etc/systemd/system/cf-homepage-api.service ] || [ -d /etc/cf-homepage ] || [ -d /opt/cf-homepage ]; then
  status mislukt start "Deze homepage wordt door ClusterForge bijgewerkt: cluster → Specificatie → Wijzigen… → Versie → Toepassen."
  exit 1
fi
if ! [[ $TAG =~ ^v?[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.]{1,30})?$ ]]; then
  status mislukt start "Geen geldige versie gevraagd."
  exit 1
fi
[ -d "$APP_DIR/.git" ] || { status mislukt start "$APP_DIR is geen git-repository."; exit 1; }
grep -qxF "$APP_DIR" <<<"$(git config --global --get-all safe.directory 2>/dev/null)" || git config --global --add safe.directory "$APP_DIR" 2>/dev/null || true
PREV=$(git -C "$APP_DIR" rev-parse HEAD)

say "Zelfupdate naar $TAG (nu ${VAN:-${PREV:0:7}}, gevraagd door ${DOOR:-?})"

# 1. Kopie van de configuratie. De 3 nieuwste blijven.
status bezig backup "Kopie van /etc/homepage maken."
CONF_BK="$BK/config-voor-zelfupdate-$(date +%Y%m%d-%H%M%S).tar.gz"
install -d -m 750 -o postgres -g homepage "$BK"
( umask 077; tar -czf "$CONF_BK" -C / "${CONF_DIR#/}" )
echo "Kopie van de configuratie: $CONF_BK"
find "$BK" -maxdepth 1 -name 'config-voor-zelfupdate-*.tar.gz' | sort -r | tail -n +4 | xargs -r rm -f
# Plaats voor de kopie van de database: install.sh kijkt dat zelf na en breekt af voor er iets verandert.

# 2. De release ophalen, alleen van de eigen origin.
status bezig ophalen "Versie $TAG ophalen."
if ! git -C "$APP_DIR" fetch -q origin "refs/tags/$TAG:refs/tags/$TAG"; then
  status mislukt ophalen "Versie $TAG niet gevonden op $(git -C "$APP_DIR" remote get-url origin 2>/dev/null || echo origin). Er is niets veranderd."
  exit 1
fi
git -C "$APP_DIR" checkout -q -f --detach "refs/tags/$TAG"
NIEUW=$(git -C "$APP_DIR" rev-parse HEAD)

config_terug() {
  # /etc/homepage zoals voor de update, behalve wat install.sh/terugzetten over de draaiende versie bijhoudt.
  tar -xzf "$CONF_BK" -C / --exclude="${CONF_DIR#/}/versie" --exclude="${CONF_DIR#/}/nginx" \
    --exclude="${CONF_DIR#/}/kanaal" --exclude="${CONF_DIR#/}/branch" || echo "!! /etc/homepage terugzetten mislukt: $CONF_BK"
}

gezond() {
  local t=$((SECONDS + HEALTH_SEC))
  while [ "$SECONDS" -lt "$t" ]; do
    if grep -q '"ok": *true' <<<"$(curl -fsS --max-time 5 "$HEALTH_URL" 2>/dev/null)"; then return 0; fi
    sleep 5
  done
  return 1
}

terugdraaien() {  # reden
  say "Terugdraaien: $1"
  status bezig terugzetten "$1 Automatisch terug naar ${VAN:-${PREV:0:7}}."
  config_terug
  if homepage-terugzetten --ja && gezond; then
    status teruggezet terugzetten "$1 Automatisch teruggezet: ${VAN:-${PREV:0:7}} draait weer, met de database van vlak voor de update."
  else
    status mislukt terugzetten "$1 Ook automatisch terugzetten lukte niet. Op de container: homepage-terugzetten, of homepage-diagnose. Kopie van /etc/homepage: $CONF_BK."
  fi
  exit 1
}

# 3. Installeren (bouwt eerst, kopie van de database, migreert, start de diensten).
status bezig installeren "Bouwen, kopie van de database, database bijwerken en de diensten herstarten."
RC=0
HOMEPAGE_KANAAL=stabiel HOMEPAGE_PREV_COMMIT="$PREV" bash "$APP_DIR/deploy/install.sh" || RC=$?
DRAAIT=$(sed -n 's/^commit=//p' "$CONF_DIR/versie" 2>/dev/null || true)
if [ "$RC" -ne 0 ]; then
  if [ "$DRAAIT" != "$NIEUW" ]; then
    # install.sh zette zelf alles terug (code, venv, frontend); de database veranderde niet.
    git -C "$APP_DIR" checkout -q -f --detach "$PREV" 2>/dev/null || true
    config_terug
    if gezond; then
      status teruggezet installeren "Installeren van $TAG mislukte voor de database veranderde: ${VAN:-${PREV:0:7}} draait nog. Details in het log."
    else
      status mislukt installeren "Installeren van $TAG mislukte en de homepage antwoordt niet. Op de container: homepage-diagnose."
    fi
    exit 1
  fi
  terugdraaien "Installeren van $TAG mislukte nadat de database bijgewerkt was."
fi

# 4. Healthcheck.
status bezig healthcheck "Wachten tot de homepage gezond is."
gezond || terugdraaien "$TAG is geïnstalleerd, maar /api/healthz werd niet gezond binnen $HEALTH_SEC s."

# Wat bootstrap.sh ook onthoudt: een release = kanaal stabiel.
echo stabiel > "$CONF_DIR/kanaal"
rm -f "$CONF_DIR/branch"
status klaar klaar "Bijgewerkt naar $TAG."
say "Klaar: $TAG draait."
exit 0
}
