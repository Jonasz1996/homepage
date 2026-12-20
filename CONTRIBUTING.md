# Contributing

Pull requests are welcome. This page explains how to run the dashboard locally, which checks a change has to pass,
and the few conventions around language.

## Development setup

You need Python 3.11 or newer, Node 22 and a PostgreSQL database (TimescaleDB is optional).

```bash
# Backend: the same pinned versions as production
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.lock -r requirements-dev.lock
export HOMEPAGE_DATABASE_URL=postgresql+asyncpg://homepage:homepage@127.0.0.1/homepage
export HOMEPAGE_SECRET_KEY_FILE=$PWD/secret.key HOMEPAGE_SETUP_TOKEN_FILE=$PWD/setup-token
[ -s secret.key ] || .venv/bin/python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())" > secret.key
[ -s setup-token ] || .venv/bin/python -c "import secrets; print(secrets.token_urlsafe(18))" > setup-token
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --reload --port 8000  # API
.venv/bin/python -m app.monitoring.worker            # checks and alerts (second terminal)

# Frontend: Vite proxies /api to 127.0.0.1:8000
cd frontend
npm ci
npm run dev
```

The setup code for the first account is in `backend/setup-token`. `python -m app.demo` fills an empty database with
demo data.

## Checks

Run these before you open a pull request:

```bash
cd backend && .venv/bin/ruff check .
cd frontend && npm test && npm run check
pip install -r docs/requirements.txt && mkdocs build --strict    # only when you changed docs/
```

`.github/workflows/ci.yml` runs these checks (plus a build of the images) on every push and pull request; a release
only goes out when `ruff check` passes (see `.github/workflows/release.yml`).

## Language

- **Code comments and source texts are in Dutch.** Strings in the backend are written in Dutch and translated at
  runtime with the catalog in `backend/app/vertalingen/<language>.json`. After adding or changing a backend text, run
  `python3 backend/scripts/i18n_backend.py` and add the missing translations it reports.
- **Frontend texts live in `frontend/src/lib/i18n/<language>.json`**, accessed with `t('key')`. `en.json` and
  `nl.json` must have exactly the same keys; `npm test` checks that. Don't put literal text in a component.
- **Text from outside** (webhook bodies, syslog lines, names you typed) is never translated.
- A translated text with markup goes through `tHtml('key', { ... })` in `{@html}`: it escapes the variables. `npm test`
  refuses `{@html t('key', { ... })}`.
- Docs come in pairs: `page.md` (English) and `page.nl.md` (Dutch).

Comments in the code sometimes refer to "ronde N nr. M": those are items from an internal backlog and can be ignored.

## Security

Please do not open a public issue for a security problem; see [SECURITY.md](SECURITY.md).
