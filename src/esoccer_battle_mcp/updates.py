"""Updates from the repository: the new-version notice (GitHub releases, at most every 6 hours) and
newer schedule files (menetrend.json, eras.json from the main branch, at most every hour). Network
errors are skipped silently; the server keeps working with what it has."""

import json
import os
import re
import sqlite3
import urllib.request
from datetime import datetime, timedelta, timezone

from . import __version__, api, db, schedule
from .schedule import Schedule, ScheduleError

REPO = "Jhanee01/esoccer-battle-mcp"
RELEASES_URL = f"https://api.github.com/repos/{REPO}/releases?per_page=20"
CHECK_EVERY = timedelta(hours=6)
SCHEDULE_URL = f"https://raw.githubusercontent.com/{REPO}/main/src/esoccer_battle_mcp/data/"
SCHEDULE_EVERY = timedelta(hours=1)
MAX_SCHEDULE_BYTES = 1024 * 1024
PACKAGE = "esoccer-battle-mcp"
_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")


def parse_version(v: str) -> tuple[int, int, int] | None:
    m = _TAG.match(v if v.startswith("v") else "v" + v)
    return tuple(int(x) for x in m.groups()) if m else None


def latest_of(releases: list[dict]) -> dict | None:
    """A legmagasabb vX.Y.Z kiadás (a `data-latest` adat-csomag és a piszkozatok kimaradnak)."""
    tagged = [r for r in releases
              if not r.get("draft") and not r.get("prerelease") and parse_version(r.get("tag_name", ""))]
    return max(tagged, key=lambda r: parse_version(r["tag_name"]), default=None)


def check(conn: sqlite3.Connection, now: datetime | None = None) -> None:
    if os.environ.get("ESOCCER_BATTLE_NO_UPDATE_CHECK") == "1":
        return
    now = now or datetime.now(timezone.utc)
    last = db.get_meta(conn, "last_release_check")
    if last and now - datetime.fromisoformat(last) < CHECK_EVERY:
        return
    db.set_meta(conn, "last_release_check", now.isoformat(timespec="seconds"))
    try:
        req = urllib.request.Request(RELEASES_URL, headers={"User-Agent": api.HEADERS["User-Agent"],
                                                            "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            rel = latest_of(json.loads(r.read()))
    except Exception:
        return
    if rel:
        db.set_meta(conn, "latest_release", json.dumps({
            "tag": rel["tag_name"], "url": rel.get("html_url"), "published": rel.get("published_at"),
            "notes": (rel.get("body") or "")[:3000]}))


def status(conn: sqlite3.Connection) -> dict:
    raw = db.get_meta(conn, "latest_release")
    rel = json.loads(raw) if raw else None
    if not rel:
        return {"latest_release": None, "update_available": False}
    newer = (parse_version(rel["tag"]) or (0, 0, 0)) > (parse_version(__version__) or (0, 0, 0))
    out = {"latest_release": rel["tag"], "update_available": newer, "release_url": rel.get("url")}
    if newer:
        out["release_notes"] = rel.get("notes")
        out["how_to_update"] = (f"Restart your MCP client: with `uvx {PACKAGE}@latest` in its config the new "
                                "version is installed automatically. If the config still names a fixed "
                                f"version (uvx --from git+...@vX.Y.Z), replace the command once with "
                                f"`uvx {PACKAGE}@latest`. Your local data is kept.")
    return out


# --- menetrend és korszak-napló ------------------------------------------------

def _meta_key(name: str) -> str:
    return "data_" + name


def _stored(conn: sqlite3.Connection, name: str) -> tuple[int, bytes | None]:
    """Az adatbázisban lévő példány: (revision, nyers fájl); (-1, None), ha nincs vagy nem használható."""
    text = db.get_meta(conn, _meta_key(name))
    if not text:
        return -1, None
    raw = text.encode("utf-8")
    try:
        return schedule.parse(name, raw)["revision"], raw
    except ScheduleError:
        return -1, None


def newest_schedule(conn: sqlite3.Connection, current: Schedule) -> Schedule:
    """A futó és az adatbázisban lévő példány közül fájlonként a nagyobb revision nyer. Ha a futóé az
    újabb, beírja az adatbázisba: így ott mindig a gépen ismert legfrissebb menetrend van, és minden
    szerver-folyamat ugyanazt használja. Változás nélkül ugyanazt az objektumot adja vissza."""
    raw, sources, changed = dict(current.raw), dict(current.sources), False
    for name in schedule.FILES:
        revision, stored = _stored(conn, name)
        if revision > current.revisions[name]:
            raw[name], sources[name], changed = stored, "database", True
        elif revision < current.revisions[name]:
            db.set_meta(conn, _meta_key(name), current.raw[name].decode("utf-8"))
    return Schedule(raw, sources) if changed else current


def fetch_schedule(conn: sqlite3.Connection, now: datetime | None = None) -> None:
    """A két adatfájl letöltése a repó main ágáról, legfeljebb óránként. Csak érvényes és az
    adatbázisban lévőnél újabb példányt ment el; a hibás fájlt eldobja (last_error)."""
    if os.environ.get("ESOCCER_BATTLE_NO_UPDATE_CHECK") == "1":
        return
    now = now or datetime.now(timezone.utc)
    last = db.get_meta(conn, "last_schedule_check")
    if last and now - datetime.fromisoformat(last) < SCHEDULE_EVERY:
        return
    db.set_meta(conn, "last_schedule_check", now.isoformat(timespec="seconds"))
    base = os.environ.get("ESOCCER_BATTLE_SCHEDULE_URL", SCHEDULE_URL).rstrip("/") + "/"
    for name in schedule.FILES:
        try:
            req = urllib.request.Request(base + name, headers={"User-Agent": api.HEADERS["User-Agent"]})
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read(MAX_SCHEDULE_BYTES + 1)
        except Exception:
            continue
        try:
            if len(raw) > MAX_SCHEDULE_BYTES:
                raise ScheduleError(f"{name} is larger than {MAX_SCHEDULE_BYTES} bytes")
            revision = schedule.parse(name, raw)["revision"]
            text = raw.decode("utf-8")
        except (ScheduleError, UnicodeDecodeError) as e:
            db.set_meta(conn, "last_error", f"{now.isoformat(timespec='seconds')} schedule update ignored: {e}")
            continue
        if revision > _stored(conn, name)[0]:
            db.set_meta(conn, _meta_key(name), text)
