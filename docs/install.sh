#!/usr/bin/env bash
# homepage: install or update with Docker in one line (Linux).
#
#   curl -fsSL https://docs.jbogaert.be/homepage/install.sh | bash
#
# Running the same command again updates: the existing .env is never overwritten, only compose.yaml and the images
# are refreshed. Options (environment variables):
#   HOMEPAGE_DIR     install directory (default /opt/homepage)
#   HTTP_PORT        port of the dashboard on this host (default 8080; only used for a new .env)
#   HOMEPAGE_TAAL    default language, en or nl (default en; only used for a new .env)
#   NONINTERACTIVE=1 do not ask anything: install Docker without asking when it is missing
#   HOMEPAGE_RAW     base URL of the repository files (a fork or a mirror)
set -euo pipefail

REPO="homepage"
RAW="${HOMEPAGE_RAW:-https://raw.githubusercontent.com/jbogaert-labs/${REPO}/main}"
DOCS="https://docs.jbogaert.be/${REPO}/"
DIR="${HOMEPAGE_DIR:-/opt/${REPO}}"

# Minimum and recommended requirements: the same values as the table in README.md and docs/install.md.
MIN_RAM_MB=1024
REC_RAM_MB=2048
MIN_DISK_GB=5
REC_DISK_GB=20

say() { printf '==> %s\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }
fail() { printf 'error: %s\n' "$*" >&2; exit 1; }

# Root for /opt and for installing Docker; otherwise sudo.
SUDO=""
if [ "$(id -u)" -ne 0 ]; then
  command -v sudo >/dev/null 2>&1 || fail "run as root or install sudo."
  SUDO="sudo"
fi

# Ask a yes/no question on the terminal, also when the script itself comes from a pipe (curl | bash).
ask() {
  local answer=""
  if [ "${NONINTERACTIVE:-0}" = "1" ]; then
    return 0
  fi
  if [ ! -r /dev/tty ]; then
    fail "$1 (no terminal to ask; run with NONINTERACTIVE=1 to answer yes)"
  fi
  printf '%s [y/N] ' "$1" > /dev/tty
  read -r answer < /dev/tty || true
  case "$answer" in
    y|Y|yes|YES|j|J|ja|JA) return 0 ;;
    *) return 1 ;;
  esac
}

command -v curl >/dev/null 2>&1 || fail "curl is not installed."

# 1. CPU architecture.
arch="$(uname -m)"
case "$arch" in
  x86_64|amd64) arch=amd64 ;;
  aarch64|arm64) arch=arm64 ;;
  *) fail "unsupported CPU architecture: $arch (amd64 or arm64 needed)." ;;
esac
say "CPU: $arch, $(nproc 2>/dev/null || echo '?') core(s)"

# 2. Memory.
ram_mb=$(awk '/^MemTotal:/ { printf "%d", $2 / 1024 }' /proc/meminfo 2>/dev/null || echo 0)
if [ "$ram_mb" -lt "$MIN_RAM_MB" ]; then
  fail "${ram_mb} MB RAM, at least ${MIN_RAM_MB} MB needed."
elif [ "$ram_mb" -lt "$REC_RAM_MB" ]; then
  warn "${ram_mb} MB RAM; ${REC_RAM_MB} MB is recommended."
fi
say "RAM: ${ram_mb} MB"

# 3. Free disk space where the data will live (Docker's data root, usually /var/lib/docker).
disk_path=/var/lib/docker
[ -d "$disk_path" ] || disk_path=/var/lib
disk_gb=$(df -Pk "$disk_path" | awk 'NR == 2 { printf "%d", $4 / 1048576 }')
if [ "$disk_gb" -lt "$MIN_DISK_GB" ]; then
  fail "${disk_gb} GB free on ${disk_path}, at least ${MIN_DISK_GB} GB needed."
elif [ "$disk_gb" -lt "$REC_DISK_GB" ]; then
  warn "${disk_gb} GB free on ${disk_path}; ${REC_DISK_GB} GB is recommended."
fi
say "Free disk: ${disk_gb} GB"

# 4. Docker, if needed installed with the official script from get.docker.com.
if ! command -v docker >/dev/null 2>&1; then
  if ask "Docker is not installed. Install it now with https://get.docker.com?"; then
    say "Installing Docker"
    curl -fsSL https://get.docker.com -o /tmp/get-docker.sh
    $SUDO sh /tmp/get-docker.sh
    rm -f /tmp/get-docker.sh
  else
    fail "Docker is needed: https://docs.docker.com/engine/install/"
  fi
fi
DOCKER="docker"
if ! docker info >/dev/null 2>&1; then
  if [ -n "$SUDO" ] && $SUDO docker info >/dev/null 2>&1; then
    DOCKER="$SUDO docker"
  else
    $SUDO systemctl start docker 2>/dev/null || true
    $SUDO docker info >/dev/null 2>&1 || fail "Docker is installed but not running (systemctl start docker)."
    DOCKER="$SUDO docker"
  fi
fi

# 5. Compose v2 (docker compose, not the old docker-compose).
$DOCKER compose version >/dev/null 2>&1 || fail "Docker Compose v2 is missing (the docker compose plugin)."
say "$($DOCKER compose version | head -1)"

# 6. compose.yaml from the repository (always the newest: that is how the same command updates).
$SUDO mkdir -p "$DIR"
cd "$DIR"
say "Directory: $DIR"
tmp="$(mktemp)"
curl -fsSL "$RAW/compose.yaml" -o "$tmp"
$SUDO install -m 644 "$tmp" compose.yaml
rm -f "$tmp"

# 7. .env with random secrets, only when there is none yet: never overwrite an existing one.
if [ -f .env ]; then
  say ".env exists, kept (update)"
else
  rand() { od -An -N24 -tx1 /dev/urandom | tr -d ' \n'; }
  tmp="$(mktemp)"
  cat > "$tmp" <<ENV
# Made by install.sh on $(date -u +%Y-%m-%d). Kept on updates.
POSTGRES_PASSWORD=$(rand)
HOMEPAGE_VERSION=latest
HOMEPAGE_TAAL=${HOMEPAGE_TAAL:-en}
TZ=$(cat /etc/timezone 2>/dev/null || echo UTC)
HTTP_PORT=${HTTP_PORT:-8080}
SYSLOG_PORT=514
# IP of your reverse proxy (e.g. Nginx Proxy Manager). Empty = the whole LAN may open the dashboard directly.
HOMEPAGE_NPM_IP=
ENV
  $SUDO install -m 600 "$tmp" .env
  rm -f "$tmp"
  say "New .env with random secrets (chmod 600)"
fi

# 8. Start or update.
say "Pulling images"
$DOCKER compose pull
say "Starting"
$DOCKER compose up -d --remove-orphans

port="$($SUDO sed -n 's/^HTTP_PORT=//p' .env | tail -1)"
ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
code=""
for _ in $(seq 1 30); do
  code="$($DOCKER compose logs api 2>/dev/null | sed -n 's/.*(setup code for the first account): *//p' | tail -1)"
  [ -n "$code" ] && break
  sleep 2
done

echo
say "Ready: http://${ip:-localhost}:${port:-8080}"
[ -n "$code" ] && say "Setup code for the first account: $code"
say "Documentation: $DOCS"
say "Update later: run the same command again."
