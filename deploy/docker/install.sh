#!/usr/bin/env bash
# One-line Docker install / installatie met Docker in één regel:
#   curl -fsSL https://raw.githubusercontent.com/Jonasz1996/homepage/main/deploy/docker/install.sh | bash
# Options (env): DIR (default ./homepage), HOMEPAGE_VERSION (default latest), HTTP_PORT (8080),
#   HOMEPAGE_TAAL (en|nl), RAW (base URL of the raw files, for a fork or mirror).
# Running it again keeps .env and only pulls the newest images.
set -euo pipefail

RAW="${RAW:-https://raw.githubusercontent.com/Jonasz1996/homepage/main}"
DIR="${DIR:-$PWD/homepage}"

fout() { echo "error: $*" >&2; exit 1; }

command -v docker >/dev/null || fout "Docker is not installed (https://docs.docker.com/engine/install/)."
docker compose version >/dev/null 2>&1 || fout "the Docker Compose plugin is missing (docker compose)."
command -v curl >/dev/null || fout "curl is not installed."

mkdir -p "$DIR"
cd "$DIR"
echo "homepage -> $DIR"
curl -fsSL "$RAW/docker-compose.yml" -o docker-compose.yml.new
mv docker-compose.yml.new docker-compose.yml

if [ ! -f .env ]; then
  curl -fsSL "$RAW/deploy/docker/env.example" -o .env.new
  if command -v openssl >/dev/null; then
    pw="$(openssl rand -hex 24)"
  else
    pw="$(head -c 48 /dev/urandom | od -An -tx1 | tr -d ' \n' | head -c 48)"
  fi
  sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$pw/" .env.new
  [ -n "${HOMEPAGE_VERSION:-}" ] && sed -i "s/^HOMEPAGE_VERSION=.*/HOMEPAGE_VERSION=$HOMEPAGE_VERSION/" .env.new
  [ -n "${HTTP_PORT:-}" ] && sed -i "s/^HTTP_PORT=.*/HTTP_PORT=$HTTP_PORT/" .env.new
  [ -n "${HOMEPAGE_TAAL:-}" ] && sed -i "s/^HOMEPAGE_TAAL=.*/HOMEPAGE_TAAL=$HOMEPAGE_TAAL/" .env.new
  chmod 600 .env.new
  mv .env.new .env
  echo "new .env with a random database password"
else
  echo ".env exists, kept"
fi

docker compose pull
docker compose up -d

echo "waiting for the API..."
for _ in $(seq 1 60); do
  docker compose exec -T api python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/ping',timeout=3)" \
    >/dev/null 2>&1 && break
  sleep 2
done

port="$(sed -n 's/^HTTP_PORT=//p' .env)"
code="$(docker compose logs api 2>/dev/null | sed -n 's/.*(setup code for the first account): *//p' | tail -1)"
echo
echo "Ready: http://$(hostname -I 2>/dev/null | awk '{print $1}'):${port:-8080}"
[ -n "$code" ] && echo "Setup code for the first account: $code"
echo "Update later: cd $DIR && docker compose pull && docker compose up -d"
