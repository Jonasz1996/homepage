"""Ronde 13 nr. 7: een grens op één import, ook voor YAML met aliassen die naar zichzelf of duizendvoudig verwijzen."""
import json
import time

import pytest
import yaml
from fastapi import HTTPException

from app.routers import importexport as ie
from app.routers.importexport import parse_import


def _services(n: int) -> str:
    return yaml.safe_dump([{"Groep": [{f"S{i}": {"href": f"http://10.0.0.{i % 250}"}} for i in range(n)]}])


def test_binnen_de_grens():
    [(_, [(g, svcs)])] = parse_import(_services(ie.IMPORT_MAX_SERVICES))
    assert g == "Groep" and len(svcs) == ie.IMPORT_MAX_SERVICES


def test_te_veel_tegels():
    with pytest.raises(HTTPException) as e:
        parse_import(_services(ie.IMPORT_MAX_SERVICES + 1))
    assert e.value.status_code == 413 and "tegels" in e.value.detail and "Splits" in e.value.detail


def test_te_veel_tegels_over_groepen():
    per = ie.IMPORT_MAX_SERVICES // 4 + 1
    doc = [{f"G{g}": [{f"S{g}-{i}": {"href": "http://x"}} for i in range(per)]} for g in range(4)]
    with pytest.raises(HTTPException) as e:
        parse_import(yaml.safe_dump(doc))
    assert e.value.status_code == 413


def test_te_veel_groepen_in_export():
    doc = {"pages": [{"name": "P", "groups": [{"name": f"G{i}", "services": []} for i in range(ie.IMPORT_MAX_GROUPS + 1)]}]}
    with pytest.raises(HTTPException) as e:
        parse_import(json.dumps(doc))
    assert e.value.status_code == 413 and "groepen" in e.value.detail


def test_te_veel_kuma_monitors():
    n = ie.IMPORT_MAX_SERVICES + ie.IMPORT_MAX_GROUPS + 1
    doc = {"monitorList": [{"id": i, "name": f"M{i}", "type": "ping", "hostname": "10.0.0.1"} for i in range(n)]}
    with pytest.raises(HTTPException) as e:
        parse_import(json.dumps(doc))
    assert e.value.status_code == 413 and "monitors" in e.value.detail


def test_aliasbom_stopt_meteen():
    # Negen niveaus van tien aliassen: 10^9 tegels als je alles zou uitpakken. Het eerste element (een lijst) slaat
    # de import over; het definieert alleen de ankers.
    defs = ['&l0 [{S: {href: "http://x"}}]']
    for i in range(1, 10):
        defs.append(f"&g{i} {{Sub{i}: *l{i - 1}}}")
        defs.append(f"&l{i} [" + ", ".join([f"*g{i}"] * 10) + "]")
    doc = "- [" + ", ".join(defs) + "]\n- {Groep: *l9}\n"
    t = time.monotonic()
    with pytest.raises(HTTPException) as e:
        parse_import(doc)
    assert e.value.status_code in (400, 413) and time.monotonic() - t < 2


def test_alias_naar_zichzelf():
    with pytest.raises(HTTPException) as e:
        parse_import("- &g {Groep: [{Sub: [*g]}]}")
    assert e.value.status_code == 400


async def test_api_geeft_413(authed):
    r = await authed.post("/api/import", json={"yaml": _services(ie.IMPORT_MAX_SERVICES + 1)})
    assert r.status_code == 413 and "hoogstens" in r.json()["detail"]
    r = await authed.post("/api/import/preview", json={"yaml": _services(ie.IMPORT_MAX_SERVICES + 1)})
    assert r.status_code == 413
