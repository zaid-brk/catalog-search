"""Search checks on synthetic files with the local model."""
from datetime import date, datetime
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np

import chunks
import discover
import lexical
import search

FIXTURE = search.ROOT / "build/personal-fixture"
QUESTION = "How does a filesystem handle files that are too big?"
SLIDE = '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" ' \
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree>{}</p:spTree></p:cSld></p:sld>'
RELATIONS = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{}</Relationships>'


def deck(path, slides):
    """Write a small PowerPoint file. Slide files are numbered backwards on purpose."""
    office = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    files = [f"slide{len(slides) - i}.xml" for i in range(len(slides))]
    with ZipFile(path, "w") as archive:
        archive.writestr("ppt/presentation.xml",
                         '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                         f'xmlns:r="{office}"><p:sldIdLst>' + "".join(
                             f'<p:sldId id="{256 + i}" r:id="r{i}"/>' for i in range(len(slides)))
                         + "</p:sldIdLst></p:presentation>")
        archive.writestr("ppt/_rels/presentation.xml.rels", RELATIONS.format("".join(
            f'<Relationship Id="r{i}" Type="{office}/slide" Target="slides/{name}"/>' for i, name in enumerate(files))))
        for name, text in zip(files, slides):
            shapes = "".join(f"<p:sp><p:txBody><a:p><a:r><a:t>{line}</a:t></a:r></a:p></p:txBody></p:sp>"
                             for line in text.split("\n"))
            archive.writestr("ppt/slides/" + name, SLIDE.format(shapes))


class Search(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.encoder = search.load_encoder(search.DEFAULT_MODEL, search.configuration(search.DEFAULT_MODEL))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / "school"
        self.folder.mkdir()
        self.index = self.root / "private"

    def write(self, name, text, day=None):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        if day:
            stamp = datetime(*day, 12).timestamp()
            os.utime(path, (stamp, stamp))
        return path

    def session(self):
        if not self.index.exists():
            with patch.object(search, "load_encoder", return_value=self.encoder):
                search.build(self.folder, self.index, search.DEFAULT_MODEL)
        session = search.Session(self.index, encoder=self.encoder)
        self.addCleanup(session.close)
        return session

    def names(self, session, text, **options):
        return [Path(item["info"]["path"]).name for item in session.find(text, **options)[1]]

    def cli(self, *args, error=None):
        result = subprocess.run([sys.executable, search.__file__, *args], capture_output=True, text=True)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertNotIn("indirect block", result.stderr + result.stdout)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout


class Files(Search):
    def test_blank_selection_never_defaults_to_working_directory(self):
        for empty in ["", "  "]:
            self.cli("index", empty, self.index, error="explicit source path")
            self.cli("index", self.folder, self.index, "--also", empty, error="explicit source path")
            self.cli("search", self.index, QUESTION, "--folder", empty, error="explicit source path")
            with self.assertRaisesRegex(ValueError, "explicit source path"):
                list(search.sources.selected([self.root, empty]))
        self.assertFalse(self.index.exists())

    def test_saved_index(self):
        source = self.folder / "lecture sample.pdf"
        subprocess.run([FIXTURE, source], check=True)
        self.assertNotIn("indirect block", self.cli("index", source, self.index))
        output = self.cli("search", self.index, QUESTION)
        self.assertIn("1. lecture sample.pdf, page 27", output)
        self.assertIn("An indirect block contains pointers to other disk blocks,", output)
        self.assertIn("lecture sample.pdf", self.cli("find", self.index, QUESTION))
        session = self.session()
        self.assertEqual(session.worker.request({"info": True})["products"], 28)
        pages = [part.text for part in search.sources.sections(source)]
        for row in session.meta["passages"].values():
            self.assertEqual(row["text"], pages[row["section"]][row["start"]:row["end"]])
        self.cli("open", self.index, "hit-29", error="changed or was removed")
        self.cli("--model", self.root / "missing", "search", self.index, QUESTION, error="Missing local MiniLM")
        self.cli("--model", self.root / "missing", "search", self.index, "indirect", "--mode", "keyword")
        model = self.root / "model"
        (model / "1_Pooling").mkdir(parents=True)
        for name in search.models.FILES:
            (model / name).write_bytes((search.DEFAULT_MODEL / name).read_bytes())
        (model / "config.json").write_text((model / "config.json").read_text() + " ")
        self.cli("--model", model, "search", self.index, QUESTION, error="Model mismatch")
        base = self.index / search.store.state(self.index)["version"]
        for name, message in [("passages.json", "metadata do not match"), ("keywords.npz", "does not match")]:
            data = (base / name).read_bytes()
            (base / name).write_bytes(data + b" ")
            self.cli("search", self.index, QUESTION, error=message)
            (base / name).write_bytes(data)
        source.write_bytes(b"changed")
        self.assertIn("No matches", self.cli("search", self.index, QUESTION))
        control = json.loads((self.index / "state.json").read_text())
        del control["format"]
        (self.index / "state.json").write_text(json.dumps(control))
        self.cli("search", self.index, QUESTION, error="Build a new index")

    def test_unreadable_pages(self):
        for kind in ("blank", "scan", "protected"):
            with self.subTest(kind=kind):
                source = self.root / f"{kind}.pdf"
                subprocess.run([FIXTURE, source, kind], check=True)
                error = "Protected PDF" if kind == "protected" else "No text extracted"
                self.cli("index", source, self.index, error=error)
                self.assertFalse(self.index.exists())

    def test_passages_cover_long_text(self):
        text = "Operating systems, café, directories and permissions. " * 130
        found = list(chunks.windows(text, self.encoder.offsets(text)))
        self.assertGreater(len(found), 1)
        self.assertEqual(found[0][0], 0)
        self.assertEqual(found[-1][1], len(text.rstrip()))
        for i, (start, end) in enumerate(found):
            # Leave room for headings inside the model's 256 token limit.
            self.assertLessEqual(len(self.encoder.offsets(text[start:end])) + chunks.CONTEXT + 3, 256)
            if i:
                self.assertLess(start, found[i - 1][1])
                self.assertGreater(end, found[i - 1][1])

    def test_formats_and_ignored_folders(self):
        deck(self.folder / "L09.pptx", ["Mars rover landing", "Parachutes slow the descent\nRetrorockets fire last"])
        self.write("page.html", "<html><head><title>Volcano guide</title><script>hiddenword()</script></head>"
                                "<body><h2>Magma</h2><p>Magma is molten rock.</p></body></html>")
        self.write("open.html", "<html><head><title>Ferry</title><meta charset=utf-8><body><p>The ferry leaves early.</p>")
        self.write("damaged.html", "<p>Before</p><![foo bar]>")
        self.write("node_modules/pkg/README.md", "Parachutes hiddenword")
        self.write(".secret/notes.md", "Parachutes hiddenword")
        self.write("app/package.json", "{}")
        self.write("app/dist/out.txt", "Parachutes hiddenword")
        self.write("dist/essay.txt", "A folder called dist outside a project is kept.")
        session = self.session()
        # Newer Python versions can read damaged.html, older ones skip it.
        self.assertEqual({Path(d["path"]).name for d in session.meta["documents"].values()} - {"damaged.html"},
                         {"L09.pptx", "page.html", "essay.txt", "open.html"})
        self.assertNotIn("hiddenword", json.dumps(session.meta["passages"]))
        hit = session.search("retrorockets")[1][0]
        self.assertEqual(hit["location"], "slide 2")
        self.assertIn("leaves early", session.search("ferry leaves")[1][0]["text"])
        hit = session.search("molten rock")[1][0]
        self.assertIn("Magma", hit["context"] + hit["text"])


class Discovery(Search):
    def setUp(self):
        super().setUp()
        self.write("CHEM-101/scan0042.md", "# Titration lab\n\nWe measured acid concentration with phenolphthalein "
                                           "indicator and a burette.", (2026, 9, 14))
        self.write("CHEM-101/L12.txt", "Covalent bonds share electrons between atoms. Ionic bonds transfer them.",
                   (2026, 10, 20))
        self.write("Travel/packing.txt", "Bring a rain jacket, hiking boots and a tent.", (2026, 6, 2))
        self.write("Travel/budget-notes.txt", "Flights cost 420 dollars. ERR_CARD_LIMIT appeared at checkout.",
                   (2026, 11, 5))
        self.write("Cooking/bread.md", "# Sourdough\n\nFeed the starter twice, then proof the dough overnight.",
                   (2026, 11, 7))

    def test_vague_descriptions(self):
        session = self.session()
        for text, name in [
                ("Where is that file about measuring how strong an acid is?", "scan0042.md"),
                ("the titraton phenolphtalein thing", "scan0042.md"),
                ("chemistry lecture about electrons being shared", "L12.txt"),
                ("CHEM 101 L12", "L12.txt"),
                ("budget notes", "budget-notes.txt"),
                ("ERR_CARD_LIMIT", "budget-notes.txt"),
                ("camping gear list", "packing.txt"),
                ("the thing about baking from November", "bread.md")]:
            self.assertEqual(self.names(session, text)[0], name, text)
        query, _ = session.find("titraton lab")
        self.assertEqual(query.corrected, {"titraton": "titration"})

    def test_filters_and_modes(self):
        session = self.session()
        travel = self.folder / "Travel"
        for mode in search.MODES:
            self.assertEqual(set(self.names(session, "flights cost", mode=mode, folder=travel, since=date(2026, 11, 1))),
                             {"budget-notes.txt"})
            self.assertEqual(self.names(session, "flights", mode=mode, folder=self.root / "elsewhere"), [])
        self.assertEqual(self.names(session, "zzqqy", mode="keyword"), [])
        for strategy in ("exact", "ivf"):
            self.assertEqual(self.names(session, "acid concentration", strategy=strategy)[0], "scan0042.md")

    def test_copies_are_one_result(self):
        text = " ".join(f"Rule {n} covers topic {n * 7} in the shared house agreement." for n in range(40))
        self.write("a/house.txt", text)
        self.write("b/house copy.txt", text)
        self.write("c/house-v2.md", text + " A final rule was added later.")
        found = self.session().find("house copy")[1]
        self.assertEqual(sum("house" in Path(f["info"]["path"]).name for f in found), 1)
        self.assertEqual(sorted(copy["exact"] for copy in found[0]["copies"]), [False, True])

    def test_repeated_passages_keep_disagreements(self):
        self.write("a.txt", "The robotics showcase starts at 7 PM.")
        self.write("b.md", "The robotics showcase starts at 7 PM.")
        self.write("c.md", "The robotics showcase starts at 8 PM.")
        hits = [row["text"] for row in self.session().search("robotics showcase starts")[1]]
        self.assertEqual(sorted(hits[:2]), ["The robotics showcase starts at 7 PM.", "The robotics showcase starts at 8 PM."])
        self.assertEqual(sum("robotics" in text for text in hits), 2)

    def test_session_follows_changes(self):
        session = self.session()
        self.assertEqual(self.names(session, "sourdough starter")[0], "bread.md")
        self.write("Cooking/bread.md", "Moved elsewhere")
        self.assertNotIn("bread.md", self.names(session, "sourdough starter"))
        search.store.refresh(self.index, search.collect, lambda: self.encoder)
        self.assertEqual(self.names(session, "moved elsewhere")[0], "bread.md")
        with patch.object(self.encoder, "query", side_effect=lambda text: (
                search.update(self.index, search.DEFAULT_MODEL, "remove", self.folder), np.zeros(384))[1] + 1):
            self.assertEqual(session.find("rain jacket")[1], [])
        self.assertEqual(session.find("rain jacket")[1], [])

    def test_interrupted_query_cannot_leak_into_the_next(self):
        session = self.session()
        before = session.find("rain jacket")[1][0]["score"]
        with patch.object(session.worker, "request", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            session.find("sourdough")
        self.assertIsNone(session.worker)
        self.assertEqual(session.find("rain jacket")[1][0]["score"], before)

    def test_session_survives_a_dead_worker(self):
        session = self.session()
        before = session.find("rain jacket")[1][0]["score"]
        for sent in (signal.SIGTERM, signal.SIGKILL):
            session.worker.process.send_signal(sent)
            session.worker.process.wait()
            self.assertEqual(session.find("rain jacket")[1][0]["score"], before)
        session.worker.process.kill()
        session.close()

    def test_edit_that_keeps_size_and_date_is_noticed(self):
        session = self.session()
        path = self.folder / "Travel/packing.txt"
        before = path.stat()
        self.assertEqual(self.names(session, "rain jacket")[0], "packing.txt")
        path.write_text(path.read_text().replace("rain", "snow"))
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual(path.stat().st_size, before.st_size)
        self.assertNotIn("packing.txt", self.names(session, "rain jacket"))

    def test_named_kind_beats_repeated_words(self):
        """A study guide repeats the words of the search. The lecture mentions them once."""
        deck(self.folder / "L07.pptx", ["Zombie processes",
                                       "Zombie prevention\nThe parent calls wait to reap each child process. The kernel finishes the cleanup."])
        self.write("Study guide.md", "Process cleanup\n\n_exit ends the process without normal cleanup such as flushing buffers.")
        session = self.session()
        self.assertEqual(self.names(session, "the lecture about process cleanup")[0], "L07.pptx")
        self.assertEqual(self.names(session, "process cleanup")[0], "Study guide.md")

    def test_named_kind_does_not_lift_unrelated_files(self):
        """Here "lecture" is the subject. Decks about something else must not bury the syllabus."""
        self.write("Syllabus.md", "Attendance is expected. Missing more than two class meetings lowers your grade by a letter.")
        for i, (title, text) in enumerate([("Deadlock", "Four conditions must hold at once."), ("Paging", "Page tables map addresses."),
                                           ("Scheduling", "Round robin gives each job a time slice."),
                                           ("Sockets", "A server listens and accepts connections.")], 1):
            deck(self.folder / f"L0{i}.pptx", [title, f"{title}\n{text}"])
        self.assertEqual(self.names(self.session(), "penalty for skipping lecture")[0], "Syllabus.md")

    def test_sliding_does_not_ask_for_slides(self):
        """Both words have the same stem."""
        self.write("Transport.md", "The TCP sliding window limits how much unacknowledged data is in flight.")
        deck(self.folder / "Budget talk.pptx", ["Budget", "Club budget\nSnacks cost forty dollars."])
        session = self.session()
        self.assertEqual(self.names(session, "sliding", mode="keyword"), ["Transport.md"])
        self.assertEqual(self.names(session, "slides", mode="keyword")[0], "Budget talk.pptx")
        self.assertEqual(self.names(session, "how does the sliding window work")[0], "Transport.md")


class Parsing(unittest.TestCase):
    def test_dates(self):
        today = date(2026, 12, 26)
        for text, expected in [
                ("notes from early November", (date(2026, 11, 1), date(2026, 11, 11))),
                ("that January thing", (date(2026, 1, 1), date(2026, 1, 31))),
                ("saved on Oct 5 2025", (date(2025, 10, 5), date(2025, 10, 5))),
                ("report from last month", (date(2026, 11, 1), date(2026, 11, 30))),
                ("files I may need for the march", None)]:
            found = discover.period(text, today)
            self.assertEqual(found and found[:2], expected, text)
        self.assertEqual(discover.period("in january", date(2026, 3, 1))[0].year, 2026)
        self.assertEqual(discover.period("in november", date(2026, 3, 1))[0].year, 2025)

    def test_intent(self):
        for text in ["Where were those slides about zombies?", "find my lab report", "L31", "which document covers paging",
                     "history essay draft", "I'm looking for the syllabus"]:
            self.assertEqual(discover.intent(text), "find", text)
        for text in ["When is the essay due?", "compare threads and processes", "How do I submit lab 4?",
                     "summarize the syllabus"]:
            self.assertEqual(discover.intent(text), "ask", text)

    def test_identifiers(self):
        self.assertLessEqual({"introprobability", "probability", "106", "l31"} - {"probability"},
                             set(lexical.tokens("introProbability 106_L31")))


del Search

if __name__ == "__main__":
    unittest.main()
