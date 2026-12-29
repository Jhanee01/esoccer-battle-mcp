import copy
import csv
import hashlib
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

import pytest

from esoccer_battle_mcp import schedule
from esoccer_battle_mcp.schedule import Schedule, ScheduleError, battle_day, parse

FIXTURE = Path(__file__).parent / "fixtures" / "tournaments_since_2025-11-11.csv"


@pytest.fixture(scope="module")
def sched():
    return Schedule.load()


@pytest.fixture(scope="module")
def tournaments():
    with FIXTURE.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _classify(sched, row):
    start = datetime.fromisoformat(row["start_local"])
    day = battle_day(row["name"], start)
    return day, sched.classify(row["venue"], day, start.strftime("%H:%M"))


def test_every_block_gets_a_turnus(sched, tournaments):
    missing = [r for r in tournaments if _classify(sched, r)[1][0] is None]
    assert missing == []


def test_one_block_per_turnus_per_day(sched, tournaments):
    seen = Counter()
    for r in tournaments:
        day, (turnus, _) = _classify(sched, r)
        seen[(r["venue"], day, turnus)] += 1
    assert [k for k, n in seen.items() if n > 1] == []


@pytest.mark.parametrize("venue,day,hhmm,turnus,session", [
    ("Stamford Bridge", "2026-10-28", "06:30", 1, "day"),
    ("Stamford Bridge", "2026-10-28", "15:10", 5, "afternoon"),
    ("Stamford Bridge", "2026-10-28", "02:00", 10, "night"),
    ("Stamford Bridge", "2025-12-01", "15:40", 5, "afternoon"),   # 4 blokkos időszak: T2–T5
    ("Old Trafford", "2026-10-28", "21:55", 8, "night"),
    ("Wembley", "2026-10-28", "04:50", 11, "night"),
    ("San Siro", "2026-10-28", "21:20", 8, "afternoon"),          # Latest T8 = afternoon
    ("San Siro", "2026-12-07", "11:20", 3, "day"),                # az utolsó nap a régi kezdésekkel
    ("San Siro", "2026-12-08", "10:20", 3, "day"),                # 12-08-tól T3, T4, T7, T8 egy órával korábban
    ("San Siro", "2026-12-08", "12:30", 4, "day"),
    ("San Siro", "2026-12-08", "18:10", 7, "afternoon"),
    ("San Siro", "2026-12-08", "20:20", 8, "afternoon"),
    ("Bernabeu", "2026-09-01", "17:14", 6, "afternoon"),
    ("Anfield", "2026-10-28", "06:00", 1, "day"),
    ("Anfield", "2026-10-28", "21:20", 6, "afternoon"),
    ("Etihad", "2026-10-28", "02:50", 8, "night"),
    # óraátállítás éjszakái (±70 perc tűrés)
    ("Stamford Bridge", "2026-03-28", "03:10", 10, "night"),
    ("Wembley", "2026-03-28", "03:40", 10, "night"),
    ("Stamford Bridge", "2026-10-24", "03:20", 11, "night"),
])
def test_known_blocks(sched, venue, day, hhmm, turnus, session):
    assert sched.classify(venue, day, hhmm) == (turnus, session)


def test_unknown_or_out_of_range(sched):
    assert sched.classify("Hillsborough", "2026-10-28", "10:00") == (None, None)
    assert sched.classify("Bernabeu", "2026-10-01", "14:40") == (None, None)   # ig: 2026-09-21
    assert sched.classify("Wembley", "2026-10-28", "12:35") == (None, None)    # két turnus között
    assert sched.classify("San Siro", "2026-12-08", "21:20") == (None, None)   # a régi T8 kezdés már nem él


def test_battle_day():
    assert battle_day("World Cup B 2026-10-27", datetime(2026, 10, 28, 3, 0)) == "2026-10-27"
    assert battle_day(None, datetime(2026, 10, 28, 3, 0)) == "2026-10-27"
    assert battle_day(None, datetime(2026, 10, 28, 7, 0)) == "2026-10-28"


def test_formats(sched):
    assert sched.format_of("Wembley") == "8min"
    assert sched.format_of("Anfield") == "12min"
    assert sched.format_of("Hillsborough") is None


def test_notes(sched):
    notes = sched.notes_for("2026-07-01", "2026-09-01", "Wembley")
    assert any("2026-08-05" in n for n in notes)
    assert any("2026-08-04" in n for n in notes)
    assert sched.notes_for("2026-10-20", "2026-10-28", "Wembley") == []
    assert any("2026-12-08" in n for n in sched.notes_for("2026-12-01", "2026-12-20", "San Siro"))
    assert sched.notes_for("2026-12-01", "2026-12-20", "Wembley") == []
    assert sched.current_era()["id"] == "FC26"


def test_digest_ignores_line_endings(monkeypatch):
    from esoccer_battle_mcp import schedule
    real = schedule._read
    lf = Schedule.load().digest
    monkeypatch.setattr(schedule, "_read", lambda n: real(n).replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert Schedule.load().digest == lf


# Őr: a futó szerverek a letöltött adatfájlt csak akkor veszik át, ha a `revision`-je nagyobb.
# Ha ez a teszt megbukik, a fájl tartalma változott: emeld a fájl `revision`-jét eggyel, és írd át
# itt a hozzá tartozó két értéket.
PINNED = {
    "menetrend.json": (1, "bd9f05ccb7ad1eb79afd9dac1a3be2482b8260b2edc71ed4fe7b4f7303e7682b"),
    "eras.json": (1, "6731b83d0037ed24df5e7e01cc2976c9718672af8b7a399dbbf8cc1c77e9de7a"),
}


@pytest.mark.parametrize("name", schedule.FILES)
def test_data_change_needs_a_revision_bump(sched, name):
    digest = hashlib.sha256(sched.raw[name].replace(b"\r\n", b"\n")).hexdigest()
    assert (sched.revisions[name], digest) == PINNED[name], (
        f"{name} changed: raise its 'revision' by one and update PINNED in this test")


def test_bundled_files_are_marked_as_bundled(sched):
    assert sched.sources == {"menetrend.json": "bundled", "eras.json": "bundled"}


def _changed(name, change):
    data = copy.deepcopy(json.loads(schedule._read(name)))
    change(data)
    return json.dumps(data).encode()


@pytest.mark.parametrize("name,raw,message", [
    ("menetrend.json", b"{not json", "not valid JSON"),
    ("menetrend.json", b"[1, 2]", "schema None"),
    ("menetrend.json", _changed("menetrend.json", lambda d: d.update(schema=2)), "schema 2"),
    ("menetrend.json", _changed("menetrend.json", lambda d: d.pop("revision")), "revision"),
    ("menetrend.json", _changed("menetrend.json", lambda d: d.update(revision="7")), "revision"),
    ("menetrend.json", _changed("menetrend.json", lambda d: d.update(palyak={})), "no venues"),
    ("menetrend.json", _changed("menetrend.json", lambda d: d.pop("napszak_turnus")), "unexpected structure"),
    ("menetrend.json", _changed("menetrend.json",
                                lambda d: d["palyak"]["Wembley"].update(formatum="20p")), "unexpected structure"),
    ("menetrend.json", _changed("menetrend.json",
                                lambda d: d["palyak"]["Wembley"]["menetrend"][-1]["turnusok"].update({"1": "7:00"})),
     "not HH:MM"),
    ("menetrend.json", _changed("menetrend.json",
                                lambda d: d["palyak"]["Wembley"]["menetrend"][-1]["turnusok"].update({"12": "06:10"})),
     "unexpected structure"),                                   # a 8p csoportban nincs 12. turnus
    ("menetrend.json", _changed("menetrend.json", lambda d: d["palyak"]["Wembley"]["menetrend"].reverse()),
     "date order"),
    ("menetrend.json", _changed("menetrend.json", lambda d: d["napszak_turnus"]["8p"].update({"1": "dawn"})),
     "unknown session"),
    ("eras.json", _changed("eras.json", lambda d: d.update(eras=[])), "no eras"),
    ("eras.json", _changed("eras.json", lambda d: d.pop("events")), "unexpected structure"),
    ("eras.json", _changed("eras.json", lambda d: d["events"][0].update(date="soon")), "unexpected structure"),
])
def test_parse_rejects_unusable_files(name, raw, message):
    with pytest.raises(ScheduleError, match=message):
        parse(name, raw)


def test_parse_accepts_a_newer_revision():
    raw = _changed("menetrend.json", lambda d: d.update(revision=d["revision"] + 1))
    assert parse("menetrend.json", raw)["revision"] == PINNED["menetrend.json"][0] + 1
