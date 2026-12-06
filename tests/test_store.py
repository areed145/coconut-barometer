"""The store: schema upgrades, and keeping changes applied during a sync."""
import os
import tempfile
import unittest

from fakes import FakeFlickr
from coconut_barometer.store import SCHEMA_VERSION, SchemaTooNew, Store
from coconut_barometer.sync import sync


class SchemaTest(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "db.duckdb")

    def test_fresh_database_is_at_the_latest_version(self):
        store = Store(self.path)
        self.assertEqual(int(store.get_meta("schema_version")), SCHEMA_VERSION)
        tables = {r[0] for r in store.db.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='main'")}
        self.assertTrue({"photos", "queue", "decisions", "cameras", "faves", "flickr_groups"} <= tables)
        # No secondary indexes: a DuckDB one that falls out of step with its table makes deleting a row fatal.
        self.assertEqual(store.db.execute("SELECT index_name FROM duckdb_indexes()").fetchall(), [])

    def test_v6_database_gets_the_location_privacy_column(self):
        store = Store(self.path)
        store.db.execute("ALTER TABLE photos DROP COLUMN geo_public")
        store.set_meta("schema_version", 6)
        store.close()
        store = Store(self.path)
        cols = {r[0] for r in store.db.execute("SELECT column_name FROM information_schema.columns WHERE table_name='photos'")}
        self.assertIn("geo_public", cols)
        self.assertEqual(int(store.get_meta("schema_version")), SCHEMA_VERSION)

    def test_older_database_loses_its_secondary_indexes(self):
        store = Store(self.path)
        for sql in ("CREATE INDEX sessions_expiry ON sessions(expires_at)",
                    "CREATE INDEX memberships_photo ON memberships(photo_id)",
                    "CREATE INDEX group_photos_photo ON group_photos(photo_id)",
                    "CREATE INDEX photo_daily_day ON photo_daily(day)"):
            store.db.execute(sql)
        store.set_meta("schema_version", 7)
        store.close()
        store = Store(self.path)
        self.assertEqual(store.db.execute("SELECT index_name FROM duckdb_indexes()").fetchall(), [])

    def test_v9_queue_keeps_only_photos_in_review(self):
        store = Store(self.path)
        for pid, status in [("1", "applied"), ("2", "rejected"), ("3", "none"), ("4", "failed"), ("5", "pending"),
                            ("6", "new"), ("7", "applying")]:
            store.queue_put(pid, status, [])
        store.set_meta("schema_version", 9)
        store.close()
        store = Store(self.path)
        rows = dict(store.db.execute("SELECT status, COUNT(*) FROM queue GROUP BY status").fetchall())   # (no photos here)
        self.assertEqual(rows, {"pending": 3, "new": 1, "applying": 1})
        self.assertIsNone(store.queue_item("1"))
        self.assertEqual(store.queue_item("3")["status"], "pending")      # "nothing to change": still to decide

    def test_v10_add_tags_in_review_become_whole_tag_lists(self):
        store = Store(self.path)
        sync(FakeFlickr(), store, log=lambda *a: None)
        store.update_photo("1", tags="mine ramen")
        store.update_photo("2", tags="food")
        add = lambda pid, tags: {"action": "add_tags", "photo_id": pid, "new": tags, "source": "vision:tags"}
        title = {"action": "set_title", "photo_id": "1", "new": "Ramen", "old": ""}
        store.queue_put("1", "pending", [add("1", ["food", "ramen"]), title])
        store.queue_put("2", "pending", [add("2", ["food"])])                 # nothing new: gone
        store.queue_put("3", "applying", [add("3", ["x"])])                   # being applied: as it was
        store.set_meta("schema_version", 10)
        store.close()
        store = Store(self.path)
        tags, kept = store.queue_item("1")["changes"]
        self.assertEqual((tags["action"], tags["new"], tags["old"]), ("set_tags", ["mine", "ramen", "food"], "mine ramen"))
        self.assertEqual(kept["action"], "set_title")
        self.assertEqual(store.queue_item("2")["changes"], [])
        self.assertEqual(store.queue_item("3")["changes"][0]["action"], "add_tags")

    def test_refuses_a_database_from_a_newer_version(self):
        Store(self.path).set_meta("schema_version", SCHEMA_VERSION + 1)
        with self.assertRaises(SchemaTooNew):
            Store(self.path)


class ConcurrentWritersTest(unittest.TestCase):
    """DuckDB fails a second writer at once instead of waiting for the first (SQLite waited)."""

    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "db.duckdb")
        self.a = Store(self.path)

    def test_opening_another_connection_does_not_write(self):
        with self.a.db:                                   # a is busy rewriting the version row
            self.a.db.execute("UPDATE meta SET value = value WHERE key = 'schema_version'")
            Store(self.path).close()                      # a request thread opening its own connection meanwhile

    def test_a_single_statement_waits_its_turn_instead_of_failing(self):
        import threading
        import time
        self.a.set_meta("k", "1")
        held = threading.Event()

        def hold():
            with self.a.db:
                self.a.db.execute("UPDATE meta SET value = 'a' WHERE key = 'k'")
                held.set()
                time.sleep(0.4)
        t = threading.Thread(target=hold)
        t.start()
        held.wait(5)
        b = Store(self.path)
        b.set_meta("k", "b")                              # the same row, while a's transaction is open
        t.join()
        self.assertEqual(b.get_meta("k"), "b")


class MembershipsTest(unittest.TestCase):
    def test_rewriting_memberships_changes_only_what_differs(self):
        store = Store(os.path.join(tempfile.mkdtemp(), "db.duckdb"))
        members = lambda: {(r[0], r[1]) for r in store.db.execute("SELECT album_id, photo_id FROM memberships")}
        store.set_photo_albums("p1", ["a1", "a2"])
        store.set_photo_albums("p1", ["a2", "a3", "a3"])                # kept, added, removed; a repeat is fine
        store.replace_album_members("a2", ["p1", "p2"])
        self.assertEqual(members(), {("a2", "p1"), ("a3", "p1"), ("a2", "p2")})
        store.replace_library([], [], [("a2", "p2"), ("a9", "p9")])
        self.assertEqual(members(), {("a2", "p2"), ("a9", "p9")})


class FullSyncMemoryTest(unittest.TestCase):
    """#157: a full sync of new photos ran DuckDB out of memory (a statement per row: ~0.6 MiB each until commit)."""
    def photo(self, i, title="t"):
        return {"id": str(i), "title": title, "description": "d" * 300, "url_l": "u" * 80, "views": i}

    def test_new_photos_written_in_a_few_statements(self):
        store = Store(os.path.join(tempfile.mkdtemp(), "db.duckdb"))
        with store.db:
            store._write_photos([self.photo(i) for i in range(2000)])
            used = store.db.execute("SELECT sum(memory_usage_bytes) FROM duckdb_memory()").fetchone()[0]
        self.assertLess(used, 200 * 2**20)                    # a statement per row: ~1.2 GiB
        self.assertEqual(tuple(store.db.execute("SELECT count(*), sum(views) FROM photos").fetchone()), (2000, sum(range(2000))))

    def test_an_id_given_twice_keeps_its_last(self):
        store = Store(os.path.join(tempfile.mkdtemp(), "db.duckdb"))
        store.replace_library([self.photo(1, "old"), self.photo(2), self.photo(1, "new")], [{"id": "a1", "title": "A"}], [])
        store.upsert_photos([self.photo(2, "x"), self.photo(2, "y")])
        self.assertEqual([tuple(r) for r in store.db.execute("SELECT id, title FROM photos ORDER BY id")], [("1", "new"), ("2", "y")])


class DuckDBLimitsTest(unittest.TestCase):
    """DuckDB's memory and threads are capped (#207): left alone it took 80% of the container and kept it."""

    def test_the_defaults_and_the_environment(self):
        from coconut_barometer.store.db import duckdb_limits
        self.assertEqual(duckdb_limits({}), ("512MB", 1))
        self.assertEqual(duckdb_limits({"DUCKDB_MEMORY_LIMIT": "1GB", "DUCKDB_THREADS": "2"}), ("1GB", 2))
        self.assertEqual(duckdb_limits({"DUCKDB_MEMORY_LIMIT": "1GB'; DROP TABLE x; --", "DUCKDB_THREADS": "0"}), ("512MB", 1))

    def test_every_connection_has_them_and_says_what_it_holds(self):
        store = Store(os.path.join(tempfile.mkdtemp(), "t.duckdb"))
        self.addCleanup(store.close)
        limit, threads = store.db.execute("SELECT current_setting('memory_limit'), current_setting('threads')").fetchone()
        self.assertEqual((limit, threads), ("488.2 MiB", 1))       # DuckDB shows 512 MB in MiB
        self.assertRegex(store.memory_use(), r"^\d[\d,]* MB in memory of its 488.2 MiB limit, \d[\d,]* MB in temporary files$")


class OneProcessTest(unittest.TestCase):
    def test_a_second_process_gets_a_clear_message_not_a_stack_trace(self):
        import subprocess
        import sys
        path = os.path.join(tempfile.mkdtemp(), "db.duckdb")
        store = Store(path)                                   # this process holds the file
        out = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); from coconut_barometer.store import Store; Store(%r)"
                              % (os.path.join(os.path.dirname(__file__), ".."), path)], capture_output=True, text=True)
        store.close()
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("open in another process", out.stderr)
        self.assertNotIn("Traceback", out.stderr)


class SyncKeepsChangesTest(unittest.TestCase):
    def test_album_and_tag_added_mid_sync_survive(self):
        store = Store(os.path.join(tempfile.mkdtemp(), "db.duckdb"))
        fl = FakeFlickr()
        sync(fl, store, log=lambda *a: None)
        real_call = fl.call

        def call(method, **p):   # the review tool applies while the sync's pages are in flight
            out = real_call(method, **p)
            if method == "flickr.people.getPhotos" and int(p.get("page", 1)) == 1:
                store.record("1", "add_to_album", "Food", "applied")    # photo 1 wasn't in Food before
                store.record("1", "add_tag", "midsync", "applied")
            return out
        fl.call = call
        sync(fl, store, log=lambda *a: None)
        self.assertIn("102", store.memberships().get("1", set()))
        self.assertIn("midsync", store.photo("1")["tags"].split())


class SlowQueryTest(unittest.TestCase):
    """A statement over SLOW_SECONDS is logged, and one still running can be listed (for the log at shutdown)."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "t.duckdb"))

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_slow_statement_is_logged(self):
        from unittest import mock
        from coconut_barometer.store import db
        with mock.patch.object(db, "SLOW_SECONDS", 0.0), self.assertLogs("coconut_barometer.store.db", "WARNING") as logs:
            self.store.db.execute("SELECT 42").fetchone()
        self.assertIn("slow query", logs.output[0])
        self.assertIn("SELECT 42", logs.output[0])

    def test_fast_statement_is_not_logged(self):
        from coconut_barometer.store import db
        with self.assertNoLogs("coconut_barometer.store.db", "WARNING"):
            self.store.db.execute("SELECT 1").fetchone()
        self.assertEqual(db.running(), [])

    def test_running_lists_a_statement_in_progress(self):
        from coconut_barometer.store import db
        seen = []
        db._timed("SELECT   pretend\n  slow", lambda: seen.append(db.running()))
        self.assertEqual([sql for _, sql in seen[0]], ["SELECT pretend slow"])
        self.assertEqual(db.running(), [])

    def test_watchdog_reports_a_long_transaction_once(self):
        """A transaction holding the write lock past the limit is logged once, with where it was opened; then over."""
        import time
        from coconut_barometer.store import db
        dog = db.Watchdog(after=5.0)
        with self.store.db:
            with self.assertLogs("coconut_barometer.store.db", "WARNING") as logs:
                self.assertTrue(dog.check(now=time.monotonic() + 10))
                self.assertTrue(dog.check(now=time.monotonic() + 11))      # same stall: not again
            self.assertEqual(len(logs.output), 1)
            self.assertIn("transaction holding the write lock", logs.output[0])
        with self.assertLogs("coconut_barometer.store.db", "WARNING") as logs:
            self.assertFalse(dog.check())
        self.assertIn("database stall over", logs.output[0])
        self.assertEqual(db.stalled(0.0)["transactions"], [])

    def test_watchdog_quiet_when_nothing_is_slow(self):
        from coconut_barometer.store import db
        with self.assertNoLogs("coconut_barometer.store.db", "WARNING"):
            self.assertFalse(db.Watchdog(after=5.0).check())

    def test_cpu_report_names_busy_threads(self):
        """The first call sets the baseline; the next says how much CPU each thread used since, by name."""
        import time
        from coconut_barometer.store import db
        dog = db.Watchdog()
        if not dog.thread_cpu():
            self.skipTest("no /proc here")
        self.assertIsNone(dog.cpu_report(now=100.0))
        end = time.process_time() + 1.2
        while time.process_time() < end:          # burn a little CPU on this thread
            pass
        line = dog.cpu_report(now=160.0)
        self.assertIn("CPU over the last 1 min", line)
        self.assertIn("MainThread", line)


if __name__ == "__main__":
    unittest.main()
