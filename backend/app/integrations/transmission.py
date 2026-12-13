"""Transmission (ronde 2 nr. 6): snelheid, actieve torrents en de lijst, via de RPC van Transmission.

De RPC kent een handdruk tegen CSRF: het eerste verzoek krijgt 409 met een header X-Transmission-Session-Id, die je
bij elk volgend verzoek meestuurt. Die id onthouden we per adres; na een herstart van Transmission volgt gewoon een
nieuwe 409 en een nieuwe id. Een eigen call (rest) kan dat niet: daarom een eigen integratie.

config: {"rpc_path": "/transmission/rpc"} (alleen als je het in Transmission veranderde)
secrets: {"username": "...", "password": "..."} als rpc-authentication-required aan staat; anders leeg.
"""

from typing import Any, ClassVar

from .base import Integration, IntegrationError, cell, field

SESSION_HEADER = "X-Transmission-Session-Id"
# Per adres de laatste id van Transmission, zodat niet elke ronde met een 409 begint.
_sessions: dict[str, str] = {}

STATUS = {0: "gestopt", 1: "wacht op controle", 2: "controleren", 3: "wacht", 4: "downloaden", 5: "wacht om te seeden",
          6: "seeden"}
FIELDS = ["name", "status", "rateDownload", "rateUpload", "leftUntilDone", "percentDone", "error", "errorString"]


class Transmission(Integration):
    name = "transmission"
    label = "Transmission"
    config_help: ClassVar[dict[str, str]] = {"url": "http://192.168.40.50:9091", "rpc_path": "/transmission/rpc (alleen als je het veranderde)"}
    secret_help: ClassVar[dict[str, str]] = {"username": "gebruiker (alleen met rpc-authentication-required)", "password": "wachtwoord"}

    def _path(self) -> str:
        p = str(self.config.get("rpc_path") or "/transmission/rpc").strip()
        if not p.startswith("/") or "://" in p or ".." in p:
            raise IntegrationError("rpc_path moet met / beginnen, bv. /transmission/rpc")
        return p

    async def call_auth(self) -> dict:
        if self.secrets.get("username"):
            return {"auth": (self.secrets["username"], self.secrets.get("password", ""))}
        return {}

    async def rpc(self, method: str, arguments: dict | None = None) -> dict:
        """Eén RPC-verzoek, met de handdruk: bij 409 de nieuwe id overnemen en één keer opnieuw."""
        body = {"method": method, **({"arguments": arguments} if arguments else {})}
        path = self._path()
        kw = await self.call_auth()
        for attempt in (1, 2):
            headers = {SESSION_HEADER: _sessions[self.base]} if self.base in _sessions else {}
            try:
                data = await self.request("POST", path, headers=headers, json=body, **kw)
            except IntegrationError as e:
                new, self._sid = getattr(self, "_sid", None), None
                if e.status == 409 and new and attempt == 1:
                    if len(_sessions) > 200:
                        _sessions.clear()
                    _sessions[self.base] = new
                    continue
                raise
            if not isinstance(data, dict):
                raise IntegrationError("Geen antwoord van Transmission (geen JSON-object)")
            if data.get("result") != "success":
                raise IntegrationError(f"Transmission: {str(data.get('result') or '?')[:120]}")
            return data.get("arguments") or {}
        raise IntegrationError("Transmission gaf geen sessie-id (409 zonder X-Transmission-Session-Id)")

    def _error_detail(self, r) -> str | None:
        if r.status_code == 409:
            # De handdruk: rpc() neemt deze id over en probeert opnieuw.
            self._sid = (r.headers.get(SESSION_HEADER) or "").strip()[:200] or None
            return "Transmission vraagt een nieuwe sessie-id (409)"
        return None

    async def torrents(self) -> list[dict]:
        data = await self.rpc("torrent-get", {"fields": FIELDS})
        return [t for t in data.get("torrents") or [] if isinstance(t, dict)]

    async def summary(self) -> list[dict]:
        s = await self.rpc("session-stats")
        errors = sum(1 for t in await self.torrents() if t.get("error"))
        return [
            field("↓ per s", {"bytes": s.get("downloadSpeed") or 0}),
            field("↑ per s", {"bytes": s.get("uploadSpeed") or 0}),
            field("actief", s.get("activeTorrentCount") or 0),
            field("totaal", s.get("torrentCount") or 0),
            *([field("fouten", errors, "warn")] if errors else []),
        ]

    async def detail(self) -> dict:
        rows = []
        for t in sorted(await self.torrents(), key=_order)[:50]:
            err = bool(t.get("error"))
            rows.append([cell(str(t.get("name") or "?")[:120]),
                         cell(str(t.get("errorString") or "fout")[:80] if err else STATUS.get(t.get("status"), "?"),
                              "warn" if err else None),
                         cell(f"{(t.get('percentDone') or 0) * 100:.0f}%"),
                         cell({"bytes": t.get("rateDownload") or 0}),
                         cell({"bytes": t.get("leftUntilDone") or 0})])
        return {"sections": [{"kind": "kv", "title": "overzicht", "items": await self.summary()},
                             {"kind": "table", "title": "torrents", "columns": ["naam", "status", "klaar", "↓ per s",
                                                                                "resterend"], "rows": rows}]}


def _order(t: dict) -> tuple[Any, ...]:
    """Fouten eerst, dan wat bezig is (snelste eerst), dan op naam."""
    return (not t.get("error"), -(t.get("rateDownload") or 0), str(t.get("name") or "").lower())
