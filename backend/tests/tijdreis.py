"""Ronde 34 nr. 3: de tests in de toekomst draaien, om vaste datums te vinden die aflopen ("tijdbommen").

    TIJDREIS_DAGEN=400 python -m pytest -q

Python-tijd (datetime.now, time.time, date.today) springt dan dat aantal dagen vooruit; de database en het
bestandssysteem niet. Tests die die twee met elkaar vergelijken, dragen @pytest.mark.echte_klok en worden dan
overgeslagen. Zonder TIJDREIS_DAGEN doet dit niets (en is time-machine niet nodig)."""
import datetime as dt
import os

import pytest

_travel = None


def dagen() -> int:
    try:
        return int(os.environ.get("TIJDREIS_DAGEN") or 0)
    except ValueError:
        return 0


def start() -> None:
    global _travel
    if not dagen():
        return
    import time_machine  # alleen nodig voor een tijdreis (pip install time-machine, zit in de dev-extra)

    _travel = time_machine.travel(dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=dagen()), tick=True)
    _travel.start()


def stop() -> None:
    global _travel
    if _travel:
        _travel.stop()
        _travel = None


def skip_echte_klok(items) -> None:
    if not dagen():
        return
    mark = pytest.mark.skip(reason=f"tijdreis van {dagen()} dagen: vergelijkt met de klok van de database of schijf")
    for item in items:
        if "echte_klok" in item.keywords:
            item.add_marker(mark)
