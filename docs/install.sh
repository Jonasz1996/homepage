#!/usr/bin/env bash
# homepage installer v2: install or update with Docker in one line (Linux).
#
#   curl -fsSL https://docs.jbogaert.be/homepage/install.sh | bash
#
# What it does:
#   1. shows this machine next to the minimum and recommended requirements (CPU, memory, disk);
#   2. asks to install Docker with https://get.docker.com when it is missing, and checks Docker Compose v2;
#   3. new install: checks that the ports are free (web interface, syslog) and lets you choose others when they are not;
#   4. new install: asks the default language (English or Dutch);
#   5. asks to serve the dashboard over HTTPS with a self-signed certificate made with openssl;
#   6. downloads compose.yaml of the matching release (the version pinned in .env, else the latest) to /opt/homepage;
#   7. creates /opt/homepage/.env with random secrets (mode 600), unless it already exists;
#   8. runs "docker compose pull" and "docker compose up -d";
#   9. new install: shows the setup code for the first account; update: offers to restore an account that cannot
#      sign in (temporary password, 2FA off).
# Running the same command again updates: .env is never overwritten, only compose.yaml and the images are refreshed.
#
# Options (after "bash -s --", e.g. curl ... | bash -s -- --https):
#   --reset-admin        only restore an account that cannot sign in, then stop
#   --https              set up HTTPS (also on an existing install), without asking
#   --no-https           do not set up HTTPS and do not ask
#   --renew-cert         make a new self-signed certificate (e.g. after a new IP address)
#   --yes                answer every question with its default (same as NONINTERACTIVE=1)
#
# Environment variables:
#   HOMEPAGE_DIR         install directory (default /opt/homepage)
#   HTTP_PORT            port of the web interface for a new install (default 8080)
#   HTTPS_PORT           port over https when HTTPS is set up (default 8443)
#   SYSLOG_PORT          port of the syslog receiver for a new install (default 514, udp and tcp)
#   HOMEPAGE_TAAL        default language for a new install: en or nl (default: ask, otherwise en)
#   HOMEPAGE_HTTPS       1: set up HTTPS without asking; 0: do not
#   HOMEPAGE_TLS_NAMES   extra host names or IP addresses for the certificate, comma separated
#   NONINTERACTIVE=1     no questions: install Docker when it is missing, take the next free port
#   HOMEPAGE_SKIP_CHECKS=1  continue when this machine is below the minimum requirements
#   HOMEPAGE_REPO        owner/repo for releases and compose.yaml (a fork; default jbogaert-labs/homepage)
#   HOMEPAGE_RAW         base URL of the repository files (a mirror); skips the release lookup
#
# Everything runs inside main(), so a download that breaks off halfway does nothing.
set -euo pipefail

# Requirements, the same values as in README.md and docs/install.md: the minimum runs the dashboard with a few dozen
# tiles; the recommendation leaves room for the log viewer, the history of a year and the nightly backups.
MIN_CPUS=1
REC_CPUS=2
MIN_RAM_MB=512
REC_RAM_MB=1024
MIN_DISK_MB=3072
REC_DISK_MB=5120

DOCS_URL="https://docs.jbogaert.be/homepage/"
REPO="${HOMEPAGE_REPO:-jbogaert-labs/homepage}"

say() { printf '==> %s\n' "$*"; }
warn() { printf 'Warning: %s\n' "$*" >&2; }
die() {
  printf 'Error: %s\n' "$*" >&2
  exit 1
}

# Run a command as root: directly when we are root, otherwise with sudo.
as_root() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  else
    sudo "$@"
  fi
}

has_tty() {
  [ "${NONINTERACTIVE:-0}" != 1 ] && (exec </dev/tty) 2>/dev/null
}

# Ask a yes/no question on the terminal (stdin is this script when it comes from curl). $2 is the answer for Enter
# and without a terminal: y or n.
ask_yes() {
  local answer="" default=${2:-n}
  if ! has_tty; then
    [ "$default" = y ]
    return
  fi
  printf '%s' "$1" >/dev/tty
  read -r answer </dev/tty || answer=""
  [ -n "$answer" ] || answer=$default
  case "$answer" in
    [yY] | [yY][eE][sS] | [jJ] | [jJ][aA]) return 0 ;;
    *) return 1 ;;
  esac
}

# Ask for a value on the terminal; prints the answer, or $2 for Enter and without a terminal.
ask_value() {
  local answer=""
  if has_tty; then
    printf '%s' "$1" >/dev/tty
    read -r answer </dev/tty || answer=""
  fi
  printf '%s' "${answer:-$2}"
}

# Free space in MB on the file system that holds $1 (or its nearest existing parent).
free_mb() {
  local path=$1
  while [ ! -e "$path" ] && [ "$path" != "/" ]; do
    path=$(dirname "$path")
  done
  df -Pk "$path" | awk 'NR == 2 { print int($4 / 1024) }'
}

# Value of KEY in an existing .env (last one wins), or the default.
env_value() {
  local file=$1 key=$2 default=$3 value
  value=$(as_root sed -n "s/^${key}=//p" "$file" | tail -n 1)
  printf '%s' "${value:-$default}"
}

# Set KEY=VALUE in an existing .env: replace the line, or add it at the end.
env_set() {
  local file=$1 key=$2 value=$3 tmp
  tmp=$(mktemp)
  as_root cat "$file" >"$tmp"
  if grep -q "^${key}=" "$tmp"; then
    awk -v k="$key" -v v="$value" 'BEGIN { FS = OFS = "=" } $1 == k { print k "=" v; next } { print }' "$tmp" >"$tmp.new"
  else
    { cat "$tmp"; printf '%s=%s\n' "$key" "$value"; } >"$tmp.new"
  fi
  as_root install -m 600 "$tmp.new" "$file"
  rm -f "$tmp" "$tmp.new"
}

random_hex() {
  od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'
}

check_requirements() {
  local docker_root=$1 machine arch cpus ram_mb disk_mb problems=()

  machine=$(uname -m)
  case "$machine" in
    x86_64 | amd64) arch=amd64 ;;
    aarch64 | arm64) arch=arm64 ;;
    *) die "this CPU ($machine) is not supported: the images exist for amd64 and arm64." ;;
  esac

  cpus=$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 1)
  ram_mb=$(awk '/^MemTotal:/ { print int($2 / 1024) }' /proc/meminfo)
  disk_mb=$(free_mb "$docker_root")

  # Per line: ok (recommended or more), min (between minimum and recommended), LOW (below the minimum). The kernel
  # keeps part of the memory for itself: a machine with 1 GB shows a bit less.
  local cpu_mark=ok ram_mark=ok disk_mark=ok
  [ "$cpus" -ge "$REC_CPUS" ] || cpu_mark=min
  [ "$cpus" -ge "$MIN_CPUS" ] || cpu_mark=LOW
  [ $((ram_mb * 10)) -ge $((REC_RAM_MB * 9)) ] || ram_mark=min
  [ $((ram_mb * 10)) -ge $((MIN_RAM_MB * 9)) ] || ram_mark=LOW
  [ "$disk_mb" -ge "$REC_DISK_MB" ] || disk_mark=min
  [ "$disk_mb" -ge "$MIN_DISK_MB" ] || disk_mark=LOW

  say "This machine ($arch) and what homepage needs:"
  printf '\n    %-16s %-16s %-12s %-14s\n' "" "This machine" "Minimum" "Recommended"
  printf '    %-16s %-16s %-12s %-14s %s\n' "CPU cores" "$cpus" "$MIN_CPUS" "$REC_CPUS" "$cpu_mark"
  printf '    %-16s %-16s %-12s %-14s %s\n' "Memory" "$ram_mb MB" "$MIN_RAM_MB MB" "$REC_RAM_MB MB" "$ram_mark"
  printf '    %-16s %-16s %-12s %-14s %s\n' "Free disk" "$disk_mb MB" "$MIN_DISK_MB MB" "$REC_DISK_MB MB" "$disk_mark"
  printf '    (free disk in %s)\n\n' "$docker_root"

  [ "$cpu_mark" != LOW ] || problems+=("at least $MIN_CPUS CPU core is needed")
  [ "$ram_mark" != LOW ] || problems+=("at least $MIN_RAM_MB MB memory is needed (found $ram_mb MB)")
  [ "$disk_mark" != LOW ] || problems+=("at least $MIN_DISK_MB MB free disk space is needed in $docker_root (found $disk_mb MB)")
  if [ "${#problems[@]}" -gt 0 ]; then
    local p
    for p in "${problems[@]}"; do
      printf 'Error: %s\n' "$p" >&2
    done
    if [ "${HOMEPAGE_SKIP_CHECKS:-0}" = 1 ]; then
      warn "continuing anyway (HOMEPAGE_SKIP_CHECKS=1)"
    else
      die "this machine is below the minimum requirements ($DOCS_URL). Set HOMEPAGE_SKIP_CHECKS=1 to install anyway."
    fi
  elif [ "$cpu_mark$ram_mark$disk_mark" = okokok ]; then
    say "Enough for homepage with everything on."
  else
    say "Enough for homepage; below the recommendation where it says 'min' (keep fewer log lines and history)."
  fi
}

ensure_docker() {
  local tmpdir=$1 version major

  if ! command -v docker >/dev/null 2>&1; then
    say "Docker is not installed."
    if [ "${NONINTERACTIVE:-0}" != 1 ] &&
      ! { has_tty && ask_yes "Install Docker now with the official script from https://get.docker.com? [Y/n] " y; }; then
      die "homepage needs Docker. Install it (https://docs.docker.com/engine/install/) and run this command again, or run it with NONINTERACTIVE=1 to install Docker without asking."
    fi
    say "Installing Docker"
    curl -fsSL https://get.docker.com -o "$tmpdir/get-docker.sh" || die "could not download https://get.docker.com"
    as_root sh "$tmpdir/get-docker.sh" </dev/null
  fi

  if ! as_root docker info >/dev/null 2>&1; then
    # Freshly installed or stopped: try to start the service.
    if command -v systemctl >/dev/null 2>&1; then
      as_root systemctl enable --now docker >/dev/null 2>&1 || true
    elif command -v service >/dev/null 2>&1; then
      as_root service docker start >/dev/null 2>&1 || true
    fi
    as_root docker info >/dev/null 2>&1 ||
      die "Docker is installed but not running. Start it (for example: sudo systemctl start docker) and run this command again."
  fi

  version=$(as_root docker compose version --short 2>/dev/null) ||
    die "Docker Compose v2 is missing (the 'docker compose' command). Install the docker-compose-plugin package (https://docs.docker.com/compose/install/linux/) and run this command again."
  version=${version#v}
  major=${version%%.*}
  case "$major" in
    '' | *[!0-9]*) die "could not read the version of Docker Compose ($version)." ;;
  esac
  [ "$major" -ge 2 ] || die "Docker Compose $version is too old: homepage needs Compose v2 or newer."
  say "Docker $(as_root docker version --format '{{.Server.Version}}' 2>/dev/null || echo '?'), Compose $version"
}

# Is port $1 taken? $2: tcp (default) or both (tcp and udp, for syslog).
port_in_use() {
  local port=$1 proto=${2:-tcp}
  if command -v ss >/dev/null 2>&1; then
    [ -n "$(ss -Hltn "sport = :$port" 2>/dev/null || true)" ] && return 0
    [ "$proto" != both ] || [ -z "$(ss -Hlun "sport = :$port" 2>/dev/null || true)" ] || return 0
  elif command -v netstat >/dev/null 2>&1; then
    # No pipe into grep -q: with pipefail the writer can get SIGPIPE once grep stops (SC2337), and a taken port
    # then looked free.
    grep -Eq "[:.]$port\$" <<<"$(netstat -ltn 2>/dev/null | awk '{ print $4 }')" && return 0
    [ "$proto" != both ] || ! grep -Eq "[:.]$port\$" <<<"$(netstat -lun 2>/dev/null | awk '{ print $4 }')" || return 0
  fi
  # A port published by a stopped container is not listening yet but still taken by Docker.
  if command -v docker >/dev/null 2>&1; then
    grep -Eq "[:.]$port->" <<<"$(as_root docker ps -a --format '{{.Ports}}' 2>/dev/null)" && return 0
  fi
  return 1
}

valid_port() {
  case "$1" in
    '' | *[!0-9]*) return 1 ;;
  esac
  [ "$1" -ge 1 ] && [ "$1" -le 65535 ]
}

# Pick a free port for $1 (a name for the messages), starting at $2; $3: ports already taken by this installation
# (space separated); $4: tcp or both. Prints the port.
choose_port() {
  local what=$1 port=$2 taken=" ${3:-} " proto=${4:-tcp} start=$2 answer next
  while :; do
    if ! valid_port "$port"; then
      warn "'$port' is not a port number (1-65535)."
    elif [[ $taken == *" $port "* ]]; then
      warn "port $port is already used for another port of homepage."
    elif port_in_use "$port" "$proto"; then
      warn "port $port ($what) is already in use on this machine."
    else
      printf '%s' "$port"
      return 0
    fi
    if valid_port "$port"; then next=$((port + 1)); else next=$start; fi
    while port_in_use "$next" "$proto" || [[ $taken == *" $next "* ]]; do next=$((next + 1)); done
    if has_tty; then
      answer=$(ask_value "Port for $what [$next]: " "$next")
    else
      say "Taking port $next for $what instead." >&2
      answer=$next
    fi
    port=$answer
  done
}

# The release whose compose.yaml belongs to the images: the version pinned in .env (HOMEPAGE_VERSION), otherwise the
# latest release on GitHub. Empty if GitHub cannot be reached; the caller then falls back to main.
release_tag() {
  local env_file=$1 pinned tag
  pinned=$(as_root test -e "$env_file" && env_value "$env_file" HOMEPAGE_VERSION "" || true)
  case "$pinned" in
    "" | latest) ;;
    v[0-9]*) printf '%s' "$pinned"; return 0 ;;
    [0-9]*) printf 'v%s' "$pinned"; return 0 ;;
  esac
  tag=$(curl -fsSL --max-time 10 -H 'Accept: application/vnd.github+json' \
    "https://api.github.com/repos/$REPO/releases/latest" 2>/dev/null |
    sed -n 's/^ *"tag_name": *"\([^"]*\)".*/\1/p' | head -n 1)
  case "$tag" in v[0-9]* | [0-9]*) printf '%s' "$tag" ;; esac
}

# The address of this machine on the network (for the URL and the certificate).
host_address() {
  local host
  host=$(ip -4 route get 192.0.2.1 2>/dev/null | awk '{ for (i = 1; i < NF; i++) if ($i == "src") { print $(i + 1); exit } }' || true)
  [ -n "$host" ] || host=$(hostname -I 2>/dev/null | awk '{ print $1 }' || true)
  printf '%s' "${host:-localhost}"
}

write_env() {
  local file=$1 port=$2 syslog_port=$3 taal=$4 https_port=$5 tmp
  tmp=$(mktemp)
  cat >"$tmp" <<ENV
# homepage settings, created by install.sh on $(date -u +%Y-%m-%d). Kept on updates.
# Keep this file private. After a change, run "docker compose up -d" in this directory (or the install command again).
POSTGRES_PASSWORD=$(random_hex 24)
# "latest" follows each new release when you run the install command again; or pin one, e.g. v0.10.0.
HOMEPAGE_VERSION=latest
# Default language of this installation (en, nl); everyone can choose their own under Display → Language.
HOMEPAGE_TAAL=$taal
TZ=$(cat /etc/timezone 2>/dev/null || timedatectl show -p Timezone --value 2>/dev/null || echo UTC)
HTTP_PORT=$port
SYSLOG_PORT=$syslog_port
# IP of your reverse proxy (e.g. Nginx Proxy Manager). Empty = the whole LAN may open the dashboard directly.
HOMEPAGE_NPM_IP=
ENV
  if [ -n "$https_port" ]; then
    printf '# Port of https with the self-signed certificate in tls/ (compose.override.yaml).\nHTTPS_PORT=%s\n' "$https_port" >>"$tmp"
  fi
  as_root install -m 600 "$tmp" "$file"
  rm -f "$tmp"
}

# openssl on this machine, installed with the package manager after asking.
ensure_openssl() {
  command -v openssl >/dev/null 2>&1 && return 0
  say "openssl is not installed; it is needed to make the certificate."
  if [ "${NONINTERACTIVE:-0}" != 1 ] && ! { has_tty && ask_yes "Install openssl now? [Y/n] " y; }; then
    return 1
  fi
  if command -v apt-get >/dev/null 2>&1; then
    as_root apt-get update -qq </dev/null && as_root apt-get install -y -qq openssl </dev/null
  elif command -v dnf >/dev/null 2>&1; then
    as_root dnf install -y -q openssl </dev/null
  elif command -v yum >/dev/null 2>&1; then
    as_root yum install -y -q openssl </dev/null
  elif command -v apk >/dev/null 2>&1; then
    as_root apk add -q openssl </dev/null
  elif command -v zypper >/dev/null 2>&1; then
    as_root zypper -q install -y openssl </dev/null
  elif command -v pacman >/dev/null 2>&1; then
    as_root pacman -S --noconfirm openssl </dev/null
  fi
  command -v openssl >/dev/null 2>&1
}

# Self-signed certificate in $dir/tls (homepage.crt, homepage.key), valid 825 days (iPhone, iPad and macOS refuse a
# longer one, https://support.apple.com/103769), with the host name, every IP address of this machine and
# HOMEPAGE_TLS_NAMES as names. An existing certificate is kept (put your own there and it stays), unless $2 is 1, or it
# is one this installer made (tls/.installer, or an older self-signed one of more than 825 days) that expires within
# 30 days or is valid too long: then it is renewed and CERT_RENEWED=1 restarts the web container.
CERT_DAYS=825
CERT_RENEWED=0
own_cert_due() {
  local crt=$1 start end days
  as_root test -e "$(dirname "$crt")/.installer" || [ "$(as_root openssl x509 -in "$crt" -noout -subject -nameopt RFC2253 2>/dev/null | sed 's/^subject=//')" = \
    "$(as_root openssl x509 -in "$crt" -noout -issuer -nameopt RFC2253 2>/dev/null | sed 's/^issuer=//')" ] || return 1
  as_root openssl x509 -in "$crt" -noout -checkend 2592000 >/dev/null 2>&1 || return 0
  start=$(date -d "$(as_root openssl x509 -in "$crt" -noout -startdate 2>/dev/null | sed 's/^notBefore=//')" +%s 2>/dev/null) || return 1
  end=$(date -d "$(as_root openssl x509 -in "$crt" -noout -enddate 2>/dev/null | sed 's/^notAfter=//')" +%s 2>/dev/null) || return 1
  days=$(((end - start) / 86400))
  [ "$days" -gt "$CERT_DAYS" ]
}

make_certificate() {
  local dir=$1 renew=$2 tmpdir=$3 host fqdn san ip name
  if [ "$renew" != 1 ] && as_root test -s "$dir/tls/homepage.crt" && as_root test -s "$dir/tls/homepage.key"; then
    if command -v openssl >/dev/null 2>&1 && own_cert_due "$dir/tls/homepage.crt"; then
      say "The self-signed certificate expires soon or is valid too long for Apple devices: making a new one"
      CERT_RENEWED=1
    else
      say "Keeping the existing certificate in $dir/tls"
      return 0
    fi
  fi
  ensure_openssl || die "openssl is needed for HTTPS. Install it, or run the command again with --no-https."
  host=$(hostname -s 2>/dev/null || hostname)
  fqdn=$(hostname -f 2>/dev/null || echo "$host")
  san="DNS:$host,DNS:localhost,IP:127.0.0.1,IP:::1"
  [ "$fqdn" = "$host" ] || san="$san,DNS:$fqdn"
  for ip in $(hostname -I 2>/dev/null || true); do
    case ",$san," in *",IP:$ip,"*) ;; *) san="$san,IP:$ip" ;; esac
  done
  local IFS_OLD=$IFS
  IFS=,
  for name in ${HOMEPAGE_TLS_NAMES:-}; do
    name=$(printf '%s' "$name" | tr -d ' ')
    [ -n "$name" ] || continue
    if [[ $name =~ ^[0-9.]+$ || $name == *:* ]]; then
      san="$san,IP:$name"
    else
      san="$san,DNS:$name"
    fi
  done
  IFS=$IFS_OLD
  openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days "$CERT_DAYS" \
    -keyout "$tmpdir/homepage.key" -out "$tmpdir/homepage.crt" \
    -subj "/CN=$host" -addext "subjectAltName=$san" \
    -addext "keyUsage=digitalSignature,keyEncipherment" -addext "extendedKeyUsage=serverAuth" \
    >/dev/null 2>&1 || die "openssl could not make the certificate (it needs OpenSSL 1.1.1 or newer)."
  as_root install -d -m 750 "$dir/tls"
  as_root install -m 644 "$tmpdir/homepage.crt" "$dir/tls/homepage.crt"
  as_root install -m 600 "$tmpdir/homepage.key" "$dir/tls/homepage.key"
  as_root touch "$dir/tls/.installer"
  rm -f "$tmpdir/homepage.key"
  say "Made a self-signed certificate for: ${san//,/, }"
}

# The web container serves https itself on port 443 when it finds a certificate in /etc/homepage-tls. Docker Compose
# reads compose.override.yaml next to compose.yaml by itself; install.sh only rewrites this file, never .env.
write_https_override() {
  local dir=$1 tmp
  tmp=$(mktemp)
  cat >"$tmp" <<'YAML'
# HTTPS for homepage with the self-signed certificate in tls/, written by install.sh (it rewrites this file).
# Docker Compose reads it next to compose.yaml. Remove it (and HTTPS_PORT from .env) to stop serving https; then run
# "docker compose up -d". Your own certificate: replace tls/homepage.crt and tls/homepage.key (install.sh keeps them).
services:
  web:
    ports:
      - "${HTTPS_PORT:-8443}:443"
    volumes:
      - ./tls:/etc/homepage-tls:ro
YAML
  as_root install -m 644 "$tmp" "$dir/compose.override.yaml"
  rm -f "$tmp"
}

# An account that cannot sign in: a temporary password, 2FA off and every session signed out (homepage-beheer).
reset_admin() {
  local dir=$1 user
  (cd "$dir" && as_root docker compose exec -T api python -m app.beheer gebruikers </dev/null) || true
  user=$(ask_value "Username of the account to restore (Enter: the only one): " "")
  # shellcheck disable=SC2086 # an empty name is no argument
  (cd "$dir" && as_root docker compose exec api python -m app.beheer herstel $user)
}

wait_until_up() {
  local port=$1 i
  for i in $(seq 1 60); do
    if curl -fs -o /dev/null --noproxy '*' --max-time 3 "http://127.0.0.1:$port/api/ping" 2>/dev/null; then
      return 0
    fi
    [ "$i" -lt 60 ] && sleep 2
  done
  return 1
}

main() {
  local raw=${HOMEPAGE_RAW:-} tag
  local dir=${HOMEPAGE_DIR:-/opt/homepage}
  local https=${HOMEPAGE_HTTPS:-ask} renew_cert=0 only_admin=0
  local docker_root=/var/lib/docker new_install=0 port syslog_port taal host tmpdir sudo_hint="" https_port="" arg code

  for arg in "$@"; do
    case "$arg" in
      --reset-admin) only_admin=1 ;;
      --https) https=1 ;;
      --no-https) https=0 ;;
      --renew-cert) renew_cert=1 ;;
      --yes) export NONINTERACTIVE=1 ;;
      -h | --help)
        sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]:-/dev/null}" 2>/dev/null | sed 's/^# \{0,1\}//; /^set -euo/d' ||
          printf 'See %s\n' "$DOCS_URL"
        return 0
        ;;
      *) die "unknown option: $arg (see the top of install.sh or $DOCS_URL)" ;;
    esac
  done

  [ "$(uname -s)" = Linux ] || die "this installer is for Linux."
  command -v curl >/dev/null 2>&1 || die "curl is needed."
  if [ "$(id -u)" -ne 0 ]; then
    command -v sudo >/dev/null 2>&1 || die "run this as root, or install sudo."
    sudo_hint="sudo "
    say "Some steps need root: sudo may ask for your password."
    as_root true
  fi

  printf '\n  homepage installer v2\n  %s\n\n' "$DOCS_URL"

  tmpdir=$(mktemp -d)
  # shellcheck disable=SC2064 # expand now: tmpdir is local to main
  trap "rm -rf '$tmpdir'" EXIT

  if [ "$only_admin" = 1 ]; then
    as_root test -e "$dir/compose.yaml" || die "homepage is not installed in $dir (set HOMEPAGE_DIR)."
    has_tty || die "restoring an account needs a terminal."
    reset_admin "$dir"
    return 0
  fi

  if command -v docker >/dev/null 2>&1 && as_root docker info >/dev/null 2>&1; then
    docker_root=$(as_root docker info --format '{{.DockerRootDir}}' 2>/dev/null || echo /var/lib/docker)
  fi
  check_requirements "$docker_root"
  ensure_docker "$tmpdir"

  as_root test -e "$dir/.env" || new_install=1

  # Ports, language and HTTPS. A new install chooses them; an update keeps .env and only adds HTTPS when asked.
  if [ "$new_install" = 1 ]; then
    port=$(choose_port "the web interface" "${HTTP_PORT:-8080}")
    say "Web interface over http on port $port"
    syslog_port=$(choose_port "syslog (udp and tcp)" "${SYSLOG_PORT:-514}" "$port" both)
    say "Syslog receiver on port $syslog_port"
    taal=${HOMEPAGE_TAAL:-}
    while [ "$taal" != en ] && [ "$taal" != nl ]; do
      taal=$(ask_value "Default language: en (English) or nl (Nederlands) [en]: " en)
      taal=$(printf '%s' "$taal" | tr 'A-Z' 'a-z')
    done
  else
    port=$(env_value "$dir/.env" HTTP_PORT 8080)
    https_port=$(env_value "$dir/.env" HTTPS_PORT "")
  fi
  if [ -z "$https_port" ]; then
    if [ "$https" = ask ]; then
      if [ "$new_install" = 1 ]; then
        printf '\n  Without your own reverse proxy (such as Nginx Proxy Manager), homepage can serve https itself with a\n'
        printf '  self-signed certificate made with openssl (the browser warns about it once).\n\n'
        if ask_yes "Set up HTTPS with a self-signed certificate? [y/N] " n; then https=1; else https=0; fi
      else
        https=0
      fi
    fi
    if [ "$https" = 1 ]; then
      https_port=$(choose_port "https" "${HTTPS_PORT:-8443}" "$port ${syslog_port:-}")
      say "Web interface over https on port $https_port"
    fi
  fi

  # compose.yaml of the same release as the images (not main): a pinned version keeps its own compose file.
  if [ -z "$raw" ]; then
    tag=$(release_tag "$dir/.env")
    if [ -n "$tag" ]; then
      raw="https://raw.githubusercontent.com/$REPO/$tag"
    else
      warn "could not look up the latest release on GitHub; using compose.yaml from main."
      raw="https://raw.githubusercontent.com/$REPO/main"
    fi
  fi
  say "Downloading compose.yaml from $raw"
  curl -fsSL "$raw/compose.yaml" -o "$tmpdir/compose.yaml" || die "could not download $raw/compose.yaml"
  grep -q '^services:' "$tmpdir/compose.yaml" || die "$raw/compose.yaml is not a compose file."
  as_root install -d -m 755 "$dir"
  # Keep the previous file (compose.yaml is rewritten on every run: keep your own changes in another file).
  if as_root test -e "$dir/compose.yaml" && ! as_root cmp -s "$tmpdir/compose.yaml" "$dir/compose.yaml"; then
    as_root cp -p "$dir/compose.yaml" "$dir/compose.yaml.previous"
    say "Kept the previous compose.yaml as compose.yaml.previous"
  fi
  as_root install -m 644 "$tmpdir/compose.yaml" "$dir/compose.yaml"

  if [ "$new_install" = 1 ]; then
    write_env "$dir/.env" "$port" "$syslog_port" "$taal" "$https_port"
    say "Created $dir/.env with random secrets (mode 600)."
  else
    say "Keeping the existing $dir/.env"
    if [ -n "$https_port" ] && [ -z "$(env_value "$dir/.env" HTTPS_PORT "")" ]; then
      env_set "$dir/.env" HTTPS_PORT "$https_port"
      say "Added HTTPS to $dir/.env"
    fi
  fi
  if [ -n "$https_port" ]; then
    make_certificate "$dir" "$renew_cert" "$tmpdir"
    write_https_override "$dir"
  elif [ "$renew_cert" = 1 ]; then
    warn "--renew-cert: HTTPS is not set up here (no HTTPS_PORT in $dir/.env)."
  fi

  say "Downloading the images"
  (cd "$dir" && as_root docker compose pull </dev/null) ||
    die "could not download the images. Check the network, and HOMEPAGE_VERSION in $dir/.env."
  say "Starting homepage (database, API, worker, syslog, web interface${https_port:+, https})"
  (cd "$dir" && as_root docker compose up -d --remove-orphans </dev/null)
  # A new certificate: nginx reads it only after a restart.
  { [ "$renew_cert" = 1 ] || [ "$CERT_RENEWED" = 1 ]; } && [ -n "$https_port" ] &&
    { (cd "$dir" && as_root docker compose restart web >/dev/null 2>&1) || true; }

  host=$(host_address)
  port=$(env_value "$dir/.env" HTTP_PORT 8080)
  if wait_until_up "$port"; then
    say "homepage is running."
    if [ "$new_install" = 1 ]; then
      code=$(cd "$dir" && as_root docker compose logs api 2>/dev/null | sed -n 's/.*(setup code for the first account): *//p' | tail -1)
      [ -z "$code" ] || printf '\n  Setup code for the first account: %s\n' "$code"
    elif has_tty && ask_yes "Restore an account that cannot sign in (temporary password, 2FA off)? [y/N] " n; then
      reset_admin "$dir" || warn "the account was not restored."
    fi
  else
    warn "homepage did not answer on port $port within 2 minutes. Look at: cd $dir && ${sudo_hint}docker compose logs"
  fi

  printf '\n  Open homepage:  http://%s:%s\n' "$host" "$port"
  [ -z "$https_port" ] || printf '                  https://%s:%s (the browser warns once about the self-signed certificate)\n' "$host" "$https_port"
  printf '  Documentation:  %s\n  Files:          %s (compose.yaml, .env%s)\n' "$DOCS_URL" "$dir" "${https_port:+, compose.override.yaml, tls/}"
  printf '\nTo update later, run the same install command again. Account that cannot sign in: add "bash -s -- --reset-admin".\n'
}

main "$@"
