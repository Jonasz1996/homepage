# Images voor Docker Compose (compose.yaml): "app" (API, worker en syslog-ontvanger, Python) en "web" (nginx met
# de gebouwde frontend, dezelfde nginx-configuratie als install.sh). De GitHub Action bouwt ze naar GHCR.
#   docker build --target app -t homepage .      docker build --target web -t homepage-web .

FROM node:22-alpine AS frontend
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund --loglevel=error
COPY frontend/ ./
RUN npm run build --silent

FROM python:3.13-slim-trixie AS app
ARG VERSION=dev
ARG COMMIT=""
ARG BUILD_DATE=""
# owner/repo voor Over & updates: het image heeft geen .git, dus geen origin om de releases te vinden. De workflow
# geeft de eigen repository mee (een fork vindt zo zijn eigen releases); in .env te overschrijven.
ARG REPO=""
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    HOMEPAGE_VERSION_FILE=/app/versie HOMEPAGE_BEHEERD_DOOR=docker HOMEPAGE_API_URL=http://api:8000 \
    HOMEPAGE_RELEASE_REPO=$REPO
# ping-checks en pg_dump voor de back-up van het dashboard.
RUN apt-get update -q && apt-get install -y -q --no-install-recommends iputils-ping postgresql-client \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --create-home --shell /usr/sbin/nologin homepage \
    && install -d -o homepage -g homepage -m 750 /etc/homepage /var/backups/homepage /var/lib/homepage-syslog
WORKDIR /app/backend
COPY backend/requirements.lock ./
RUN pip install --no-cache-dir --no-deps -r requirements.lock
COPY backend/ ./
# De vertaalbestanden: de backend leest er de lijst van talen uit (routers/taal.py).
COPY frontend/src/lib/i18n/ /app/frontend/src/lib/i18n/
COPY --from=frontend /src/frontend/dist/index.html /app/frontend/dist/index.html
COPY deploy/docker/app-entrypoint.sh /usr/local/bin/homepage-entrypoint
# De nachtelijke back-up: de worker voert hetzelfde script uit als systemd op Debian (app/health/dockerbackup.py).
COPY deploy/homepage-backup.sh /app/deploy/homepage-backup.sh
RUN printf 'versie=%s\ncommit=%s\nkanaal=docker\ndatum=%s\n' "$VERSION" "$COMMIT" "$BUILD_DATE" > /app/versie
USER homepage
EXPOSE 8000 5514/udp 5514/tcp
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/ping', timeout=4)" || exit 1
ENTRYPOINT ["homepage-entrypoint"]
CMD ["api"]

FROM nginx:1.29-alpine AS web
COPY --from=frontend /src/frontend/dist /opt/homepage/frontend/dist
COPY deploy/nginx.conf deploy/nginx-map.conf deploy/nginx-headers.conf deploy/nginx-tls.conf /opt/homepage/deploy/
COPY deploy/docker/web-entrypoint.sh /docker-entrypoint.d/40-homepage.sh
RUN chmod 755 /docker-entrypoint.d/40-homepage.sh && rm -f /etc/nginx/conf.d/default.conf
EXPOSE 80 443
