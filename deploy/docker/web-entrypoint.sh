#!/bin/sh
# nginx van het image "web": dezelfde configuratie als install.sh (deploy/nginx.conf en nginx-map.conf), met de API in
# de container "api". HOMEPAGE_NPM_IP: het IP van je reverse proxy; zonder blijft het LAN open (zoals install.sh).
set -eu
D=/opt/homepage/deploy
NPM_IP=${HOMEPAGE_NPM_IP:-}
LAN_DICHT=1
if [ -z "$NPM_IP" ]; then NPM_IP=192.0.2.1; LAN_DICHT=0; fi
case "${HOMEPAGE_LAN_OPEN:-}" in 1|true|yes|ja|aan) LAN_DICHT=0 ;; esac
LAN_GEO=""
for n in $(echo "${HOMEPAGE_LAN_NETS:-}" | tr ',' ' '); do
  case "$n" in *[!0-9a-fA-F.:/]*) echo "HOMEPAGE_LAN_NETS: $n overgeslagen" ;; */*) LAN_GEO="$LAN_GEO$n lan; " ;; esac
done
UPSTREAM=${HOMEPAGE_API_UPSTREAM:-api:8000}
NPM_IP_RE=$(echo "$NPM_IP" | sed 's/\./\\\\./g')
mkdir -p /etc/nginx/snippets
sed "s/__NPM_IP_RE__/$NPM_IP_RE/; s/__LAN_DICHT__/$LAN_DICHT/; s#__LAN_NETS__#$LAN_GEO#" "$D/nginx-map.conf" \
  > /etc/nginx/conf.d/homepage-map.conf
cp "$D/nginx-headers.conf" /etc/nginx/snippets/homepage-headers.conf
: > /etc/nginx/snippets/homepage-tls.conf
sed "s/__NPM_IP__/$NPM_IP/; s#http://127.0.0.1:8000#http://$UPSTREAM#g" "$D/nginx.conf" > /etc/nginx/conf.d/homepage.conf
[ -e /proc/net/if_inet6 ] || sed -i '/listen \[::\]/d' /etc/nginx/conf.d/homepage.conf
