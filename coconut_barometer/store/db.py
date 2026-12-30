"""The DuckDB connection and schema.

The store classes were written for SQLite, so Connection keeps its calling style (execute with
? or :name parameters, rows readable by name or index, `with db:` for a transaction)."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path

import duckdb

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS photos (id TEXT PRIMARY KEY, title TEXT, description TEXT, tags TEXT, lat DOUBLE, lon DOUBLE, accuracy INTEGER, media TEXT, thumb_url TEXT, secret TEXT, server TEXT, date_taken TEXT, date_upload BIGINT, last_update BIGINT, ispublic INTEGER, date_taken_unknown INTEGER, views INTEGER, faves INTEGER, comments INTEGER, license TEXT, width INTEGER, height INTEGER, url_l TEXT, url_h TEXT, url_k TEXT, geo_public INTEGER);
CREATE TABLE IF NOT EXISTS albums (id TEXT PRIMARY KEY, title TEXT, count INTEGER, date_update BIGINT, cover_url TEXT, description TEXT);
CREATE TABLE IF NOT EXISTS memberships (album_id TEXT, photo_id TEXT, PRIMARY KEY (album_id, photo_id));
CREATE TABLE IF NOT EXISTS trips (id TEXT PRIMARY KEY, place TEXT, place_public TEXT);
CREATE TABLE IF NOT EXISTS trip_photos (trip_id TEXT, photo_id TEXT, PRIMARY KEY (trip_id, photo_id));
CREATE TABLE IF NOT EXISTS classifications (photo_id TEXT, fingerprint TEXT, result TEXT, created_at BIGINT, PRIMARY KEY (photo_id, fingerprint));
CREATE TABLE IF NOT EXISTS photo_fingerprints (photo_id TEXT PRIMARY KEY, phash TEXT, updated_at BIGINT);
CREATE TABLE IF NOT EXISTS cameras (photo_id TEXT PRIMARY KEY, camera TEXT, make TEXT, model TEXT, fetched_at BIGINT, lens TEXT, exif TEXT);
CREATE TABLE IF NOT EXISTS decisions (photo_id TEXT, action TEXT, target TEXT, status TEXT, detail TEXT, "at" BIGINT, PRIMARY KEY (photo_id, action, target));
CREATE TABLE IF NOT EXISTS queue (photo_id TEXT PRIMARY KEY, status TEXT, changes TEXT, built_at BIGINT, reviewed_at BIGINT, result TEXT);
CREATE TABLE IF NOT EXISTS photo_stats (photo_id TEXT, day TEXT, views INTEGER, faves INTEGER, comments INTEGER, PRIMARY KEY (photo_id, day));
CREATE TABLE IF NOT EXISTS account_stats (day TEXT PRIMARY KEY, stats TEXT);
CREATE TABLE IF NOT EXISTS flickr_groups (id TEXT PRIMARY KEY, name TEXT, path_alias TEXT, members INTEGER, pool_count INTEGER, privacy TEXT, info TEXT, fetched_at BIGINT);
CREATE TABLE IF NOT EXISTS group_photos (group_id TEXT, photo_id TEXT, date_added BIGINT, PRIMARY KEY (group_id, photo_id));
CREATE TABLE IF NOT EXISTS comments (id TEXT PRIMARY KEY, photo_id TEXT, author TEXT, author_name TEXT, real_name TEXT, date_created BIGINT, permalink TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS faves (photo_id TEXT, user_id TEXT, username TEXT, real_name TEXT, date_faved BIGINT, PRIMARY KEY (photo_id, user_id));
CREATE TABLE IF NOT EXISTS social_fetched (photo_id TEXT, kind TEXT, count INTEGER, fetched_at BIGINT, PRIMARY KEY (photo_id, kind));
CREATE TABLE IF NOT EXISTS photo_daily (photo_id TEXT, day TEXT, views INTEGER, comments INTEGER, favorites INTEGER, PRIMARY KEY (photo_id, day));
CREATE TABLE IF NOT EXISTS account_daily (day TEXT PRIMARY KEY, total INTEGER, photos INTEGER, photostream INTEGER, sets INTEGER, collections INTEGER, galleries INTEGER, fetched_at BIGINT);
CREATE TABLE IF NOT EXISTS stats_days (day TEXT PRIMARY KEY, status TEXT, photos_viewed INTEGER, fetched_at BIGINT);
CREATE TABLE IF NOT EXISTS wx_stations (station_id BIGINT PRIMARY KEY, name TEXT, lat DOUBLE, lon DOUBLE, elevation DOUBLE, timezone TEXT, fetched_at BIGINT);
CREATE TABLE IF NOT EXISTS wx_devices (device_id BIGINT PRIMARY KEY, station_id BIGINT, serial TEXT, device_type TEXT, name TEXT);
CREATE TABLE IF NOT EXISTS wx_obs (device_id BIGINT, ts BIGINT, wind_lull DOUBLE, wind_avg DOUBLE, wind_gust DOUBLE, wind_dir DOUBLE, wind_interval DOUBLE, pressure DOUBLE, temp DOUBLE, humidity DOUBLE, illuminance DOUBLE, uv DOUBLE, solar DOUBLE, rain DOUBLE, precip_type INTEGER, strike_dist DOUBLE, strike_count INTEGER, battery DOUBLE, report_interval INTEGER, PRIMARY KEY (device_id, ts));
CREATE TABLE IF NOT EXISTS wx_events (device_id BIGINT, ts BIGINT, kind TEXT, value DOUBLE, energy DOUBLE, PRIMARY KEY (device_id, ts, kind));
CREATE TABLE IF NOT EXISTS qc_rtma (device_id BIGINT, ts BIGINT, hgt DOUBLE, pres DOUBLE, t DOUBLE, td DOUBLE, u DOUBLE, v DOUBLE, gust DOUBLE, tcdc DOUBLE, PRIMARY KEY (device_id, ts));
CREATE TABLE IF NOT EXISTS qc_radar (device_id BIGINT, ts BIGINT, dbz DOUBLE, dbz_near DOUBLE, PRIMARY KEY (device_id, ts));
CREATE TABLE IF NOT EXISTS qc_glm (device_id BIGINT, ts BIGINT, lat DOUBLE, lon DOUBLE, km DOUBLE, bearing DOUBLE, PRIMARY KEY (device_id, ts, lat, lon));
CREATE TABLE IF NOT EXISTS qc_glm_cover (start BIGINT PRIMARY KEY, "end" BIGINT);
CREATE TABLE IF NOT EXISTS qc_alerts (device_id BIGINT, id TEXT, event TEXT, onset BIGINT, ends BIGINT, first_seen BIGINT, last_seen BIGINT, PRIMARY KEY (device_id, id));
CREATE TABLE IF NOT EXISTS qc_fronts (valid BIGINT PRIMARY KEY, analysis TEXT);
CREATE TABLE IF NOT EXISTS qc_flags (device_id BIGINT, suite TEXT, start BIGINT, "end" BIGINT, what TEXT);
CREATE TABLE IF NOT EXISTS qc_runs (device_id BIGINT, suite TEXT, run_at BIGINT, start BIGINT, "end" BIGINT, status TEXT, metrics TEXT, PRIMARY KEY (device_id, suite, run_at));
CREATE TABLE IF NOT EXISTS aprs_positions (callsign TEXT, ts BIGINT, lat DOUBLE, lon DOUBLE, altitude DOUBLE, speed DOUBLE, course DOUBLE, symbol TEXT, comment TEXT, path TEXT, raw TEXT, PRIMARY KEY (callsign, ts));
CREATE TABLE IF NOT EXISTS adsb_positions (hex TEXT, ts BIGINT, lat DOUBLE, lon DOUBLE, altitude DOUBLE, ground BOOLEAN, speed DOUBLE, track DOUBLE, vrate DOUBLE, flight TEXT, squawk TEXT, category TEXT, rssi DOUBLE, house TEXT DEFAULT 'lake');
CREATE TABLE IF NOT EXISTS aprs_igate (igate TEXT, callsign TEXT, ts BIGINT, lat DOUBLE, lon DOUBLE, direct BOOLEAN, format TEXT, path TEXT, raw TEXT, altitude DOUBLE, symbol TEXT, comment TEXT, tocall TEXT);
CREATE TABLE IF NOT EXISTS users (username TEXT PRIMARY KEY, password_hash TEXT, created_at BIGINT, updated_at BIGINT);
CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, username TEXT, csrf TEXT, created_at BIGINT, expires_at BIGINT, last_seen BIGINT, ip TEXT, user_agent TEXT);
CREATE TABLE IF NOT EXISTS settings (path TEXT PRIMARY KEY, value TEXT, updated_at BIGINT, updated_by TEXT);
CREATE TABLE IF NOT EXISTS secrets (name TEXT PRIMARY KEY, nonce BLOB, ciphertext BLOB, hint TEXT, updated_at BIGINT, updated_by TEXT);
CREATE SEQUENCE IF NOT EXISTS settings_log_id_seq START 1;
CREATE SEQUENCE IF NOT EXISTS applied_id_seq START 1;
CREATE SEQUENCE IF NOT EXISTS requested_jobs_seq START 1;
CREATE TABLE IF NOT EXISTS requested_jobs (kind TEXT, photo_id TEXT, "at" BIGINT, seq BIGINT DEFAULT nextval('requested_jobs_seq'), PRIMARY KEY (kind, photo_id));
CREATE TABLE IF NOT EXISTS applied (id BIGINT PRIMARY KEY DEFAULT nextval('applied_id_seq'), photo_id TEXT, "at" BIGINT, changes TEXT, undone_at BIGINT, result TEXT);
CREATE TABLE IF NOT EXISTS settings_log (id BIGINT PRIMARY KEY DEFAULT nextval('settings_log_id_seq'), "at" BIGINT, username TEXT, path TEXT, old TEXT, new TEXT);
CREATE SEQUENCE IF NOT EXISTS alerts_log_id_seq START 1;
CREATE TABLE IF NOT EXISTS alerts_log (id BIGINT PRIMARY KEY DEFAULT nextval('alerts_log_id_seq'), "at" BIGINT, alert_key TEXT, title TEXT, body TEXT, url TEXT, evidence TEXT, device_id TEXT, device_label TEXT, username TEXT, status TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS site_hits (ts BIGINT, day TEXT, visitor TEXT, session TEXT, kind TEXT, route TEXT, item TEXT, ref_host TEXT, utm_source TEXT, utm_medium TEXT, utm_campaign TEXT, city TEXT, region TEXT, country TEXT, country_code TEXT, device TEXT, browser TEXT, os TEXT, width INTEGER);
CREATE TABLE IF NOT EXISTS site_days (day TEXT PRIMARY KEY, visitors INTEGER, views INTEGER);
CREATE TABLE IF NOT EXISTS music_tracks (id TEXT PRIMARY KEY, kind TEXT, name TEXT, artist TEXT, album TEXT, genres TEXT, duration_ms BIGINT, release_date TEXT, isrc TEXT, artwork TEXT, url TEXT, first_seen BIGINT, enriched BIGINT, bg_color TEXT, text_color TEXT, composer TEXT);
CREATE TABLE IF NOT EXISTS music_plays (track_id TEXT, played_at BIGINT, seen_at BIGINT, window_start BIGINT, source TEXT, listened_ms BIGINT, end_reason TEXT, context TEXT);
CREATE TABLE IF NOT EXISTS mb_recordings (track_id TEXT PRIMARY KEY, recording TEXT, how TEXT, asked BIGINT, credits_v INTEGER, release TEXT);
CREATE TABLE IF NOT EXISTS mb_releases (release TEXT PRIMARY KEY, title TEXT, asked BIGINT);
CREATE TABLE IF NOT EXISTS mb_release_credits (release TEXT, role TEXT, name TEXT, mbid TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS mb_credits (track_id TEXT, role TEXT, name TEXT, mbid TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS mb_artists (mbid TEXT PRIMARY KEY, name TEXT, asked BIGINT, type TEXT, country TEXT, area TEXT, begin_year INTEGER, end_year INTEGER, genres TEXT, tags TEXT, profiled BIGINT, rels_v INTEGER);
CREATE TABLE IF NOT EXISTS mb_artist_rels (mbid TEXT, role TEXT, other TEXT, other_name TEXT);
CREATE TABLE IF NOT EXISTS artist_profiles (artist TEXT PRIMARY KEY, scenes TEXT, styles TEXT, decades TEXT, country TEXT, model TEXT, asked BIGINT);
CREATE TABLE IF NOT EXISTS recipes (id TEXT PRIMARY KEY, name TEXT, description TEXT, ingredients TEXT, directions TEXT, notes TEXT, servings TEXT, prep_time TEXT, cook_time TEXT, total_time TEXT, source TEXT, source_url TEXT, image_url TEXT, categories TEXT, rating INTEGER, difficulty TEXT, nutrition TEXT, created TEXT, paprika_uid TEXT, paprika_hash TEXT, fingerprint TEXT, imported_at BIGINT, updated_at BIGINT, edited_at BIGINT, has_photo BOOLEAN, parsed_by TEXT);
CREATE TABLE IF NOT EXISTS recipe_ingredients (recipe_id TEXT, pos INTEGER, raw TEXT, heading BOOLEAN, qty DOUBLE, qty_max DOUBLE, unit TEXT, item TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS recipe_photos (recipe_id TEXT, data BLOB);
CREATE TABLE IF NOT EXISTS kitchen_items (name TEXT PRIMARY KEY, department TEXT, updated_at BIGINT, display TEXT, pantry TEXT, location TEXT, heb_url TEXT);
CREATE TABLE IF NOT EXISTS staples (id TEXT PRIMARY KEY, item TEXT, qty DOUBLE, unit TEXT, note TEXT, every_weeks INTEGER, created_week TEXT, created_at BIGINT);
CREATE TABLE IF NOT EXISTS week_recipes (week TEXT, recipe_id TEXT, servings DOUBLE, day TEXT, cooked BOOLEAN, added_by TEXT, added_at BIGINT);
CREATE TABLE IF NOT EXISTS list_extras (id TEXT, week TEXT, item TEXT, qty DOUBLE, unit TEXT, note TEXT, added_by TEXT, added_at BIGINT);
CREATE TABLE IF NOT EXISTS list_state (week TEXT, key TEXT, checked BOOLEAN, hidden BOOLEAN, "at" BIGINT, "by" TEXT);
"""


class Row(dict):
    """A result row readable by column name or by position, like sqlite3.Row."""
    def __init__(self, names, values):
        super().__init__(zip(names, values))
        self._values = tuple(values)

    def __getitem__(self, key):
        return self._values[key] if isinstance(key, int) else super().__getitem__(key)

    def __iter__(self):
        return iter(self._values)


class Result:
    def __init__(self, cursor):
        self.cursor = cursor
        self.names = [c[0] for c in cursor.description] if cursor.description else []

    def fetchone(self):
        row = self.cursor.fetchone()
        return Row(self.names, row) if row is not None else None

    def fetchall(self):
        return [Row(self.names, row) for row in self.cursor.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())


def _positional(sql: str, params: dict) -> tuple[str, list]:
    """:name placeholders -> ?, with the values in order."""
    names = []
    sql = re.sub(r":([A-Za-z_][A-Za-z0-9_]*)", lambda m: (names.append(m.group(1)) or "?"), sql)
    return sql, [params[n] for n in names]


DUCKDB_MEMORY_LIMIT = "512MB"
DUCKDB_THREADS = 1


def duckdb_limits(environ=os.environ) -> tuple[str, int]:
    """(memory_limit, threads) for DuckDB: DUCKDB_MEMORY_LIMIT ("512MB", "1GB") and DUCKDB_THREADS, else the defaults.

    Left alone, DuckDB takes up to 80% of the machine's memory (1.5 GiB of Render's 2 GB, #157) and a thread per core
    it sees, and keeps what it took, so the rest of the app had a few hundred MB between it and the limit (#207). Past
    its limit DuckDB writes what it can to a temporary file next to the database instead."""
    limit = (environ.get("DUCKDB_MEMORY_LIMIT") or "").strip()
    if not re.fullmatch(r"\d+(\.\d+)?\s*(KB|MB|GB|KiB|MiB|GiB)", limit, re.I):
        limit = DUCKDB_MEMORY_LIMIT
    threads = (environ.get("DUCKDB_THREADS") or "").strip()
    return limit, int(threads) if threads.isdigit() and int(threads) > 0 else DUCKDB_THREADS


SLOW_SECONDS = 5.0          # a statement that takes longer is logged, with how long it took
logger = logging.getLogger(__name__)
_running: dict[int, tuple[float, str]] = {}    # id of the statement's call -> (when it started, the statement)
_running_guard = threading.Lock()


def _short_sql(sql: str, n: int = 200) -> str:
    sql = " ".join(str(sql).split())
    return sql if len(sql) <= n else sql[:n] + "…"


def running(min_seconds: float = 0.0, now: float | None = None) -> list[tuple[float, str]]:
    """[(seconds so far, statement)] for the statements still running for at least min_seconds, longest first. For
    the log when the app stops: a statement that never finishes is never logged as slow (the Nov 20 restart)."""
    now = time.monotonic() if now is None else now
    with _running_guard:
        out = [(now - t, sql) for t, sql in _running.values()]
    return sorted([r for r in out if r[0] >= min_seconds], reverse=True)


def _timed(sql: str, call):
    key, start = object(), time.monotonic()
    with _running_guard:
        _running[id(key)] = (start, _short_sql(sql))
    try:
        return call()
    finally:
        with _running_guard:
            _running.pop(id(key), None)
        took = time.monotonic() - start
        if took >= SLOW_SECONDS:
            logger.warning("slow query: %.1f s: %s", took, _short_sql(sql))


_held: dict[int, tuple[float, str]] = {}      # thread id -> (when it took a database's write lock for a transaction, where)


def _where(skip: int = 2, depth: int = 6) -> str:
    """The app's own frames that led here, innermost last ("store/library.py:120 add <- sync.py:88 run")."""
    import traceback
    frames = [f for f in traceback.extract_stack()[:-skip] if "coconut_barometer" in f.filename]
    return " <- ".join(f"{f.filename.split('coconut_barometer/')[-1]}:{f.lineno} {f.name}" for f in reversed(frames[-depth:]))


def stalled(min_seconds: float, now: float | None = None) -> dict:
    """What has been going on for at least min_seconds: statements still running and transactions still holding a
    write lock (with where they were opened). For the watchdog."""
    now = time.monotonic() if now is None else now
    with _running_guard:
        held = [(now - t, w) for t, w in _held.values()]
    return {"statements": running(min_seconds, now), "transactions": sorted([h for h in held if h[0] >= min_seconds], reverse=True)}


class Watchdog:
    """Every few seconds: when a statement has run, or a transaction held a write lock, for longer than `after`
    seconds, log it once per stall with every thread's stack (the app's own frames). A stall that stops the site for a
    minute (Dec 6: a one-row read of meta waited up to 60 s) then says what it was waiting on."""
    def __init__(self, after: float = 15.0, every: float = 5.0, cpu_every: float = 3600.0):
        self.after, self.every, self.cpu_every = after, every, cpu_every
        self._cpu_last: dict[int, float] = {}
        self._cpu_at = 0.0
        self._stop = threading.Event()
        self._thread = None
        self._reported = False

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="db-watchdog", daemon=True)
            self._thread.start()
        return self

    def stop(self):
        self._stop.set()

    def check(self, now: float | None = None) -> bool:
        s = stalled(self.after, now)
        if not (s["statements"] or s["transactions"]):
            if self._reported:
                logger.warning("database stall over")
            self._reported = False
            return False
        if not self._reported:
            self._reported = True
            lines = [f"statement running {took:.0f} s: {sql}" for took, sql in s["statements"][:8]]
            lines += [f"transaction holding the write lock {took:.0f} s, opened at {where}" for took, where in s["transactions"]]
            lines += self._stacks()
            logger.warning("database stall:\n  " + "\n  ".join(lines))
        return True

    @staticmethod
    def _stacks() -> list[str]:
        import sys
        import traceback
        names = {t.ident: t.name for t in threading.enumerate()}
        out = []
        for ident, frame in sys._current_frames().items():
            if ident == threading.get_ident():
                continue
            own = [f for f in traceback.extract_stack(frame) if "coconut_barometer" in f.filename]
            if own:
                out.append(f"thread {names.get(ident, ident)}: " + " <- ".join(
                    f"{f.filename.split('coconut_barometer/')[-1]}:{f.lineno} {f.name}" for f in reversed(own[-6:])))
        return out

    @staticmethod
    def thread_cpu() -> dict[int, float]:
        """CPU seconds each of this process's threads has used, by native thread id (Linux /proc; {} elsewhere)."""
        out = {}
        tick = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
        try:
            tids = os.listdir("/proc/self/task")
        except OSError:
            return out
        for tid in tids:
            try:
                with open(f"/proc/self/task/{tid}/stat") as f:
                    fields = f.read().rsplit(")", 1)[1].split()
                out[int(tid)] = (int(fields[11]) + int(fields[12])) / tick     # utime + stime
            except (OSError, ValueError, IndexError):
                pass
        return out

    def cpu_report(self, now: float | None = None) -> str | None:
        """Once per cpu_every: the busiest threads since the last report, by name. CT 112's CPU climbed from ~15% to
        ~40% (spikes past one core) over a day of uptime and fell back at a restart (Dec 6): this says which loop."""
        now = time.monotonic() if now is None else now
        cur = self.thread_cpu()
        if not cur:
            return None
        if not self._cpu_at:
            self._cpu_last, self._cpu_at = cur, now
            return None
        span = now - self._cpu_at
        names = {t.native_id: t.name for t in threading.enumerate() if getattr(t, "native_id", None)}
        used = sorted(((cur[tid] - self._cpu_last.get(tid, 0.0), names.get(tid, f"native-{tid}")) for tid in cur), reverse=True)
        total = sum(u for u, _ in used)
        self._cpu_last, self._cpu_at = cur, now
        top = ", ".join(f"{name} {u:.0f} s" for u, name in used[:6] if u >= 1)
        return f"CPU over the last {span / 60:.0f} min: {total:.0f} s ({100 * total / span:.0f}% of a core); busiest: {top or 'none'}"

    def _loop(self):
        while not self._stop.wait(self.every):
            try:
                self.check()
                if time.monotonic() - self._cpu_at >= self.cpu_every:
                    line = self.cpu_report()
                    if line:
                        logger.info(line)
            except Exception:                   # never take the app down for a log line
                logger.exception("database watchdog")


_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()


def _write_lock(path: str) -> threading.RLock:
    key = os.path.realpath(path)
    with _locks_guard:
        return _locks.setdefault(key, threading.RLock())


class Connection:
    """One DuckDB connection. `with db:` is a transaction; nested ones join the outer one, and
    outside any transaction each statement commits by itself.

    DuckDB doesn't make a second writer wait for the first (SQLite did, up to its timeout): it fails
    at once with "Conflict on update". So everything that writes to a database file in this process
    takes one lock per file, for a statement or for a whole transaction; reads never wait."""
    def __init__(self, path: str, read_only: bool = False):
        self.raw = duckdb.connect(path, read_only=read_only)
        self._lock = _write_lock(path)
        self._depth = 0
        limit, threads = duckdb_limits()
        self.raw.execute(f"SET memory_limit = '{limit}'")    # for the whole database, every connection to it
        self.raw.execute(f"SET threads = {threads}")

    @staticmethod
    def _reads(sql: str) -> bool:
        words = sql.split(None, 1)
        return bool(words) and words[0].upper() in ("SELECT", "WITH", "DESCRIBE")

    def _run(self, sql, call):
        if self._reads(sql):
            return _timed(sql, call)
        with self._lock:
            return _timed(sql, call)

    def execute(self, sql, params=()):
        if isinstance(params, dict):
            sql, params = _positional(sql, params)
        return Result(self._run(sql, lambda: self.raw.execute(sql, params)))

    def executemany(self, sql, seq):
        seq = list(seq)
        if not seq:
            return Result(self.raw.execute("SELECT 1 WHERE FALSE"))
        if isinstance(seq[0], dict):
            marked, _ = _positional(sql, seq[0])
            seq = [_positional(sql, row)[1] for row in seq]
            sql = marked
        for i in range(0, len(seq), 1000):      # in batches: one huge call holds every row's parameters at once
            chunk = seq[i:i + 1000]
            result = Result(self._run(sql, lambda: self.raw.executemany(sql, chunk)))
        return result

    def executescript(self, sql):
        for statement in sql.split(";"):
            if statement.strip():
                self._run(statement, lambda: self.raw.execute(statement))

    def __enter__(self):
        self._lock.acquire()
        try:
            if self._depth == 0:
                with _running_guard:
                    _held[threading.get_ident()] = (time.monotonic(), _where())
                self.raw.begin()
        except BaseException:
            if self._depth == 0:
                with _running_guard:
                    _held.pop(threading.get_ident(), None)
            self._lock.release()
            raise
        self._depth += 1
        return self

    def __exit__(self, typ, value, tb):
        self._depth -= 1
        try:
            if self._depth == 0:
                self.raw.rollback() if typ else self.raw.commit()
        finally:
            if self._depth == 0:
                with _running_guard:
                    _held.pop(threading.get_ident(), None)
            self._lock.release()

    def commit(self):
        """Kept for callers written against sqlite3: statements outside `with db:` already committed."""

    def close(self):
        self.raw.close()


SCHEMA_VERSION = 25


def is_sqlite_file(path) -> bool:
    """A SQLite database, from before the move to DuckDB (any other file, or none: False)."""
    try:
        with open(path, "rb") as f:
            return f.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


class SchemaTooNew(RuntimeError):
    """The database was written by a newer version of the tool than this one."""


class Database:
    """The connection plus meta key/values. The other store classes build on this."""

    def __init__(self, path: str, migrate: bool = True):
        """A DuckDB connection can be handed between threads, one at a time.
        migrate=False skips the schema check (the web app runs it once at startup)."""
        self.path = path
        if is_sqlite_file(path):
            raise ValueError(f"{path} is a SQLite database from before the move to DuckDB, which this version can't "
                             "read. Converting one needs an older version (git history: flickr_organizer/store/migration.py).")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        try:
            self.db = Connection(path)
        except duckdb.IOException as e:
            if "lock" not in str(e).lower():
                raise
            raise SystemExit(f"{path} is open in another process (the web app?). DuckDB lets one process use a "
                             "database at a time: stop that one first, or do this from the app's own pages.")
        if migrate:
            self.migrate()

    def close(self):
        self.db.close()

    def _adsb_without_key(self):
        if not self.db.execute("SELECT 1 FROM duckdb_tables() WHERE table_name = 'adsb_positions'").fetchone():
            return
        with self.db:
            self.db.execute("CREATE TABLE adsb_v22 AS SELECT * FROM adsb_positions ORDER BY ts")
            self.db.execute("DROP TABLE adsb_positions")
            self.db.execute("ALTER TABLE adsb_v22 RENAME TO adsb_positions")

    def migrate(self):
        self.db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        version = int(self.get_meta("schema_version", 0))
        if version > SCHEMA_VERSION:
            raise SchemaTooNew(f"{self.path} is from a newer version of this tool (schema {version}); "
                               f"this one knows up to {SCHEMA_VERSION}. Update the tool.")
        if 0 < version < 5:                     # v5: comments_photo went; a DuckDB index that fell out of step with
            self.db.execute("DROP INDEX IF EXISTS comments_photo")   # its table makes deleting that row fatal
        if 0 < version < 6:                     # v6: queue_status went, the same way (re-queueing a photo replaces
            self.db.execute("DROP INDEX IF EXISTS queue_status")     # its row, and status changes on every job)
        if 0 < version < 8:                     # v8: sessions_expiry went, the same way (signing in deletes expired
            self.db.execute("DROP INDEX IF EXISTS sessions_expiry")  # sessions; the table only holds a few rows)
        if 0 < version < 9:                     # v9: and the last secondary indexes, before they do the same. These
            for name in ("memberships_photo", "group_photos_photo", "photo_daily_day"):   # tables scan in well
                self.db.execute(f"DROP INDEX IF EXISTS {name}")                          # under a millisecond
        if 0 < version < 10:                    # v10: the queue holds only photos in review (new, pending, applying):
            with self.db:                       # applied and rejected leave it; failed and "nothing to change" wait in it
                self.db.execute("DELETE FROM queue WHERE status IN ('applied', 'rejected')")
                self.db.execute("UPDATE queue SET status='pending' WHERE status IN ('none', 'failed')")
        if 0 < version < 22:                    # v22: adsb_positions without its primary key: DuckDB keeps that index in
            self._adsb_without_key()            # memory, and inserting under it ran out (adsb_save keeps one per hex and ts)
        self.db.executescript(SCHEMA)           # every statement is IF NOT EXISTS: nothing changes once it's there
        if 0 < version < 7:                     # v7: whether a photo's location is public on Flickr (filled by the next sync)
            self.db.execute("ALTER TABLE photos ADD COLUMN IF NOT EXISTS geo_public INTEGER")
        if 0 < version < 11:                    # v11: tags are proposed as one list: the "add these" proposals in review
            self._whole_tag_lists()             # become the photo's whole list (its tags plus those)
        if 0 < version < 15:                    # v15: the igate's packets keep altitude, symbol, comment and tocall
            self._igate_details()               # (#118), read again from each one's raw packet
        if 0 < version < 16:                    # v16: each cover's colors (the Music page): tracks are asked about again
            self.db.execute("ALTER TABLE music_tracks ADD COLUMN IF NOT EXISTS bg_color TEXT")
            self.db.execute("ALTER TABLE music_tracks ADD COLUMN IF NOT EXISTS text_color TEXT")
            self.db.execute("UPDATE music_tracks SET enriched = NULL")
        if 0 < version < 17:                    # v17: tracks keep their composers (the artist graph's credits), asked for again
            self.db.execute("ALTER TABLE music_tracks ADD COLUMN IF NOT EXISTS composer TEXT")
        if 0 < version < 18:                    # v18: artist profiles for the graph (artist_profiles.py)
            # MusicBrainz's facts about each artist, asked for again (profiled is NULL until then)
            for col, kind in (("type", "TEXT"), ("country", "TEXT"), ("area", "TEXT"), ("begin_year", "INTEGER"),
                              ("end_year", "INTEGER"), ("genres", "TEXT"), ("tags", "TEXT"), ("profiled", "BIGINT")):
                self.db.execute(f"ALTER TABLE mb_artists ADD COLUMN IF NOT EXISTS {col} {kind}")
            # the links Claude suggested on request, gone with their button
            self.db.execute("DELETE FROM meta WHERE key IN ('music_graph_similar', 'music_graph_labels')")
        if 0 < version < 19:                    # v19: which artist relations each artist was looked up for: the
            self.db.execute("ALTER TABLE mb_artists ADD COLUMN IF NOT EXISTS rels_v INTEGER")   # rest are asked again
        if 0 < version < 20:                    # v20: what each person did on each track (guitar, lead vocals, co-producer):
            self.db.execute("ALTER TABLE mb_credits ADD COLUMN IF NOT EXISTS detail TEXT")       # tracks found before
            self.db.execute("ALTER TABLE mb_recordings ADD COLUMN IF NOT EXISTS credits_v INTEGER")   # are read again
            self.db.execute("ALTER TABLE mb_recordings ADD COLUMN IF NOT EXISTS release TEXT")   # and the album they're on
        # v21: adsb_positions (ADS-B from the receiver's feed), a new table: SCHEMA above makes it
        if 0 < version < 23:                    # v23: which house's receiver heard each plane; all until now were Lake's
            self.db.execute("ALTER TABLE adsb_positions ADD COLUMN IF NOT EXISTS house TEXT DEFAULT 'lake'")
        # v24: the Kitchen's recipes, their ingredients and photos, and the items' departments: new tables (SCHEMA)
        if 0 < version < 25:                    # v25: the week, the list and the pantry (new tables); items keyed as the
            self._kitchen_items_v25()           # list matches them, with a pantry status, a place and an H-E-B link
        if version != SCHEMA_VERSION:           # written only when it differs, so opening a connection never writes
            self.set_meta("schema_version", SCHEMA_VERSION)
        if hasattr(self, "recipes_reread"):     # the ingredient rules improved since these recipes were read
            self.recipes_reread()

    def _kitchen_items_v25(self) -> None:
        from ..kitchen.shopping import key

        for col in ("display", "pantry", "location", "heb_url"):
            self.db.execute(f"ALTER TABLE kitchen_items ADD COLUMN IF NOT EXISTS {col} TEXT")
        rows = self.db.execute("SELECT name, department, updated_at FROM kitchen_items").fetchall()
        merged: dict[str, tuple] = {}
        for name, dept, at in rows:
            merged.setdefault(key(name), (name, dept, at))
        with self.db:                           # a new table, not delete-and-insert: DuckDB's key index can refuse that
            self.db.execute("CREATE TABLE kitchen_items_v25 (name TEXT PRIMARY KEY, department TEXT, updated_at BIGINT, "
                            "display TEXT, pantry TEXT, location TEXT, heb_url TEXT)")
            self.db.executemany("INSERT INTO kitchen_items_v25 (name, display, department, updated_at) VALUES (?, ?, ?, ?)",
                                [(k, n, d, a) for k, (n, d, a) in merged.items()])
            self.db.execute("DROP TABLE kitchen_items")
            self.db.execute("ALTER TABLE kitchen_items_v25 RENAME TO kitchen_items")

    def _igate_details(self) -> None:
        import warnings

        from ..aprs.igate import details

        with warnings.catch_warnings():     # aprslib's invalid escapes, as in aprs/stream.py
            warnings.simplefilter("ignore", SyntaxWarning)
            import aprslib
        for col, kind in (("altitude", "DOUBLE"), ("symbol", "TEXT"), ("comment", "TEXT"), ("tocall", "TEXT")):
            self.db.execute(f"ALTER TABLE aprs_igate ADD COLUMN IF NOT EXISTS {col} {kind}")
        rows = []
        for rowid, raw in self.db.execute("SELECT rowid, raw FROM aprs_igate WHERE raw IS NOT NULL").fetchall():
            try:
                p = aprslib.parse(raw)
            except Exception:
                p = {"raw": raw}            # unreadable when it came: its tocall from the header, nothing else
            d = details(p)
            rows.append((rowid, d["altitude"], d["symbol"], d["comment"], d["tocall"]))
        if not rows:
            return
        with self.db:
            self.db.execute("CREATE TEMP TABLE igate_details (rid BIGINT, altitude DOUBLE, symbol TEXT, comment TEXT, tocall TEXT)")
            self.db.executemany("INSERT INTO igate_details VALUES (?, ?, ?, ?, ?)", rows)
            self.db.execute("UPDATE aprs_igate SET altitude = d.altitude, symbol = d.symbol, comment = d.comment, "
                            "tocall = d.tocall FROM igate_details d WHERE aprs_igate.rowid = d.rid")
            self.db.execute("DROP TABLE igate_details")

    def _whole_tag_lists(self) -> None:
        """Each add_tags proposal of a photo waiting in review, as a set_tags of its tags plus the ones it added
        (gone if it had them all). Photos being applied keep theirs: add_tags still applies."""
        from ..changes import Change
        from ..util import norm_tag

        rows = self.db.execute("SELECT q.photo_id, q.changes, p.tags FROM queue q JOIN photos p ON p.id = q.photo_id "
                               "WHERE q.status IN ('new', 'pending') AND q.changes LIKE '%add_tags%'").fetchall()
        with self.db:
            for pid, changes, tags in rows:
                current = (tags or "").split()
                have = {norm_tag(t) for t in current}
                out = []
                for d in json.loads(changes or "[]"):
                    c = Change.from_dict(d)
                    if c.action == "add_tags":
                        added = [t for t in c.tags if norm_tag(t) not in have]
                        if not added:
                            continue
                        c = Change("set_tags", pid, current + added, old=" ".join(current), source=c.source)
                    out.append(c.to_dict())
                self.db.execute("UPDATE queue SET changes=? WHERE photo_id=?", (json.dumps(out), pid))

    def memory_use(self) -> str:
        """What DuckDB holds now, against its limit, for the memory watchdog's reports."""
        used, spilled = self.db.execute("SELECT SUM(memory_usage_bytes), SUM(temporary_storage_bytes) FROM duckdb_memory()").fetchone()
        limit = self.db.execute("SELECT current_setting('memory_limit')").fetchone()[0]
        return f"{(used or 0) / 2**20:,.0f} MB in memory of its {limit} limit, {(spilled or 0) / 2**20:,.0f} MB in temporary files"

    def get_meta(self, key: str, default=None):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_meta(self, key: str, value) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, str(value)))
