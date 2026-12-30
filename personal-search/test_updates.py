"""Use real synthetic files and the local model. No network, test fixtures or daemon required."""
import os
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import numpy as np

import search
import snapshots as store


class Updates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = search.DEFAULT_MODEL
        cls.encoder = search.load_encoder(cls.model, search.configuration(cls.model))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.index = self.root / "index"
        self.folder = self.root / "reports"
        self.extra = self.root / "archive"
        self.folder.mkdir()
        self.extra.mkdir()
        self.file = self.folder / "deadline.txt"
        self.file.write_text("Due Monday")
        (self.extra / "backup.md").write_text("Permanent reference")
        with patch.object(search, "load_encoder", return_value=self.encoder):
            search.build(self.folder, self.index, self.model, [self.extra])

    def refresh(self):
        return store.refresh(self.index, search.collect, lambda: self.encoder)

    def hits(self, text):
        with search.Session(self.index) as session:
            return session.search(text, mode="keyword")[1]

    def cli(self, *args):
        return [sys.executable, search.__file__, args[0], self.index, *args[1:]]

    def test_first_folder_messages(self):
        """The app shows these as they are, so each says what to do next."""
        def first(folder, *more):
            result = subprocess.run([sys.executable, search.__file__, "index", folder, self.root / "new", *more],
                                    capture_output=True, text=True, env={**os.environ, "CATALOG_PROGRESS": "1"})
            return result.returncode, result.stdout, result.stderr

        empty = self.root / "empty"
        empty.mkdir()
        (empty / "grades.xlsx").write_bytes(b"x")
        code, _, errors = first(empty)
        self.assertEqual(code, 1)
        self.assertIn("Nothing to search in empty. Supported files are PDF", errors)
        self.assertIn("Ignored 1 file of an unsupported type.", errors)

        empty.chmod(0)
        self.addCleanup(empty.chmod, 0o700)
        code, _, errors = first(empty)
        self.assertEqual(code, 1)
        self.assertIn("No permission to read empty.", errors)
        self.assertNotIn("Errno", errors)
        blank = self.root / "blank"
        blank.mkdir()
        self.assertIn("No permission to read empty. Allow", first(empty, "--also", blank)[2])

        code, output, _ = first(self.folder)
        self.assertEqual(code, 0)
        self.assertIn("Progress read 1 1\n", output)
        self.assertIn("Progress prepare 1 1\n", output)

    def test_reuse_and_stale_location(self):
        note = self.folder / "new.md"
        note.write_text("Midterm location")
        self.assertEqual(self.refresh(), 1)
        old = self.hits("Monday")[0]
        self.file.write_text("Due Friday")
        self.assertFalse(self.hits("Monday"))
        self.assertTrue(self.hits("Permanent"))
        with patch.object(self.encoder, "encode", wraps=self.encoder.encode) as encode:
            self.assertEqual(self.refresh(), 1)
            encode.assert_called_once_with(["Due Friday"])
        self.assertEqual(self.hits("Due")[0]["text"], "Due Friday")
        result = subprocess.run(self.cli("open", search.token_for(old["id"])), capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        renamed = self.folder / "renamed.txt"
        self.file.rename(renamed)
        self.assertEqual(self.refresh(), 0)
        self.assertEqual(len(self.hits("Friday")), 1)
        doc = store.load(self.index, store.state(self.index))["documents"][self.hits("Friday")[0]["document"]]
        self.assertEqual((doc["path"], doc["name"]), (str(renamed), "reports/renamed.txt"))
        renamed.unlink()
        self.assertFalse(self.hits("Friday"))
        self.assertEqual(self.refresh(), 0)
        self.assertIsNone(self.refresh())

    def test_revocation_during_query_and_rebuild(self):
        control = store.state(self.index)
        old = store.load(self.index, control)
        removed_vector = store.reuse(self.index / control["version"], old)["Due Monday"].copy()
        with search.Session(self.index, encoder=self.encoder) as session:
            # Revoke after the reader has loaded the snapshot but before its answer.
            original = self.encoder.query

            def revoke(text):
                search.update(self.index, self.model, "remove", self.folder)
                return original(text)

            with patch.object(self.encoder, "query", side_effect=revoke):
                hits = session.search("Monday")[1]
                self.assertTrue(hits and all(row["text"] == "Permanent reference" for row in hits))
        self.assertFalse(self.hits("Monday"))
        self.assertTrue(self.file.is_file())
        self.assertTrue(self.hits("Permanent"))
        current = store.state(self.index)
        self.assertEqual(list(self.index.glob("snapshot-*")), [self.index / current["version"]])
        new = store.load(self.index, current)
        self.assertNotIn("Monday", str(new))
        self.assertFalse(any(np.array_equal(removed_vector, v)
                             for v in store.reuse(self.index / current["version"], new).values()))
        self.assertIsNone(self.refresh())
        self.assertNotIn(b"Monday", subprocess.check_output(self.cli("search", "Monday", "--mode", "keyword")))
        (self.extra / "pending.txt").write_text("Pending change")
        write = store.write_generation

        def interrupt(*args):
            result = write(*args)
            store.control(self.index, "remove", self.extra)
            return result

        with patch.object(store, "write_generation", side_effect=interrupt):
            self.assertIsNone(self.refresh())
        self.assertFalse(self.hits("Permanent"))
        subprocess.run(self.cli("retry"), check=True)
        self.assertFalse(self.hits("Pending"))
        self.assertEqual(store.state(self.index)["roots"], [])
        self.assertFalse(list(self.index.rglob("*.csidx")))

    def test_filesystem_aliases(self):
        alias = self.root / "REPORTS"
        if not alias.exists() or not alias.samefile(self.folder):
            self.skipTest("Case-sensitive filesystem")
        for paths in ([self.folder, alias], [alias, self.file], [self.file, alias]):
            with self.assertRaisesRegex(ValueError, "non-overlapping"):
                store.roots_for(paths, self.index)
        with self.assertRaisesRegex(ValueError, "outside selected"):
            store.roots_for([self.folder], alias / "private" / "index")
        search.update(self.index, self.model, "remove", alias)
        self.assertFalse(self.hits("Monday"))
        self.assertTrue(self.hits("Permanent"))

    def test_cleanup_preserves_unmanaged_files(self):
        folder = self.index / store.state(self.index)["version"]
        extra = folder / ".DS_Store"
        extra.write_bytes(b"synthetic")
        self.file.write_text("Due Sunday")
        self.assertEqual(self.refresh(), 1)
        self.assertIsNone(self.refresh())
        search.update(self.index, self.model, "remove", self.folder)
        self.assertEqual(list(folder.iterdir()), [extra])
        self.assertFalse(self.hits("Sunday"))

    def test_file_grant_does_not_expand(self):
        index = self.root / "one"
        with patch.object(search, "load_encoder", return_value=self.encoder):
            search.build(self.file, index, self.model)
        self.file.unlink()
        self.file.mkdir()
        (self.file / "private.txt").write_text("Unselected")
        search.update(index, self.model, "retry")
        self.assertFalse(store.load(index, store.state(index))["passages"])

    def test_crash_restart_pause_retry(self):
        self.file.write_text("Due Wednesday")
        old = store.state(self.index)
        code = """
import os, sys
from pathlib import Path
import search, snapshots
snapshots.save = lambda *args: os._exit(73)
search.update(Path(sys.argv[1]), search.DEFAULT_MODEL, 'retry')
"""
        crash = subprocess.run([sys.executable, "-c", code, self.index],
                               cwd=Path(search.__file__).parent)
        self.assertEqual(crash.returncode, 73)
        self.assertEqual(store.state(self.index), old)
        self.assertFalse(self.hits("Monday"))
        self.assertTrue(self.hits("Permanent"))
        process = subprocess.Popen(self.cli("watch", "--interval", "1"))
        try:
            self.wait_for("Wednesday")
            self.assertEqual(len(list(self.index.glob("snapshot-*"))), 1)
            subprocess.run(self.cli("pause"), check=True)
            self.file.write_text("Due Thursday")
            time.sleep(1.5)
            self.assertFalse(self.hits("Wednesday"))
            self.assertFalse(self.hits("Thursday"))
            subprocess.run(self.cli("retry"), check=True)
            self.assertTrue(self.hits("Thursday"))
            self.assertTrue(store.state(self.index)["paused"])
            subprocess.run(self.cli("resume"), check=True)
            self.file.write_text("Due Tuesday")
            self.wait_for("Tuesday")
        finally:
            process.terminate()
            process.wait(timeout=10)

    def wait_for(self, word):
        end = time.monotonic() + 45
        while time.monotonic() < end:
            if self.hits(word):
                return
            time.sleep(.2)
        self.fail(f"Timed out waiting for {word}")

    def test_concurrent_reads(self):
        added = self.folder / "large.txt"
        added.write_text("\n\n".join(f"Project {n} engineering log on indexing. " * 12 for n in range(256)))
        start = time.perf_counter()
        process = subprocess.Popen(self.cli("retry"))
        times = []
        while process.poll() is None and time.perf_counter() - start < 60:
            begin = time.perf_counter()
            hits = self.hits("Permanent")
            times.append(1000 * (time.perf_counter() - begin))
            self.assertEqual(hits[0]["text"], "Permanent reference")
            time.sleep(.02)
        self.assertEqual(process.wait(timeout=10), 0)
        elapsed = time.perf_counter() - start
        self.assertTrue(self.hits("engineering"))
        times.sort()
        self.assertGreater(len(times), 1)
        print("Update seconds, reads, median and p95 ms, peak child MiB:",
              round(elapsed, 3), len(times), round(times[len(times)//2], 2),
              round(times[int(.95*len(times))], 2),
              round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 2**20, 1))


if __name__ == "__main__":
    unittest.main()
