"""Apple Music: the developer token Apple needs, working out new plays from lists with no times, the reads, the
report, and connecting (whose page alone may load Apple's script)."""
import base64
import csv
import gzip
import json
import os
import tempfile
import unittest

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from fastapi.testclient import TestClient

from fakes import FakeFlickr, FakeVision, CFG
from coconut_barometer import apple_export as X
from coconut_barometer import local
from coconut_barometer import music_insights as I
from coconut_barometer import apple_music as M
from coconut_barometer.config import from_dict
from coconut_barometer.store import Store
from coconut_barometer.web import security
from coconut_barometer.web.api import music as music_api
from coconut_barometer.web.app import create_app
from coconut_barometer.web.security import hash_password

PASSWORD = "correct horse battery"
KEY = ec.generate_private_key(ec.SECP256R1())
PEM = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
NOON = 1_790_000_000


def cfg(user_token="user-token", every=60):
    return {"apple_music": {"team_id": "TEAM123456", "key_id": "KEY1234567", "private_key": PEM, "user_token": user_token,
                            "every_minutes": every}}


def song(i, minutes=4):
    return {"id": i, "type": "songs", "attributes": {"name": f"Song {i}", "artistName": f"Artist {i}", "albumName": f"Album {i}",
                                                     "genreNames": ["Rock", "Music"], "durationInMillis": minutes * 60000}}


class Answer:
    def __init__(self, body=None, status=200):
        self.body, self.status_code = body or {"data": []}, status

    def json(self):
        return self.body


def answers(*ids, status=200):
    return lambda url, headers, timeout: Answer({"data": [song(i) for i in ids]}, status)


def unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class TokenTest(unittest.TestCase):
    def check(self, token):
        head, body, sig = token.split(".")
        raw = unb64(sig)
        self.assertEqual(len(raw), 64)                # r and s side by side, not DER
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        try:
            KEY.public_key().verify(der, f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))
        except InvalidSignature:
            self.fail("signature doesn't verify")
        return json.loads(unb64(head)), json.loads(unb64(body))

    def test_what_apple_asks_for(self):
        head, body = self.check(M.developer_token(cfg(), 600, now=NOON))
        self.assertEqual(head, {"alg": "ES256", "kid": "KEY1234567"})
        self.assertEqual(body, {"iss": "TEAM123456", "iat": NOON, "exp": NOON + 600})

    def test_a_key_pasted_into_a_one_line_field_still_works(self):
        c = cfg()
        c["apple_music"]["private_key"] = PEM.replace("\n", " ")
        self.check(M.developer_token(c))

    def test_bad_settings_say_so_without_the_key(self):
        c = cfg()
        c["apple_music"]["private_key"] = "not a key"
        with self.assertRaises(M.MusicError) as e:
            M.developer_token(c)
        self.assertNotIn("not a key", str(e.exception))
        with self.assertRaises(M.MusicError):
            M.developer_token({"apple_music": {"team_id": None, "key_id": None, "private_key": None}})


class NewPlaysTest(unittest.TestCase):
    def test_nothing_played(self):
        self.assertEqual(len(M.new_plays(list("abc"), list("abc"))), 0)

    def test_new_tracks_on_top(self):
        self.assertEqual(len(M.new_plays(list("abc"), list("xyabc"))), 2)

    def test_old_tracks_played_again_move_up(self):
        self.assertEqual(len(M.new_plays(list("abc"), list("cab"))), 1)
        self.assertEqual(len(M.new_plays(list("abc"), list("bca"))), 2)

    def test_a_repeat_the_list_keeps_twice(self):
        self.assertEqual(len(M.new_plays(list("abc"), list("aabc"))), 1)

    def test_the_end_falling_off_isnt_a_play(self):
        self.assertEqual(len(M.new_plays(list("abcd"), list("xabc"))), 1)

    def test_older_tracks_a_longer_list_reaches_arent_plays(self):
        self.assertEqual(len(M.new_plays(list("ab"), list("abcd"))), 0)
        self.assertEqual(len(M.new_plays(list("ab"), list("xabcd"))), 1)

    def test_everything_new(self):
        self.assertEqual(len(M.new_plays(list("abc"), list("xyz"))), 3)

    def test_a_late_play_below_ones_already_read_is_new_and_nothing_else_is(self):
        before = ["comp", "o1", "o2", "o3"]
        self.assertEqual(M.new_plays(before, ["phone", "comp", "o1", "o2", "o3"]), [0])
        self.assertEqual(M.new_plays(before, ["comp", "phone", "o1", "o2", "o3"]), [1])
        self.assertEqual(M.new_plays(before, ["comp", "o1", "o2", "phone", "o3"]), [3])
        self.assertEqual(M.new_plays(before, ["comp", "o1", "o2", "o3", "phone"]), [])   # older than all we know

    def test_a_late_play_and_a_track_played_again(self):
        self.assertEqual(M.new_plays(list("abc"), list("cayb")), [0, 2])

    def test_the_order_remembered_puts_back_what_a_read_left_out(self):
        self.assertEqual(M._remember(list("ac"), list("abc")), list("abc"))
        self.assertEqual(M._remember(list("bc"), list("abc")), list("abc"))
        self.assertEqual(M._remember(list("xcab"), list("abc")), list("xcab"))

    def test_times_stack_back_from_the_read_and_stop_at_the_last_one(self):
        self.assertEqual(M.play_times([100, 200], 0, 1000), [900, 700])
        self.assertEqual(M.play_times([500, 500, 500], 400, 1000), [500, 400, 400])


class ReadsTest(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "t.duckdb")
        self.store = Store(self.path)
        self.addCleanup(self.store.close)
        self.music = M.Music(cfg())

    def read(self, *ids, at=NOON):
        return self.music.poll(self.store, at, get=answers(*ids))

    def test_the_first_read_is_only_the_starting_point(self):
        self.assertEqual(self.read("a", "b"), 0)
        self.assertEqual(self.store.music_play_count(), 0)
        self.assertEqual(self.read("a", "b", at=NOON + 3600), 0)

    def test_new_plays_are_stored_with_their_window(self):
        self.read("a", "b")
        self.assertEqual(self.read("x", "a", "b", at=NOON + 3600), 1)
        p = self.store.music_plays(0)[0]
        self.assertEqual((p["name"], p["played_at"], p["seen_at"], p["window_start"]),
                         ("Song x", NOON + 3600 - 240, NOON + 3600, NOON))

    def test_library_songs_are_asked_for_and_kept_without_a_foreign_cover(self):
        urls = []
        lib = {"id": "i.abc", "type": "library-songs",
               "attributes": {"name": "Lay Down Sally", "artistName": "Jerry Garcia Band", "durationInMillis": 300000,
                              "artwork": {"url": "https://blobstore.apple.com/{w}x{h}.jpg"}}}

        def get(url, headers, timeout):
            urls.append(url)
            return Answer({"data": [lib, song("a")] if len(urls) > 1 else [song("a")]})
        self.music.poll(self.store, NOON, get=get)
        self.assertIn("types=songs,library-songs", urls[0])
        self.assertEqual(self.music.poll(self.store, NOON + 3600, get=get), 1)
        p = self.store.music_plays(0)[0]
        self.assertEqual((p["name"], p["artist"], p["has_art"]), ("Lay Down Sally", "Jerry Garcia Band", False))
        self.assertEqual(self.store.music_to_enrich(10), [])          # the catalog doesn't know library ids

    def test_switching_types_counts_only_whats_above_the_old_list(self):
        self.read("a", "b", "c")
        self.store.set_meta("music_types", "")                         # a list read before library songs were asked for
        self.assertEqual(self.read("x", "a", "lib1", "b", "lib2", "c", at=NOON + 3600), 1)
        self.assertEqual(self.read("x", "a", "lib1", "b", "lib2", "c", at=NOON + 7200), 0)
        self.assertEqual(self.read("y", "x", "a", "lib1", "b", "lib2", "c", at=NOON + 10800), 1)

    def test_a_late_play_is_counted_once_without_counting_the_ones_above_it(self):
        self.read("comp", "o1", "o2")
        self.assertEqual(self.read("comp", "phone", "o1", "o2", at=NOON + 3600), 1)
        self.assertEqual([p["name"] for p in self.store.music_plays(0)], ["Song phone"])
        self.assertEqual(self.read("comp", "phone", "o1", "o2", at=NOON + 7200), 0)

    def test_a_track_left_out_once_isnt_new_when_it_comes_back(self):
        self.read("a", "b", "c")
        self.read("a", "c", at=NOON + 3600)
        self.assertEqual(self.read("a", "b", "c", at=NOON + 7200), 0)

    def test_a_repeat_the_list_keeps_twice_is_one_play_not_one_each_read(self):
        self.read("a", "b")
        self.assertEqual(self.read("a", "a", "b", at=NOON + 3600), 1)
        self.assertEqual(self.read("a", "a", "b", at=NOON + 7200), 0)

    def test_pages_are_followed_but_only_on_apples_api(self):
        seen = []

        def get(url, headers, timeout):
            seen.append(url)
            if len(seen) == 1:
                return Answer({"data": [song("a")], "next": "/v1/me/recent/played/tracks?offset=10"})
            return Answer({"data": [song("b")], "next": "https://elsewhere.example/steal"})
        self.assertEqual([i["id"] for i in M.fetch_recent(cfg(), get=get)], ["a", "b"])
        self.assertEqual(len(seen), 2)
        self.assertTrue(all(u.startswith(M.API) for u in seen))

    def test_a_passing_failure_is_asked_again(self):
        codes = [504, 503, 200]

        def get(url, headers, timeout):
            return Answer({"data": [song("a")]}, codes.pop(0))
        waits = []
        self.assertEqual([i["id"] for i in M.fetch_recent(cfg(), get=get, sleep=waits.append)], ["a"])
        self.assertEqual(waits, list(M.RETRIES))

    def test_a_page_that_keeps_failing_loses_the_whole_read_and_it_retries_soon(self):
        calls = []

        def get(url, headers, timeout):
            calls.append(url)
            if len(calls) == 1:
                return Answer({"data": [song("a")], "next": "/v1/me/recent/played/tracks?offset=10"})
            return Answer(status=504)
        self.assertEqual(self.read("old"), 0)
        original = M.fetch_recent
        self.addCleanup(setattr, M, "fetch_recent", original)
        M.fetch_recent = lambda c, get: original(c, get=get, sleep=lambda _: None)
        self.music.run_once(self.store, NOON + 3600, get=get)
        self.assertEqual(self.store.music_play_count(), 0)
        s = self.music.state(self.store)
        self.assertIn("504", s["error"])
        self.assertFalse(s["reconnect"])
        self.assertFalse(self.music.due(self.store, NOON + 3600 + M.RETRY_READ_SECONDS - 1))
        self.assertTrue(self.music.due(self.store, NOON + 3600 + M.RETRY_READ_SECONDS))

    def test_a_refusal_isnt_asked_again(self):
        calls = []

        def get(url, headers, timeout):
            calls.append(url)
            return Answer(status=403)
        with self.assertRaises(M.NotAuthorized):
            M.fetch_recent(cfg(), get=get, sleep=self.fail)
        self.assertEqual(len(calls), 1)

    def test_the_tokens_go_where_apple_says(self):
        got = {}

        def get(url, headers, timeout):
            got.update(headers)
            return Answer()
        M.fetch_recent(cfg(), get=get)
        self.assertEqual(got["Music-User-Token"], "user-token")
        self.assertTrue(got["Authorization"].startswith("Bearer "))

    def test_a_full_list_of_new_plays_is_counted_as_a_loss(self):
        self.read("a")
        ids = [str(i) for i in range(50)]
        self.assertEqual(self.read(*ids, at=NOON + 3600), 50)
        self.assertEqual(self.music.state(self.store)["missed"], 1)

    def test_only_due_reads_happen_and_a_refusal_asks_to_connect_again(self):
        self.assertTrue(self.music.due(self.store, NOON))
        self.store.set_meta("music_last_poll", NOON)
        self.assertFalse(self.music.due(self.store, NOON + 3599))
        self.assertTrue(self.music.due(self.store, NOON + 3600))
        self.assertFalse(M.Music(cfg(user_token=None)).due(self.store, NOON + 3600))
        self.assertEqual(self.music.run_once(self.store, NOON + 3600, get=answers(status=403))["status"], "failed")
        s = self.music.state(self.store)
        self.assertTrue(s["reconnect"])
        self.assertIn("connect again", s["error"])

    def test_the_report(self):
        self.read("old")
        self.read("a", "b", "old", at=NOON + 3600)
        d = self.music.report(self.store, 7, "America/Los_Angeles", NOON + 3600)
        self.assertEqual(d["totals"], {"plays": 2, "minutes": 8, "tracks": 2, "artists": 2})
        self.assertEqual(d["genres"], [{"label": "Rock", "plays": 2}])        # "Music" tells nothing
        self.assertEqual(sum(map(sum, d["heat"])), 2)
        self.assertEqual(len(d["series"]), 8)
        self.assertEqual(sum(r["plays"] for r in d["series"]), 2)
        self.assertEqual(d["period"]["days"], 8)
        self.assertFalse(d["period"]["custom"])

    def test_the_latest_plays_whatever_the_period(self):
        self.read("old")
        self.read("a", "b", "old", at=NOON + 3600)
        d = self.music.latest(self.store)
        self.assertEqual({p["name"] for p in d["plays"]}, {"Song a", "Song b"})
        self.assertIn("connected", d["state"])

    def test_a_custom_period_is_whole_days_in_the_viewers_zone(self):
        import datetime as dt
        from zoneinfo import ZoneInfo

        from coconut_barometer import periods as P
        self.read("old")
        self.read("a", "b", "old", at=NOON + 3600)
        day = dt.datetime.fromtimestamp(NOON, ZoneInfo("America/Los_Angeles")).date()
        d = self.music.report(self.store, 30, "America/Los_Angeles", NOON + 86400 * 40, dates=P.Dates(day, day))
        self.assertEqual(d["totals"]["plays"], 2)
        self.assertEqual(d["period"], {"start": day.isoformat(), "end": day.isoformat(), "days": 1, "custom": True})
        self.assertEqual([r["day"] for r in d["series"]], [day.isoformat()])
        self.assertIsNone(d["previous"])                                    # nothing the day before
        before = self.music.report(self.store, 30, "America/Los_Angeles", NOON + 86400 * 40,
                                   dates=P.Dates(day + dt.timedelta(days=1), day + dt.timedelta(days=1)))
        self.assertEqual((before["totals"]["plays"], before["previous"]["plays"]), (0, 2))

    def test_the_report_survives_a_nonsense_timezone(self):
        self.assertEqual(self.music.report(self.store, 7, "Not/AZone", NOON)["totals"]["plays"], 0)


ACTIVITY = ("Event Type", "Song Name", "Event Start Timestamp", "Play Duration Milliseconds", "Media Type", "Item Type", "End Reason Type",
            "Album Name", "Media Duration In Milliseconds", "UTC Offset In Seconds", "Container Type", "Feature Name", "IP Latitude", "Apple ID Number")
DAILY = ("Date Played", "Hours", "Track Description", "Track Reference", "Track Identifier")


def play(song, start="2024-03-01T10:15:00.000Z", heard=200000, event="PLAY_END", end="NATURAL_END_OF_TRACK", kind="ITUNES_STORE_CONTENT"):
    return (event, song, start, heard, "AUDIO", kind, end, "An Album", 210000, -25200, "PLAYLIST", "library / playlist_detail", "35.3", "12345678")


def write(path, head, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(rows)
    return path


class ExportTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def slim(self, plays, daily):
        a = write(os.path.join(self.dir, "a.csv"), ACTIVITY, plays)
        d = write(os.path.join(self.dir, "d.csv"), DAILY, daily)
        out = os.path.join(self.dir, "out.csv.gz")
        X.slim(a, d, out, log=lambda _: None)
        with gzip.open(out, "rt", newline="") as f:
            return out, list(csv.DictReader(f))

    def test_only_real_plays_are_kept(self):
        _, rows = self.slim([play("Whole"), play("Whole"), play("Long enough", heard=31000, end="TRACK_SKIPPED_FORWARDS"),
                             play("Skipped", heard=5000, end="TRACK_SKIPPED_FORWARDS"), play("Started", event="PLAY_START"),
                             play("Not music", kind="INVALID")], [])
        self.assertEqual([r["song"] for r in rows], ["Whole", "Long enough"])

    def test_nothing_personal_is_kept(self):
        out, _ = self.slim([play("Song")], [])
        with gzip.open(out, "rt") as f:
            text = f.read()
        self.assertNotIn("35.3", text)
        self.assertNotIn("12345678", text)

    def test_the_same_hour_settles_a_title_two_artists_share(self):
        _, rows = self.slim([play("Home")], [("20240301", "9", "Wrong Band - Home", "111", "111"),
                                             ("20240301", "4, 10", "Right Band - Home", "222", "222"),
                                             ("20230101", "1", "Wrong Band - Home", "111", "111")])
        self.assertEqual((rows[0]["artist"], rows[0]["track_id"], rows[0]["match"]), ("Right Band", "222", "hour"))

    def test_a_title_alone_is_the_last_resort_and_no_match_keeps_the_play(self):
        _, rows = self.slim([play("Rare"), play("Unknown")], [("20200101", "1", "Some Band - Rare", "333", "333")])
        self.assertEqual([r["match"] for r in rows], ["title", "none"])
        self.assertEqual(rows[1]["artist"], "")
        self.assertTrue(rows[1]["track_id"].startswith("x-"))


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = Store(os.path.join(self.dir, "t.duckdb"))
        self.addCleanup(self.store.close)
        self.music = M.Music(cfg())
        a = write(os.path.join(self.dir, "a.csv"), ACTIVITY, [play("Old, \"quoted\" song"), play("New", "2030-01-01T00:00:00.000Z")])
        d = write(os.path.join(self.dir, "d.csv"), DAILY, [("20240301", "10", "Band - Old, \"quoted\" song", "444", "444")])
        self.file = os.path.join(self.dir, "out.csv.gz")
        X.slim(a, d, self.file, log=lambda _: None)

    def test_importing_twice_replaces(self):
        self.assertEqual(self.store.music_import(self.file), 2)
        self.assertEqual(self.store.music_import(self.file), 2)
        p = self.store.music_plays(0)[0]
        self.assertEqual((p["name"], p["artist"], p["ms"], p["window_start"]), ('Old, "quoted" song', "Band", 200000, None))

    def test_the_hourly_reads_take_over_from_their_first(self):
        self.music.poll(self.store, NOON, get=answers("a"))
        self.assertEqual(self.store.music_import(self.file), 1)

    def test_the_report_uses_what_was_really_heard(self):
        self.store.music_import(self.file)
        d = self.music.report(self.store, M.ALL, "UTC", 1_900_000_000)
        self.assertEqual(d["totals"]["minutes"], 7)
        self.assertEqual(d["state"]["imported"]["plays"], 2)

    def test_all_means_all_however_old(self):
        self.store.music_import(self.file)
        self.assertEqual(self.music.report(self.store, M.ALL, "UTC", 2_000_000_000)["totals"]["plays"], 2)

    def test_the_catalog_fills_in_genres_once_and_marks_what_it_doesnt_know(self):
        self.store.music_import(self.file)
        got = {}

        def get(url, params, headers, timeout):
            got.update(params)
            return Answer({"data": [{**song("444"), "id": "444"}]})
        self.assertEqual(self.music.enrich(self.store, NOON, get), 1)
        self.assertEqual(got["ids"], "444")
        self.assertEqual(self.music.report(self.store, M.ALL, "UTC", 1_900_000_000)["genres"][0]["label"], "Rock")
        self.assertEqual(self.music.enrich(self.store, NOON, get), 0)


def row(track="1", artist="A", album="Album", bg="ff0000", at=NOON, genres='["Rock"]', art=True):
    return {"track_id": track, "played_at": at, "seen_at": at, "window_start": None, "ms": 60000, "name": f"Song {track}", "artist": artist,
            "album": album, "genres": genres, "url": None, "has_art": art, "bg_color": bg if art else None, "text_color": "ffffff" if art else None}


class InsightsTest(unittest.TestCase):
    UTC = __import__("datetime").timezone.utc

    def test_a_blend_keeps_its_color_among_grey_covers(self):
        r, g, b = I._rgb(I.blend(__import__("collections").Counter({"e01010": 2, "808080": 5, "202020": 5})))
        self.assertGreater(r, g + 60)

    def test_top_takes_the_cover_of_the_most_played_track(self):
        rows = [row("1"), row("2", bg="00ff00"), row("2", bg="00ff00")]
        self.assertEqual(I.top(rows, lambda r: r["artist"], 5), [{"label": "A", "plays": 3, "art": "2", "bg": "00ff00", "text": "ffffff"}])

    def test_a_track_with_no_cover_counts_but_shows_none(self):
        self.assertEqual(I.top([row(art=False)], lambda r: r["artist"], 5)[0]["art"], None)
        self.assertEqual(I.wall([row(art=False)]), [])

    def test_long_ranges_are_drawn_a_week_to_a_band(self):
        rows = [row(at=NOON), row(at=NOON + 86400)]
        self.assertEqual(len(I.strip(rows, self.UTC, 30)), 2)
        monday = 1_790_000_000 - (1_790_000_000 % 604800) + 4 * 86400
        self.assertEqual(len(I.strip([row(at=monday), row(at=monday + 86400)], self.UTC, 3650)), 1)
        sunday = monday - 86400                                    # weeks start Sunday: Sun + Mon share a band, Sat doesn't
        self.assertEqual(len(I.strip([row(at=sunday), row(at=monday)], self.UTC, 3650)), 1)
        self.assertEqual(len(I.strip([row(at=sunday - 86400), row(at=sunday)], self.UTC, 3650)), 2)

    def test_a_palette_is_the_main_colors_and_top_album(self):
        out = I.palettes([row(bg="ff0000"), row(bg="fe0101"), row(bg="0000ff")], self.UTC)
        self.assertEqual(len(out[0]["colors"]), 2)
        self.assertEqual(out[0]["colors"][0]["share"], 0.667)
        self.assertEqual(out[0]["album"]["label"], "Album · A")

    def test_rain_compares_wet_days_with_dry_ones(self):
        wet, dry = NOON, NOON + 86400
        plays = [row(artist="Wet", at=wet) for _ in range(30)] + [row(artist="Dry", at=dry) for _ in range(30)]
        d = I.weather(plays, [(1, wet, 0.6), (1, wet + 60, 0.6), (2, dry, 0.1)], NOON - 10, dry + 10, self.UTC)
        self.assertTrue(d["enough"])
        self.assertEqual((d["rainy_days"], d["plays"]), (1, 30))
        self.assertEqual(d["rainy"][0]["label"], "Wet")
        self.assertEqual(d["dry"][0]["label"], "Dry")

    def test_rain_needs_enough_plays_and_a_station(self):
        self.assertFalse(I.weather([row()], [(1, NOON, 5)], NOON - 1, NOON + 1, self.UTC)["enough"])
        self.assertFalse(I.weather([row()], [], None, None, self.UTC)["enough"])


class CoversTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(os.path.join(tempfile.mkdtemp(), "t.duckdb"))
        self.addCleanup(self.store.close)

    def test_the_upgrade_adds_colors_and_asks_about_every_track_again(self):
        self.store.db.execute("ALTER TABLE music_tracks DROP COLUMN bg_color")
        self.store.db.execute("ALTER TABLE music_tracks DROP COLUMN text_color")
        self.store.db.execute("INSERT INTO music_tracks (id, name, enriched, composer) VALUES ('123', 'S', 5, '')")
        self.store.set_meta("schema_version", 15)
        self.assertEqual(self.store.music_to_enrich(10), [])
        self.store.migrate()
        self.assertEqual(self.store.music_to_enrich(10), ["123"])
        self.assertEqual(self.store.db.execute("SELECT bg_color FROM music_tracks").fetchone()[0], None)

    def test_reads_keep_apples_colors(self):
        item = song("a")
        item["attributes"]["artwork"] = {"url": "https://is1.mzstatic.com/x/{w}x{h}bb.jpg", "bgColor": "123456", "textColor1": "eeeeee"}
        music = M.Music(cfg())
        music.poll(self.store, NOON, get=lambda u, headers, timeout: Answer({"data": []}))
        music.poll(self.store, NOON + 60, get=lambda u, headers, timeout: Answer({"data": [item]}))
        r = self.store.music_plays(0)[0]
        self.assertEqual((r["bg_color"], r["text_color"], r["has_art"]), ("123456", "eeeeee", True))


class WebTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        c = from_dict({**CFG, "database": os.path.join(self.dir, "t.duckdb"),
                       "web": {"secure_cookies": False, "allowed_hosts": ["testserver"]}})
        c["apple_music"].update(cfg()["apple_music"], user_token=None)
        store = Store(c["database"])
        store.set_password_hash("owner", hash_password(PASSWORD))
        store.close()
        self.app = create_app(c, FakeFlickr(), lambda: FakeVision(), background=False, scheduler=False)
        self.rt = self.app.state.runtime
        self.c = TestClient(self.app, base_url="http://testserver")
        self.csrf = None

    def login(self):
        self.csrf = self.c.post("/api/auth/login", json={"username": "owner", "password": PASSWORD}).json()["csrf"]

    def post(self, token="t", password=PASSWORD):
        return self.c.post("/api/music/connect", json={"token": token, "password": password}, headers={"X-CSRF-Token": self.csrf})

    def test_recent_and_stats_are_public_and_the_rest_signed_in_only(self):
        for path in ("/api/music/state", "/api/music/connect", "/api/music/graph", "/api/music/graph/state",
                     "/api/music/explore/facets", "/api/music/trip/t1"):
            self.assertEqual(self.c.get(path).status_code, 401, path)
        for path in ("/api/music/analytics", "/api/music/latest", "/api/music/weather"):
            self.assertEqual(self.c.get(path).status_code, 200, path)
        # a visitor sees the footnote's facts, not whether it's connected or what went wrong
        for path in ("/api/music/analytics", "/api/music/latest"):
            self.assertEqual(set(self.c.get(path).json()["state"]), set(music_api.PUBLIC_STATE), path)
        self.login()
        self.assertIn("connected", self.c.get("/api/music/latest").json()["state"])

    def test_only_the_connect_page_lets_apple_in(self):
        self.login()
        r = self.c.get("/api/music/connect")
        self.assertEqual(r.status_code, 200)
        self.assertIn("https://js-cdn.music.apple.com", r.headers["content-security-policy"])
        self.assertEqual(r.headers["cross-origin-opener-policy"], "unsafe-none")
        self.assertEqual(r.headers["referrer-policy"], "strict-origin")      # Apple's sign-in fails without it
        self.assertEqual(self.c.get("/").headers["referrer-policy"], "same-origin")
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertIn("frame-ancestors 'none'", r.headers["content-security-policy"])
        self.assertNotIn("PRIVATE KEY", r.text)
        self.assertNotIn("apple.com", security.CSP)
        self.assertNotIn("apple.com", self.c.get("/").headers["content-security-policy"])

    def test_connecting_needs_the_password_and_a_token_that_reads(self):
        self.login()
        original = M.fetch_recent
        self.addCleanup(setattr, M, "fetch_recent", original)
        M.fetch_recent = lambda *a, **k: []
        self.assertEqual(self.post(password="wrong password").status_code, 403)
        self.assertFalse(self.rt.cfg["apple_music"]["user_token"])

        def refuse(*a, **k):
            raise M.NotAuthorized("no")
        M.fetch_recent = refuse
        self.assertEqual(self.post().status_code, 400)
        self.assertNotIn("apple_music.user_token", self.rt.store().secret_rows())

        M.fetch_recent = lambda *a, **k: []
        self.assertEqual(self.post().status_code, 200)
        self.assertIn("apple_music.user_token", self.rt.store().secret_rows())

    def test_importing_needs_the_password_and_the_right_file(self):
        self.login()
        out = os.path.join(self.dir, "out.csv.gz")
        X.slim(write(os.path.join(self.dir, "a.csv"), ACTIVITY, [play("Song")]), write(os.path.join(self.dir, "d.csv"), DAILY, []), out, log=lambda _: None)
        with open(out, "rb") as f:
            body = f.read()
        send = lambda data, password: self.c.post("/api/music/import", content=data, headers={"X-CSRF-Token": self.csrf, "X-Confirm-Password": password})
        self.assertEqual(send(body, "wrong password").status_code, 403)
        self.assertEqual(send(b"not a gzip", PASSWORD.replace(" ", "%20")).status_code, 400)
        self.assertEqual(send(body, PASSWORD.replace(" ", "%20")).json(), {"plays": 1})
        self.assertEqual([f for f in os.listdir(self.dir) if f.endswith(".csv.gz") and f != "out.csv.gz"], [])

    def test_sync_now_is_a_job_next_in_line_and_only_one_waits(self):
        self.login()
        send = lambda: self.c.post("/api/music/sync", headers={"X-CSRF-Token": self.csrf}).json()
        self.assertEqual(send(), {"status": "not_connected"})
        self.rt.cfg["apple_music"]["user_token"] = "token"
        self.rt.review.jobs.put(("sync", ""))
        self.assertEqual(send(), {"status": "queued"})
        self.assertEqual(send(), {"status": "busy"})
        self.assertEqual(list(self.rt.review.jobs.queue)[0], ("music", ""))

    def test_a_local_copy_doesnt_read(self):
        self.login()
        local.set_on(True)
        self.addCleanup(local.set_on, False)
        self.assertEqual(self.c.post("/api/music/sync", headers={"X-CSRF-Token": self.csrf}).status_code, 409)

    def test_a_read_says_what_it_found_for_the_jobs_list(self):
        store = self.rt.store()
        self.rt.music.run_once(store, NOON, get=answers("a"))
        self.assertEqual(self.rt.music.run_once(store, NOON + 60, get=answers("x", "a")), {"status": "done", "rows": 1})

    def test_a_read_runs_on_the_worker_and_shows_as_a_job(self):
        c = from_dict({**CFG, "database": os.path.join(self.dir, "w.duckdb"), "web": {"secure_cookies": False, "allowed_hosts": ["testserver"]}})
        c["apple_music"].update(cfg()["apple_music"])
        Store(c["database"]).close()
        app = create_app(c, FakeFlickr(), lambda: FakeVision(), background=True, scheduler=False)
        rt = app.state.runtime
        original = M.fetch_recent
        self.addCleanup(setattr, M, "fetch_recent", original)
        M.fetch_recent = lambda *a, **k: [song("a")]
        self.assertEqual(rt.review.music_sync(), {"status": "queued"})
        rt.review.jobs.join()
        job = rt.review.recent[-1]
        self.assertEqual((job["kind"], job["status"], job["title"], job["rows"]), ("music", "done", "Apple Music", 0))
        self.assertTrue(rt.music.state(rt.store())["started"])

    def add_track(self, artwork):
        self.rt.store().db.execute("INSERT INTO music_tracks (id, name, artwork) VALUES ('77', 'S', ?)", (artwork,))

    def test_homes_glance_and_its_covers_are_public(self):
        db = self.rt.store().db
        db.execute("INSERT INTO music_tracks (id, name, artist, album, artwork, bg_color) VALUES "
                   "('77', 'S', 'A', 'B', 'https://is1-ssl.mzstatic.com/x/{w}x{h}bb.jpg', '112233'), ('78', 'T', 'A', 'B', NULL, NULL)")
        for i in range(12):
            db.execute("INSERT INTO music_tracks (id, name, artwork) VALUES (?, 'old', 'https://is1-ssl.mzstatic.com/o/{w}x{h}bb.jpg')", (f"o{i}",))
            db.execute("INSERT INTO music_plays (track_id, played_at) VALUES (?, ?)", (f"o{i}", NOON - 1000 + i))
        for tid, at in (("77", NOON), ("78", NOON + 60), ("77", NOON + 120)):
            db.execute("INSERT INTO music_plays (track_id, played_at) VALUES (?, ?)", (tid, at))
        tracks = self.c.get("/api/music/glance").json()["tracks"]
        self.assertEqual(len(tracks), music_api.GLANCE_TRACKS)
        self.assertEqual(tracks[:2], [{"name": "S", "artist": "A", "album": "B", "played_at": NOON + 120, "art": "77", "bg": "112233"},
                                      {"name": "T", "artist": "A", "album": "B", "played_at": NOON + 60, "art": None, "bg": None}])

        class Image:
            status_code, content, headers = 200, b"jpeg-bytes", {"content-type": "image/jpeg"}
        original = music_api.requests.get
        self.addCleanup(setattr, music_api.requests, "get", original)
        music_api.requests.get = lambda url, **k: Image
        self.assertEqual(self.c.get("/api/music/art/77", params={"s": 640}).status_code, 200)    # on the card
        self.assertEqual(self.c.get("/api/music/art/o0").status_code, 200)                       # older: on Stats, also public

    def test_covers_are_kept_and_only_from_apple(self):
        self.assertEqual(self.c.get("/api/music/art/77").status_code, 404)              # public, but no such track
        self.add_track("https://is1-ssl.mzstatic.com/x/{w}x{h}bb.jpg")
        calls = []

        class Image:
            status_code, content, headers = 200, b"jpeg-bytes", {"content-type": "image/jpeg"}
        original = music_api.requests.get
        self.addCleanup(setattr, music_api.requests, "get", original)
        music_api.requests.get = lambda url, **k: calls.append(url) or Image
        for _ in range(2):
            r = self.c.get("/api/music/art/77", params={"s": 160})
            self.assertEqual((r.status_code, r.content), (200, b"jpeg-bytes"))
        self.assertEqual(calls, ["https://is1-ssl.mzstatic.com/x/160x160bb.jpg"])      # once: then our own copy
        self.assertIn("private", r.headers["cache-control"])
        self.assertEqual(self.c.get("/api/music/art/77", params={"s": 7}).status_code, 400)

    def test_a_cover_address_elsewhere_is_never_fetched(self):
        self.login()
        self.add_track("https://evil.example/{w}x{h}.jpg")
        original = music_api.requests.get
        self.addCleanup(setattr, music_api.requests, "get", original)
        music_api.requests.get = lambda *a, **k: self.fail("fetched")
        self.assertEqual(self.c.get("/api/music/art/77").status_code, 404)

    def test_a_trips_soundtrack_is_signed_in_only(self):
        self.assertEqual(self.c.get("/api/music/trip/t1").status_code, 401)
        self.login()
        self.assertEqual(self.c.get("/api/music/trip/nope").status_code, 404)

    def test_the_rain_report_without_stations(self):
        self.login()
        self.assertFalse(self.c.get("/api/music/weather").json()["enough"])

    def test_the_analytics_answer(self):
        self.login()
        d = self.c.get("/api/music/analytics", params={"days": 30, "tz": "America/Chicago"}).json()
        self.assertEqual(d["totals"]["plays"], 0)
        self.assertFalse(d["state"]["connected"])

    def test_a_custom_period_and_one_that_isnt(self):
        self.login()
        d = self.c.get("/api/music/analytics", params={"start": "2026-01-01", "end": "2026-01-31", "tz": "UTC"}).json()
        self.assertEqual(d["period"], {"start": "2026-01-01", "end": "2026-01-31", "days": 31, "custom": True})
        for bad in ({"start": "2026-01-01"}, {"start": "2026-02-01", "end": "2026-01-01"}, {"start": "January", "end": "2026-01-01"}):
            r = self.c.get("/api/music/analytics", params=bad)
            self.assertEqual(r.status_code, 400, bad)
        for path in ("/api/music/weather", "/api/music/graph"):
            self.assertEqual(self.c.get(path, params={"start": "2026-01-01", "end": "2026-01-31"}).status_code, 200)
            self.assertEqual(self.c.get(path, params={"start": "2026-01-01"}).status_code, 400)

    def test_the_latest_and_the_graphs_state(self):
        self.assertEqual(self.c.get("/api/music/graph/state").status_code, 401)
        self.login()
        self.assertEqual(self.c.get("/api/music/latest").json()["plays"], [])
        self.assertEqual(set(self.c.get("/api/music/graph/state").json()), {"musicbrainz", "profiles"})


if __name__ == "__main__":
    unittest.main()
