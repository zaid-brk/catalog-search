"""The interface the Mac app uses, on synthetic files and a real process."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import search
import serve

PROGRAM = [sys.executable, search.__file__]


class Serve(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder, self.index = self.root / "school", self.root / "private"
        self.folder.mkdir()
        (self.folder / "zebra.txt").write_text("The zebra project deadline is June 3. Dana Reyes leads the zebra project.")
        (self.folder / "garden.txt").write_text("The garden club meets on Friday at noon.")
        self.run_tool("index", self.folder, self.index)
        # Shells start background jobs with SIGINT ignored. Children must not inherit that.
        old = signal.signal(signal.SIGINT, signal.default_int_handler)
        self.addCleanup(signal.signal, signal.SIGINT, old)
        self.process = subprocess.Popen([*PROGRAM, "serve", self.index], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(self.stop)
        self.assertEqual(json.loads(self.process.stdout.readline())["kind"], "status")
        self.number = 0

    def run_tool(self, *args):
        subprocess.run([*PROGRAM, *args], check=True, capture_output=True)

    def stop(self):
        self.process.stdin.close()
        self.assertEqual(self.process.wait(10), 0)
        self.process.stdout.close()

    def send(self, action, text=""):
        self.number += 1
        self.process.stdin.write(json.dumps(dict(id=self.number, do=action, text=text)) + "\n")
        self.process.stdin.flush()

    def receive(self):
        reply = json.loads(self.process.stdout.readline())
        self.assertEqual(reply["id"], self.number)
        return reply

    def request(self, action, text=""):
        self.send(action, text)
        return self.receive()

    def test_find_and_bad_requests(self):
        found = self.request("find", "zebre deadline")
        first = found["documents"][0]
        self.assertEqual((first["name"], first["type"], first["location"]), ("zebra.txt", "txt", "line 1"))
        self.assertIn(["deadline", True], first["text"])
        self.assertEqual(self.request("open", first["target"]),
                         dict(kind="open", path=str(self.folder / "zebra.txt"), page=None, id=self.number))
        self.assertEqual("".join(part for part, _ in first["text"]), (self.folder / "zebra.txt").read_text())
        self.assertEqual(self.request("dance")["message"], "Unknown request.")
        self.assertEqual(self.request("open", "hit-none")["kind"], "error")
        self.process.stdin.write("not json\n[]\n")
        self.process.stdin.flush()
        for _ in range(2):
            self.assertEqual(json.loads(self.process.stdout.readline())["kind"], "error")
        self.assertEqual(self.request("find", "garden")["documents"][0]["name"], "garden.txt")

    def test_unrelated_searches_say_so(self):
        self.assertTrue(self.request("find", "zebra project deadline")["close"])
        for text in ["garden.txt", "today", "files from today", "that thing I saved today", "notes from this month",
                     "all files from this month", "this month's files"]:
            self.assertTrue(self.request("find", text)["close"], text)
        for text in ["fortnite from today", "files from january 2020", "web pages"]:
            self.assertFalse(self.request("find", text)["close"], text)
        self.assertEqual(self.request("find", "gardez club")["corrected"], {"gardez": "garden"})
        (self.folder / "Lecture notes.txt").write_text("Photosynthesis turns light into sugar.")
        self.run_tool("update", self.index)
        self.assertTrue(self.request("find", "lecture notes")["close"])
        self.assertTrue(self.request("find", "lecture notes from today")["close"])
        found = self.request("find", "fortnite tournament")
        self.assertFalse(found["close"])
        self.assertTrue(found["documents"])

    def test_sources_change_while_serving(self):
        other = self.root / "trips"
        other.mkdir()
        (other / "cabin.txt").write_text("The cabin door code is 4417.")
        self.run_tool("add", self.index, other)
        self.assertEqual(self.request("find", "cabin door code")["documents"][0]["name"], "cabin.txt")
        self.assertEqual([s["documents"] for s in self.request("status")["sources"]], [2, 1])
        for overlapping in (other, other / "cabin.txt", self.root):
            result = subprocess.run([*PROGRAM, "add", self.index, overlapping], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0, overlapping)
        self.run_tool("remove", self.index, other)
        self.assertNotIn("cabin.txt", [d["name"] for d in self.request("find", "cabin door code")["documents"]])
        self.assertTrue((other / "cabin.txt").exists())

    def test_cancel_only_touches_the_current_request(self):
        for _ in range(3):
            self.process.send_signal(signal.SIGINT)
        self.assertEqual(self.request("find", "garden")["kind"], "documents")
        self.send("ask", "When is the zebra project deadline and who leads it?")
        time.sleep(0.1)
        self.process.send_signal(signal.SIGINT)
        self.assertEqual(self.receive()["kind"], "cancelled")
        self.assertEqual(self.request("find", "garden")["documents"][0]["name"], "garden.txt")

    def test_answers(self):
        drafts = iter(["The zebra project deadline is June 3. [1]", "NONE", *["The zebra project deadline is June 3. [1]"] * 2])
        with search.Session(self.index) as session, patch.object(serve.ask, "generate", lambda _: {"text": next(drafts)}):
            reply = serve.respond(session, dict(do="ask", text="When is the zebra project deadline?"))
            declined = serve.respond(session, dict(do="ask", text="What is the wifi password?"))
            (self.folder / "old.md").write_text("# Spring plan\n\nThe zebra project deadline is June 9.")
            self.run_tool("update", self.index)
            disputed = serve.respond(session, dict(do="ask", text="When is the zebra project deadline?"))
            (self.folder / "old.md").write_text("The zebra project deadline is June 9.\n\nThe zebra project deadline is June 12.")
            self.run_tool("update", self.index)
            twice = serve.respond(session, dict(do="ask", text="When is the zebra project deadline?"))
        json.dumps([reply, disputed])
        self.assertEqual(reply["lines"], [dict(text="The zebra project deadline is June 3.", source=0)])
        self.assertEqual([s["name"] for s in reply["sources"]], ["zebra.txt"])
        self.assertIn(["June 3", True], reply["sources"][0]["text"])
        self.assertEqual((declined["kind"], bool(declined["passages"])), ("passages", True))
        self.assertEqual((disputed["kind"], disputed["status"]), ("passages", serve.ask.DISPUTED))
        self.assertEqual([p["name"] for p in disputed["passages"]], ["zebra.txt", "old.md"])
        self.assertEqual("".join(text for text, _ in disputed["passages"][1]["text"]),
                         "Spring plan: The zebra project deadline is June 9.")
        self.assertEqual(["".join(text for text, _ in p["text"]) for p in twice["passages"]],
                         ["The zebra project deadline is June 3.",
                          "The zebra project deadline is June 9. ... The zebra project deadline is June 12."])

    def test_copies(self):
        names = ["a/essay.txt", "b/essay.txt", "c/essay old.txt"]
        for name in names + ["d/essay.txt", "linked.txt"]:
            (self.folder / name).parent.mkdir(exist_ok=True)
            (self.folder / name).write_text("The orchard essay compares apple growers in two valleys.")
        (self.folder / "d/essay.txt").write_text("The orchard essay compares pear growers in two valleys.")
        os.link(self.folder / "linked.txt", self.folder / "linked too.txt")
        (self.folder / "link.txt").symlink_to(self.folder / "a/essay.txt")
        (self.root / "outside.txt").write_bytes((self.folder / "a/essay.txt").read_bytes())
        (self.folder / "b/.git").mkdir()
        self.run_tool("update", self.index)
        paths = [str(self.folder / name) for name in names]

        [group] = self.request("copies")["groups"]
        self.assertEqual([item["path"] for item in group["files"]], paths)
        self.assertEqual([item["project"] for item in group["files"]], [False, True, False])
        [found] = [item for item in self.request("find", "orchard apple growers")["documents"] if item["path"] in paths]
        self.assertLessEqual(set(paths), {found["path"], *(copy["path"] for copy in found["copies"] if copy["exact"])})
        self.assertNotIn(str(self.folder / "d/essay.txt"), [copy["path"] for copy in found["copies"] if copy["exact"]])

        check = lambda *chosen: self.request("removable", json.dumps(chosen))["kind"]
        self.assertEqual(check(*paths[1:]), "removable")
        self.assertEqual(check(*paths), "error")
        for path in [self.root / "outside.txt", self.folder / "link.txt", self.folder / "linked.txt", self.folder / "zebra.txt"]:
            self.assertEqual(check(str(path)), "error", path)
        self.assertEqual(check(), "error")
        # The copy that would stay changes, then one that would go.
        for name in names[:2]:
            file, old = self.folder / name, (self.folder / name).read_text()
            file.write_text(old + " Edited.")
            self.assertEqual(check(*(paths[1:] if name == names[1] else [paths[1], paths[2]])), "error")
            file.write_text(old)
        self.assertEqual(check(paths[1]), "removable")
        for path in paths[1:]:
            Path(path).unlink()
        self.run_tool("update", self.index)
        self.assertEqual(self.request("copies")["groups"], [])
        kept = self.request("find", "orchard apple growers")["documents"][0]
        self.assertEqual((kept["path"], self.request("open", kept["target"])["path"]), (paths[0], paths[0]))

    def test_marked(self):
        self.assertEqual(serve.marked("Two labs, one lab report.", {"lab", "report"}),
                         [["Two ", False], ["labs", True], [", one ", False], ["lab report", True], [".", False]])
        self.assertEqual(serve.marked("lab", {"lab"}), [["lab", True]])


if __name__ == "__main__":
    unittest.main()
