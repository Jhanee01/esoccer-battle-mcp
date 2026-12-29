import json
from datetime import datetime, timedelta, timezone

import pytest

from esoccer_battle_mcp import db, schedule, updates
from esoccer_battle_mcp.schedule import Schedule

RELEASES = [
    {"tag_name": "data-latest", "prerelease": False},
    {"tag_name": "v1.2.0", "draft": True},
    {"tag_name": "v1.1.0", "body": "Fixes", "html_url": "u"},
    {"tag_name": "v1.10.0", "prerelease": True},
    {"tag_name": "v1.0.3"},
]


def test_latest_ignores_data_and_drafts():
    assert updates.latest_of(RELEASES)["tag_name"] == "v1.1.0"
    assert updates.latest_of([{"tag_name": "data-latest"}]) is None


def test_status_reports_newer_version(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "u.db")
    assert updates.status(conn)["update_available"] is False
    db.set_meta(conn, "latest_release", json.dumps({"tag": "v99.0.0", "notes": "New", "url": "u"}))
    s = updates.status(conn)
    assert s["update_available"] and s["release_notes"] == "New"
    assert "Restart your MCP client" in s["how_to_update"] and "uvx esoccer-battle-mcp@latest" in s["how_to_update"]
    db.set_meta(conn, "latest_release", json.dumps({"tag": "v0.0.1"}))
    assert updates.status(conn)["update_available"] is False


def test_check_at_most_every_6_hours(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "u.db")
    monkeypatch.delenv("ESOCCER_BATTLE_NO_UPDATE_CHECK")
    calls = []

    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self): return json.dumps(RELEASES).encode()

    monkeypatch.setattr(updates.urllib.request, "urlopen", lambda req, timeout: calls.append(1) or Resp())
    now = datetime(2026, 10, 30, 12, tzinfo=timezone.utc)
    updates.check(conn, now)
    updates.check(conn, now + timedelta(hours=1))
    assert len(calls) == 1 and json.loads(db.get_meta(conn, "latest_release"))["tag"] == "v1.1.0"
    updates.check(conn, now + timedelta(hours=7))
    assert len(calls) == 2


def test_check_network_error_is_silent(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "u.db")
    monkeypatch.delenv("ESOCCER_BATTLE_NO_UPDATE_CHECK")

    def boom(req, timeout):
        raise OSError("offline")
    monkeypatch.setattr(updates.urllib.request, "urlopen", boom)
    updates.check(conn)
    assert db.get_meta(conn, "latest_release") is None


# --- menetrend és korszak-napló frissítése --------------------------------------

NOW = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)


def newer(name, bump=1, change=None):
    """A csomagbeli fájl egy újabb (nagyobb revision-ű) változata, szövegként."""
    data = json.loads(schedule._read(name))
    data["revision"] += bump
    if change:
        change(data)
    return json.dumps(data)


def stored_revision(conn, name):
    text = db.get_meta(conn, "data_" + name)
    return json.loads(text)["revision"] if text else None


def test_newest_schedule_higher_revision_wins(tmp_path):
    conn = db.connect(tmp_path / "s.db")
    bundled = Schedule.load()
    # üres adatbázis: marad a futó példány, és bekerül az adatbázisba
    assert updates.newest_schedule(conn, bundled) is bundled
    assert stored_revision(conn, "menetrend.json") == bundled.revisions["menetrend.json"]
    assert stored_revision(conn, "eras.json") == bundled.revisions["eras.json"]
    # az adatbázisban újabb korszak-napló van: azt használja, a menetrend marad a csomagé
    extra = {"date": "2026-12-28", "venues": ["Wembley"], "description": "Test event."}
    db.set_meta(conn, "data_eras.json", newer("eras.json", change=lambda d: d["events"].append(extra)))
    current = updates.newest_schedule(conn, bundled)
    assert current is not bundled and extra in current.events
    assert current.revisions == {"menetrend.json": bundled.revisions["menetrend.json"],
                                 "eras.json": bundled.revisions["eras.json"] + 1}
    assert current.sources == {"menetrend.json": "bundled", "eras.json": "database"}
    assert current.digest == bundled.digest
    assert updates.newest_schedule(conn, current) is current          # nincs változás → ugyanaz


def test_newest_schedule_replaces_older_or_broken_copy(tmp_path):
    conn = db.connect(tmp_path / "s.db")
    bundled = Schedule.load()
    db.set_meta(conn, "data_menetrend.json", newer("menetrend.json", bump=-1))    # régebbi
    db.set_meta(conn, "data_eras.json", "{broken")                                # sérült
    assert updates.newest_schedule(conn, bundled) is bundled
    assert stored_revision(conn, "menetrend.json") == bundled.revisions["menetrend.json"]
    assert stored_revision(conn, "eras.json") == bundled.revisions["eras.json"]


@pytest.fixture
def remote(tmp_path, monkeypatch):
    """Helyi mappa a repó helyett, a csomagbeli fájlokkal."""
    monkeypatch.delenv("ESOCCER_BATTLE_NO_UPDATE_CHECK")
    folder = tmp_path / "remote"
    folder.mkdir()
    for name in schedule.FILES:
        (folder / name).write_bytes(schedule._read(name))
    monkeypatch.setenv("ESOCCER_BATTLE_SCHEDULE_URL", folder.as_uri())
    return folder


def test_fetch_schedule_stores_newer_copy_at_most_hourly(tmp_path, remote):
    conn = db.connect(tmp_path / "f.db")
    base = Schedule.load().revisions["menetrend.json"]
    (remote / "menetrend.json").write_text(newer("menetrend.json"), encoding="utf-8")
    updates.fetch_schedule(conn, NOW)
    assert stored_revision(conn, "menetrend.json") == base + 1
    assert stored_revision(conn, "eras.json") == Schedule.load().revisions["eras.json"]
    (remote / "menetrend.json").write_text(newer("menetrend.json", bump=2), encoding="utf-8")
    updates.fetch_schedule(conn, NOW + timedelta(minutes=30))        # egy órán belül nem kérdez
    assert stored_revision(conn, "menetrend.json") == base + 1
    updates.fetch_schedule(conn, NOW + timedelta(minutes=61))
    assert stored_revision(conn, "menetrend.json") == base + 2
    (remote / "menetrend.json").write_bytes(schedule._read("menetrend.json"))   # régebbi a repóban
    updates.fetch_schedule(conn, NOW + timedelta(hours=3))
    assert stored_revision(conn, "menetrend.json") == base + 2       # visszafelé soha nem lép


def test_fetch_schedule_ignores_unusable_files(tmp_path, remote):
    conn = db.connect(tmp_path / "f.db")
    (remote / "menetrend.json").write_text("{broken", encoding="utf-8")
    (remote / "eras.json").write_text(newer("eras.json", change=lambda d: d.update(schema=2)), encoding="utf-8")
    updates.fetch_schedule(conn, NOW)
    assert stored_revision(conn, "menetrend.json") is None and stored_revision(conn, "eras.json") is None
    assert "schedule update ignored" in db.get_meta(conn, "last_error")
    assert updates.newest_schedule(conn, Schedule.load()).sources["menetrend.json"] == "bundled"


def test_fetch_schedule_network_error_is_silent(tmp_path, remote, monkeypatch):
    conn = db.connect(tmp_path / "f.db")
    monkeypatch.setenv("ESOCCER_BATTLE_SCHEDULE_URL", (remote / "missing").as_uri())
    updates.fetch_schedule(conn, NOW)
    assert stored_revision(conn, "menetrend.json") is None and db.get_meta(conn, "last_error") is None


def test_fetch_schedule_can_be_switched_off(tmp_path, remote, monkeypatch):
    conn = db.connect(tmp_path / "f.db")
    monkeypatch.setenv("ESOCCER_BATTLE_NO_UPDATE_CHECK", "1")
    updates.fetch_schedule(conn, NOW)
    assert db.get_meta(conn, "last_schedule_check") is None and stored_revision(conn, "menetrend.json") is None


def test_version_is_the_same_everywhere():
    """A kiadó workflow a tagot az __init__ verziójához méri, a PyPI a pyproject.toml-ét kapja."""
    import tomllib
    from pathlib import Path

    import esoccer_battle_mcp
    pyproject = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == esoccer_battle_mcp.__version__
