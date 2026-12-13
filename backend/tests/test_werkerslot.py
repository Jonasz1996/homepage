"""Uitrolbug 13/12: het slot van de checks (ClusterForge) bleef vastgehouden door een idle sessie zonder worker."""
from datetime import datetime, timedelta, timezone

from app import attention, werkerslot

NOW = datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc)


def _rows(wait_min=5, idle_min=10):
    return [
        {"pid": 11, "granted": True, "application_name": "cf-homepage-checks-node2", "state": "idle",
         "state_change": NOW - timedelta(minutes=idle_min), "query_start": NOW - timedelta(minutes=idle_min),
         "backend_start": NOW - timedelta(minutes=idle_min + 1)},
        {"pid": 22, "granted": False, "application_name": "cf-homepage-checks-node1", "state": "active",
         "state_change": NOW - timedelta(minutes=wait_min), "query_start": NOW - timedelta(minutes=wait_min),
         "backend_start": NOW - timedelta(minutes=wait_min)},
    ]


def test_niemand_wacht():
    assert werkerslot.analyse(_rows()[:1], {}, NOW) is None


def test_verweesd_alleen_als_geen_worker_leeft():
    s = werkerslot.analyse(_rows(), {}, NOW)
    assert s["houder"] == "node2" and s["wachtend"] == ["node1"] and s["wacht_s"] == 300 and s["verweesd"]
    # Een worker die leeft (ook die van de houder): het slot blijft.
    beats = {"node2": (NOW - timedelta(seconds=30)).isoformat()}
    assert not werkerslot.analyse(_rows(), beats, NOW)["verweesd"]
    # Nog maar kort wachten of kort idle: niet verweesd.
    assert not werkerslot.analyse(_rows(wait_min=1), {}, NOW)["verweesd"]
    assert not werkerslot.analyse(_rows(idle_min=1), {}, NOW)["verweesd"]


async def test_aandacht_en_vrijgeven(monkeypatch):
    s = werkerslot.analyse(_rows(), {}, NOW)
    released = []

    async def status(db, now=None):
        return s

    async def release(db, st):
        released.append(st["houder_pid"])
        return True

    monkeypatch.setattr(werkerslot, "status", status)
    monkeypatch.setattr(werkerslot, "release_if_orphaned", release)
    items = await attention.worker_slot(None, NOW, {})
    assert len(items) == 1 and items[0]["level"] == "err" and "5 min" in items[0]["title"] and released == [11]
    s = {**s, "verweesd": False}
    items = await attention.worker_slot(None, NOW, {})
    assert "pg_terminate_backend(11)" in items[0]["text"]


async def test_query_draait_op_de_database(client):
    """De query zelf (pg_locks/pg_stat_activity) op PostgreSQL; op SQLite: niets."""
    from app.db import get_maker
    async with get_maker()() as db:
        assert await werkerslot.status(db) is None
