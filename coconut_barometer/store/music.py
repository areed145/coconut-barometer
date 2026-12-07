"""Apple Music listening history (apple_music.py).

  music_tracks   each track seen, as Apple described it then; enriched: when the catalog filled in an imported one
  music_plays    each play. source 'hourly': an estimated start, the read that found it and the read before (it began
                 after that). source 'export': from Apple's data export (apple_export.py), with the exact start, how
                 long was heard, how it ended, and what it was played from
  mb_*           what MusicBrainz says about them (musicbrainz.py): each track asked once, found or not, the album
                 it was heard from and that album's own credits, and each artist's facts (type, origin, years, genres, tags)
  artist_profiles  what Claude says about each artist with over 5 plays: scenes, styles, decades, country (artist_profiles.py)"""
from __future__ import annotations

import json

from .db import Database

MB_RELS_VERSION = 2              # which artist relations an artist was looked up for (musicbrainz.ARTIST_ROLES): 2 added
                                 # supporting musicians, subgroups, other names, teachers and family
MB_CREDITS_VERSION = 2           # what a track's credits were read for (musicbrainz.credits): 2 kept each person's
                                 # detail (instrument, vocals, co-producer), and found tracks are read again for it
MB_TRACK_ITEMS = 40              # tracks named for one credit in the graph (store.mb_graph)
TRACK_COLUMNS = ("id", "kind", "name", "artist", "album", "genres", "duration_ms", "release_date", "isrc", "artwork", "url", "bg_color", "text_color", "composer")
EXPORT_COLUMNS = ("{started: 'BIGINT', track_id: 'VARCHAR', song: 'VARCHAR', artist: 'VARCHAR', album: 'VARCHAR', "
                  "duration_ms: 'BIGINT', listened_ms: 'BIGINT', end_reason: 'VARCHAR', utc_offset: 'BIGINT', "
                  "container_type: 'VARCHAR', feature: 'VARCHAR', match: 'VARCHAR'}")


class MusicStore(Database):
    def music_save(self, tracks: list[dict], plays: list[tuple], snapshot: str, now: int, missed: int) -> None:
        """One read, all or nothing, so a crash between the two can't count the same plays again."""
        total = int(self.get_meta("music_missed") or 0) + missed
        first = self.get_meta("music_first_read") is None
        marks = ", ".join("?" * len(TRACK_COLUMNS))
        with self.db:
            for t in tracks:
                self.db.execute(f"INSERT OR IGNORE INTO music_tracks ({', '.join(TRACK_COLUMNS)}, first_seen) VALUES ({marks}, ?)",
                                (*[t[c] for c in TRACK_COLUMNS], now))
            for p in plays:
                self.db.execute("INSERT INTO music_plays (track_id, played_at, seen_at, window_start, source) "
                                "VALUES (?, ?, ?, ?, 'hourly')", p)
            self.set_meta("music_snapshot", snapshot)
            self.set_meta("music_last_ok", now)
            self.set_meta("music_missed", total)
            if first:
                self.set_meta("music_first_read", now)

    def music_import(self, path: str) -> int:
        """The small file from apple_export.slim, replacing any imported before. Up to the first hourly read only:
        after that the reads have it. Read by DuckDB itself: it's over 100,000 rows."""
        before = int(self.get_meta("music_first_read") or 2 ** 62)
        reader = (f"read_csv(?, header=true, auto_detect=false, delim=',', quote='\"', escape='\"', compression='gzip', "
                  f"columns={EXPORT_COLUMNS})")
        with self.db:
            self.db.execute("DELETE FROM music_plays WHERE source = 'export'")
            self.db.execute(
                "INSERT OR IGNORE INTO music_tracks (id, kind, name, artist, album, genres, duration_ms, first_seen) "
                "SELECT track_id, 'export', any_value(song), any_value(artist), mode(album), '[]', max(duration_ms), min(started) "
                f"FROM {reader} GROUP BY track_id", (path,))
            self.db.execute(
                "INSERT INTO music_plays (track_id, played_at, seen_at, source, listened_ms, end_reason, context) "
                f"SELECT track_id, started, started, 'export', listened_ms, end_reason, COALESCE(NULLIF(feature, ''), container_type) "
                f"FROM {reader} WHERE started < ?", (path, before))
        return self.db.execute("SELECT COUNT(*) FROM music_plays WHERE source = 'export'").fetchone()[0]

    def music_imported(self) -> dict:
        r = self.db.execute("SELECT COUNT(*), MAX(played_at) FROM music_plays WHERE source = 'export'").fetchone()
        return {"plays": r[0], "until": r[1]}

    def music_to_enrich(self, limit: int) -> list[str]:
        """Tracks with a catalog number the catalog hasn't been asked about (or asked before composers were kept)."""
        return [r[0] for r in self.db.execute("SELECT id FROM music_tracks WHERE (enriched IS NULL OR composer IS NULL) "
                                              "AND regexp_full_match(id, '[0-9]+') ORDER BY id LIMIT ?", (limit,))]

    def music_enrich(self, ids: list[str], tracks: list[dict], now: int) -> None:
        """What the catalog said about them. Ones it didn't know are marked asked, so they aren't asked for ever."""
        with self.db:
            for t in tracks:
                self.db.execute("UPDATE music_tracks SET name=?, artist=?, album=?, genres=?, duration_ms=?, release_date=?, "
                                "isrc=?, artwork=?, url=?, bg_color=?, text_color=?, composer=? WHERE id=?", (*[t[c] for c in TRACK_COLUMNS[2:]], t["id"]))
            marks = ", ".join("?" * len(ids))
            self.db.execute(f"UPDATE music_tracks SET enriched=?, composer=COALESCE(composer, '') WHERE id IN ({marks})", (now, *ids))

    def music_plays(self, since: int) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT p.track_id, p.played_at, p.seen_at, p.window_start, COALESCE(p.listened_ms, t.duration_ms) AS ms, t.name, "
            "t.artist, t.album, t.genres, t.url, t.artwork IS NOT NULL AS has_art, t.bg_color, t.text_color FROM music_plays p JOIN music_tracks t ON t.id = p.track_id "
            "WHERE p.played_at >= ? ORDER BY p.played_at", (since,))]

    def music_between(self, start: int, end: int) -> list[dict]:
        return [r for r in self.music_plays(start) if r["played_at"] < end]

    def music_graph_plays(self) -> list[dict]:
        """Every play in order, with what the artist graph reads. mb_writers: MusicBrainz credits the track's writers."""
        return [dict(r) for r in self.db.execute(
            "SELECT p.played_at, COALESCE(p.listened_ms, t.duration_ms) AS ms, t.name, t.artist, t.genres, t.composer, "
            "w.track_id IS NOT NULL AS mb_writers FROM music_plays p JOIN music_tracks t ON t.id = p.track_id "
            "LEFT JOIN (SELECT DISTINCT track_id FROM mb_credits WHERE role = 'writer') w ON w.track_id = t.id "
            "WHERE t.artist <> '' ORDER BY p.played_at")]

    def music_latest(self, limit: int) -> list[dict]:
        """The newest plays, newest read first, each with its track."""
        return [dict(r) for r in self.db.execute(
            "SELECT p.track_id, p.played_at, p.seen_at, p.window_start, t.name, t.artist, t.album, t.url, "
            "t.artwork IS NOT NULL AS has_art, t.bg_color FROM music_plays p JOIN music_tracks t ON t.id = p.track_id "
            "ORDER BY p.seen_at DESC, p.played_at DESC LIMIT ?", (limit,))]

    def music_recent(self, limit: int) -> list[dict]:
        """The newest plays, each track once (at its latest play), newest first."""
        return [dict(r) for r in self.db.execute(
            "SELECT p.track_id, MAX(p.played_at) AS played_at, ANY_VALUE(t.name) AS name, ANY_VALUE(t.artist) AS artist, "
            "ANY_VALUE(t.album) AS album, BOOL_OR(t.artwork IS NOT NULL) AS has_art, ANY_VALUE(t.bg_color) AS bg_color "
            "FROM music_plays p JOIN music_tracks t ON t.id = p.track_id GROUP BY p.track_id ORDER BY played_at DESC LIMIT ?", (limit,))]

    def music_artwork(self, track_id: str) -> str | None:
        r = self.db.execute("SELECT artwork FROM music_tracks WHERE id = ?", (track_id,)).fetchone()
        return r[0] if r else None

    def music_rain(self, since: int, until: int | None = None) -> tuple[list[tuple], int | None, int | None]:
        """Every wet minute from `since` (to `until`, left out), and the time the stations cover."""
        wet = [tuple(r) for r in self.db.execute("SELECT device_id, ts, rain FROM wx_obs WHERE rain > 0 AND ts >= ? AND ts < ?",
                                                 (since, until if until is not None else 1 << 62))]
        first, last = self.db.execute("SELECT MIN(ts), MAX(ts) FROM wx_obs").fetchone()
        return wet, first, last

    def music_first_play(self) -> int | None:
        return self.db.execute("SELECT MIN(played_at) FROM music_plays").fetchone()[0]

    def music_play_count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM music_plays").fetchone()[0]

    # ---- MusicBrainz (musicbrainz.py) ---------------------------------------------------------------------
    _MB_PLAYS = "LEFT JOIN (SELECT track_id, COUNT(*) AS n FROM music_plays GROUP BY track_id) p ON p.track_id = {}"

    def mb_to_ask(self, limit: int) -> list[dict]:
        """Tracks MusicBrainz hasn't been asked about, most played first. One Apple's catalog will still fill in (its
        ISRC, from an imported track) waits for that. Then tracks found before their credits kept what each person
        did (MB_CREDITS_VERSION), with the recording found ("recording", "how"), to be read again by it alone."""
        return [dict(r) for r in self.db.execute(
            f"SELECT t.id, t.name, t.artist, t.album, t.isrc, r.recording, r.how FROM music_tracks t "
            f"LEFT JOIN mb_recordings r ON r.track_id = t.id {self._MB_PLAYS.format('t.id')} "
            "WHERE t.artist <> '' AND ((r.track_id IS NULL "
            "AND (t.isrc IS NOT NULL OR t.enriched IS NOT NULL OR NOT regexp_full_match(t.id, '[0-9]+'))) "
            "OR (r.recording IS NOT NULL AND COALESCE(r.credits_v, 1) < ?)) "
            "ORDER BY (r.track_id IS NULL) DESC, COALESCE(p.n, 0) DESC, t.id LIMIT ?", (MB_CREDITS_VERSION, limit))]

    def mb_save_track(self, track_id: str, recording: str | None, how: str, credits: list[dict], now: int,
                      release: str | None = None) -> None:
        """release: the album it was heard from (musicbrainz.pick_release), whose own credits count for it too."""
        with self.db:
            self.db.execute("DELETE FROM mb_credits WHERE track_id = ?", (track_id,))
            for c in credits:
                self.db.execute("INSERT INTO mb_credits (track_id, role, name, mbid, detail) VALUES (?, ?, ?, ?, ?)",
                                (track_id, c["role"], c["name"], c["mbid"], c.get("detail") or None))
            self.db.execute("INSERT OR REPLACE INTO mb_recordings (track_id, recording, how, asked, credits_v, release) "
                            "VALUES (?, ?, ?, ?, ?, ?)", (track_id, recording, how, now, MB_CREDITS_VERSION, release))

    def mb_releases_to_ask(self, limit: int) -> list[dict]:
        """Albums your matched tracks were heard from whose own credits haven't been asked for, most played first."""
        return [dict(r) for r in self.db.execute(
            f"SELECT r.release, any_value(t.album) AS album FROM mb_recordings r JOIN music_tracks t ON t.id = r.track_id "
            f"{self._MB_PLAYS.format('t.id')} WHERE r.release IS NOT NULL "
            "AND r.release NOT IN (SELECT release FROM mb_releases) "
            "GROUP BY r.release ORDER BY SUM(COALESCE(p.n, 0)) DESC, r.release LIMIT ?", (limit,))]

    def mb_save_release(self, release: str, title: str, credits: list[dict], now: int) -> None:
        with self.db:
            self.db.execute("DELETE FROM mb_release_credits WHERE release = ?", (release,))
            for c in credits:
                self.db.execute("INSERT INTO mb_release_credits (release, role, name, mbid, detail) VALUES (?, ?, ?, ?, ?)",
                                (release, c["role"], c["name"], c["mbid"], c.get("detail") or None))
            self.db.execute("INSERT OR REPLACE INTO mb_releases (release, title, asked) VALUES (?, ?, ?)", (release, title, now))

    # Every credit on every track: its own, and its album's (marked "(album)" in detail).
    _MB_ALL_CREDITS = ("(SELECT track_id, role, name, mbid, detail FROM mb_credits UNION ALL "
                       "SELECT r.track_id, rc.role, rc.name, rc.mbid, COALESCE(rc.detail, rc.role) || ' (album)' "
                       "FROM mb_recordings r JOIN mb_release_credits rc ON rc.release = r.release)")

    def mb_track_credits(self, title: str | None = None, artist: str | None = None, album: str | None = None,
                         limit: int = 12) -> list[dict]:
        """Tracks in the library matching a title, artist and album (each a part, ignoring case and punctuation), most
        played first, each with what MusicBrainz credits on it: [{track, artist, album, plays, looked_up, found,
        credits: [{name, role, detail}]}]. looked_up False: not asked yet; found False: MusicBrainz didn't have it."""
        def like(col, text):
            return (f"regexp_replace(lower({col}), '[^a-z0-9]+', '', 'g') LIKE ?",
                    "%" + "".join(ch for ch in (text or "").lower() if ch.isalnum()) + "%")
        where, args = ["t.artist <> ''"], []
        for col, text in (("t.name", title), ("t.artist", artist), ("t.album", album)):
            if text and any(ch.isalnum() for ch in text):
                w, a = like(col, text)
                where.append(w)
                args.append(a)
        if len(where) == 1:
            return []
        tracks = [dict(r) for r in self.db.execute(
            f"SELECT t.id, t.name AS track, t.artist, t.album, COALESCE(p.n, 0) AS plays, r.track_id IS NOT NULL AS looked_up, "
            f"r.recording IS NOT NULL AS found FROM music_tracks t LEFT JOIN mb_recordings r ON r.track_id = t.id "
            f"{self._MB_PLAYS.format('t.id')} WHERE {' AND '.join(where)} ORDER BY plays DESC, t.name LIMIT ?", (*args, limit))]
        if not tracks:
            return []
        marks = ", ".join("?" * len(tracks))
        by: dict = {}
        for r in self.db.execute(f"SELECT track_id, role, name, detail FROM {self._MB_ALL_CREDITS} c WHERE track_id IN ({marks}) "
                                 "ORDER BY track_id, CASE role WHEN 'artist' THEN 0 WHEN 'featured' THEN 1 ELSE 2 END, role, name",
                                 [t["id"] for t in tracks]):
            by.setdefault(r["track_id"], []).append({"name": r["name"], "role": r["role"], **({"detail": r["detail"]} if r["detail"] else {})})
        return [{**{k: v for k, v in t.items() if k != "id"}, "looked_up": bool(t["looked_up"]), "found": bool(t["found"]),
                 "credits": by.get(t["id"], [])} for t in tracks]

    def mb_artists_to_ask(self, limit: int) -> list[dict]:
        """The artists your tracks are credited to (main or featured) not looked up yet, then those looked up before
        their facts or today's relations (MB_RELS_VERSION) were kept, most played first. Until then they keep what
        they had."""
        return [dict(r) for r in self.db.execute(
            f"SELECT c.mbid, any_value(c.name) AS name FROM mb_credits c {self._MB_PLAYS.format('c.track_id')} "
            "LEFT JOIN mb_artists a ON a.mbid = c.mbid "
            "WHERE c.role IN ('artist', 'featured') AND (a.profiled IS NULL OR COALESCE(a.rels_v, 1) < ?) "
            "GROUP BY c.mbid ORDER BY bool_or(a.profiled IS NULL) DESC, SUM(COALESCE(p.n, 0)) DESC, c.mbid LIMIT ?",
            (MB_RELS_VERSION, limit))]

    def mb_save_artist(self, mbid: str, name: str, rels: list[dict], now: int, facts: dict | None = None) -> None:
        """facts: musicbrainz.artist_facts (type, country, area, begin_year, end_year, genres, tags)."""
        f = facts or {}
        with self.db:
            self.db.execute("DELETE FROM mb_artist_rels WHERE mbid = ?", (mbid,))
            for r in rels:
                self.db.execute("INSERT INTO mb_artist_rels (mbid, role, other, other_name) VALUES (?, ?, ?, ?)",
                                (mbid, r["role"], r["mbid"], r["name"]))
            self.db.execute("INSERT OR REPLACE INTO mb_artists (mbid, name, asked, type, country, area, begin_year, end_year, "
                            "genres, tags, profiled, rels_v) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (mbid, name, now, f.get("type"), f.get("country"), f.get("area"), f.get("begin_year"),
                             f.get("end_year"), json.dumps(f.get("genres") or []), json.dumps(f.get("tags") or []), now,
                             MB_RELS_VERSION))

    def mb_graph(self, wanted=None) -> dict:
        """What the artist graph reads: each (track artist, role, credited name, MBID) with its track count and, but
        for the main credit, its tracks (items: [{track, album, detail}], the first MB_TRACK_ITEMS), and the artists'
        relations. wanted(track artist) -> bool: only those artists' tracks. Every credit in the library, with its
        tracks, took more than DuckDB's 512 MB to gather (Dec 7, Music → Artists for 7 days), and a period's graph
        draws at most a few hundred artists."""
        where, params = "", ()
        if wanted is not None:
            names = [r[0] for r in self.db.execute("SELECT DISTINCT artist FROM music_tracks WHERE artist <> ''") if wanted(r[0])]
            where, params = "WHERE t.artist IN (SELECT unnest(?::VARCHAR[])) ", (names,)
        credits = [] if wanted is not None and not params[0] else [dict(r) for r in self.db.execute(
            "SELECT t.artist, c.role, c.name, c.mbid, COUNT(DISTINCT c.track_id) AS tracks, "
            "list({'track': t.name, 'album': t.album, 'detail': c.detail} ORDER BY t.album, t.name) "
            f"FILTER (WHERE c.role <> 'artist')[1:{MB_TRACK_ITEMS}] AS items "
            f"FROM {self._MB_ALL_CREDITS} c JOIN music_tracks t ON t.id = c.track_id {where}"
            "GROUP BY t.artist, c.role, c.name, c.mbid", params)]
        rels = [dict(r) for r in self.db.execute(
            "SELECT r.mbid, a.name, r.role, r.other, r.other_name FROM mb_artist_rels r JOIN mb_artists a ON a.mbid = r.mbid")]
        return {"credits": credits, "rels": rels, "artists": self.mb_artists()}

    def mb_artists(self) -> dict:
        """MBID -> what MusicBrainz says of the artist (type, country, area, years, genres, tags), for those profiled."""
        return {r["mbid"]: {**dict(r), "genres": json.loads(r["genres"] or "[]"), "tags": json.loads(r["tags"] or "[]")}
                for r in self.db.execute("SELECT mbid, type, country, area, begin_year, end_year, genres, tags "
                                         "FROM mb_artists WHERE profiled IS NOT NULL")}

    def mb_progress(self) -> dict:
        r = self.db.execute("SELECT COUNT(*), COUNT(recording), COUNT(recording) FILTER (WHERE COALESCE(credits_v, 1) < ?) "
                            "FROM mb_recordings", (MB_CREDITS_VERSION,)).fetchone()
        total = self.db.execute("SELECT COUNT(*) FROM music_tracks WHERE artist <> ''").fetchone()[0]
        artists = self.db.execute("SELECT COUNT(*) FROM mb_artists").fetchone()[0]
        albums = self.db.execute("SELECT COUNT(*) FROM mb_releases").fetchone()[0]
        return {"asked": r[0], "found": r[1], "tracks": total, "artists": artists, "rereading": r[2], "albums": albums}

    # ---- artist profiles (artist_profiles.py) -------------------------------------------------------------
    def music_artist_plays(self) -> list[tuple[str, int]]:
        """(track artist, plays), most played first: credited() turns these into main artists."""
        return [tuple(r) for r in self.db.execute(
            "SELECT t.artist, COUNT(*) AS n FROM music_plays p JOIN music_tracks t ON t.id = p.track_id "
            "WHERE t.artist <> '' GROUP BY t.artist ORDER BY n DESC, t.artist")]

    def profiles(self) -> dict[str, dict]:
        """artist -> what Claude said: scenes, styles, decades (lists), country. An artist it didn't know has empty ones."""
        return {r["artist"]: {"scenes": json.loads(r["scenes"] or "[]"), "styles": json.loads(r["styles"] or "[]"),
                              "decades": json.loads(r["decades"] or "[]"), "country": r["country"]}
                for r in self.db.execute("SELECT artist, scenes, styles, decades, country FROM artist_profiles")}

    def profiles_save(self, rows: list[dict], model: str, now: int) -> None:
        with self.db:
            for r in rows:
                self.db.execute("INSERT OR REPLACE INTO artist_profiles (artist, scenes, styles, decades, country, model, asked) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?)", (r["artist"], json.dumps(r["scenes"]), json.dumps(r["styles"]),
                                                                json.dumps(r["decades"]), r["country"], model, now))

    def music_graph_version(self) -> tuple:
        """Changes whenever what the artist graph is made from does: plays, tracks, MusicBrainz's answers, profiles.
        The explorer (music_explore.py) rebuilds its whole graph when it does."""
        return tuple(self.db.execute(
            "SELECT (SELECT COUNT(*) FROM music_plays), (SELECT MAX(played_at) FROM music_plays), "
            "(SELECT COUNT(*) FROM music_tracks), (SELECT MAX(enriched) FROM music_tracks), "
            "(SELECT COUNT(*) FROM mb_recordings), (SELECT MAX(asked) FROM mb_recordings), "
            "(SELECT COUNT(*) FROM mb_releases), (SELECT MAX(asked) FROM mb_releases), "
            "(SELECT COUNT(*) FROM mb_artists), (SELECT MAX(asked) FROM mb_artists), "
            "(SELECT COUNT(*) FROM artist_profiles), (SELECT MAX(asked) FROM artist_profiles)").fetchone())

    def profiles_clear(self) -> None:
        self.db.execute("DELETE FROM artist_profiles")
