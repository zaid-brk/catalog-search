from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import search

FIXTURE = search.ROOT / "build/personal-fixture"
QUESTION = "How does a filesystem handle files that are too big?"


class OfflineSearch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "lecture sample.pdf"
        self.index = self.root / "private"

    def cli(self, *args, error=None):
        result = subprocess.run([sys.executable, search.__file__, *args],
                                capture_output=True, text=True)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertNotIn("indirect block", result.stderr + result.stdout)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_blank_selection_never_defaults_to_working_directory(self):
        for empty in ["", "  "]:
            self.cli("index", empty, self.index, error="explicit source path")
            self.cli("index", self.source, self.index, "--also", empty, error="explicit source path")
            self.cli("search", self.index, QUESTION, "--folder", empty, error="explicit source path")
            with self.assertRaisesRegex(ValueError, "explicit source path"):
                list(search.sources.selected([self.root, empty]))
        self.assertFalse(self.index.exists())

    def test_saved_index(self):
        subprocess.run([FIXTURE, self.source], check=True)
        status = self.cli("index", self.source, self.index)
        self.assertNotIn("indirect block", status)
        output = self.cli("search", self.index, QUESTION)
        self.assertIn("lecture sample.pdf, page 27", output)
        self.assertIn("An indirect block contains pointers to other disk blocks,", output)
        with search.read_index(self.index) as (meta, worker):
            self.assertEqual(worker.request({"info": True})["products"], 28)
        pages = search.extract(self.source)
        for row in meta["passages"].values():
            self.assertEqual(row["text"], pages[row["page"] - 1][row["start"]:row["end"]])
        self.cli("open", self.index, "29", error="No indexed passage")
        self.cli("--model", self.root / "missing", "search", self.index, QUESTION,
                 error="Missing local MiniLM")
        model = self.root / "model"
        model.mkdir()
        for path in search.DEFAULT_MODEL.iterdir():
            (model / path.name).symlink_to(path)
        (model / "extra.json").write_text("{}")
        self.cli("--model", model, "search", self.index, QUESTION, error="Model mismatch")
        sidecar = self.index / search.store.state(self.index)["version"] / "passages.json"
        data = sidecar.read_bytes()
        sidecar.write_bytes(data + b" ")
        self.cli("search", self.index, QUESTION, error="metadata do not match")
        sidecar.write_bytes(data)
        self.source.write_bytes(b"changed")
        self.cli("search", self.index, QUESTION, error="PDF changed")

    def test_unreadable_pages(self):
        for kind in ("blank", "scan", "protected"):
            with self.subTest(kind=kind):
                source = self.root / f"{kind}.pdf"
                subprocess.run([FIXTURE, source, kind], check=True)
                error = "Protected PDF" if kind == "protected" else "No text extracted"
                self.cli("index", source, self.index, error=error)
                self.assertFalse(self.index.exists())

    def test_long_page(self):
        model = search.DEFAULT_MODEL
        encoder = search.load_encoder(model, search.configuration(model))
        tokenizer = encoder.model.tokenizer
        text = "Operating systems, café, directories and permissions. " * 130
        chunks = list(search.passages(text, tokenizer, 256))
        self.assertGreater(len(chunks), 1)
        self.assertEqual(chunks[0][0], 0)
        self.assertEqual(chunks[-1][1], len(text.rstrip()))
        for i, (start, end, quote) in enumerate(chunks):
            self.assertEqual(text[start:end], quote)
            self.assertLessEqual(len(tokenizer(quote)["input_ids"]), 256)
            if i:
                self.assertLess(start, chunks[i - 1][1])
                self.assertGreater(end, chunks[i - 1][1])


if __name__ == "__main__":
    unittest.main()
