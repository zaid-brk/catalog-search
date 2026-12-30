"""Regression checks for the frozen two-semester benchmark."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import evaluate
import semester
import sources


class Evaluation(unittest.TestCase):
    def test_question_set(self):
        self.assertEqual(len(semester.SEARCHES), 40)
        self.assertEqual(len(semester.ASK), 20)
        self.assertEqual(len({row["q"] for row in semester.SEARCHES + semester.ASK}), 60)
        self.assertEqual(sum(row["expected"] is None for row in semester.ASK), 8)

    def test_nearest_rank(self):
        self.assertIn("p95 38 ms", evaluate.spread(range(1, 41)))

    def test_scoring_requires_both_the_file_and_the_passage(self):
        folder = Path("courses")
        path = folder / "lab.txt"
        session = Mock()
        session.meta = dict(documents={"a": dict(path=str(path))},
                            passages={"p": dict(document="a", text="the correct passage")})
        session.resolve.return_value = path, dict(text="the correct passage", section=0)
        row = dict(q="lab", doc="lab.txt", passage="correct passage")
        right = dict(path=str(path), target="p")
        other = dict(path="courses/old.txt", copies=[right])
        results = [dict(documents=hits) for hits in ([other], [other, right], [right])]
        output = StringIO()
        sections = [[sources.Section("line 1", text)] for text in ("the CORRECT  passage", "wrong")]
        with (patch("serve.documents", side_effect=results), patch("sources.sections", side_effect=sections),
              redirect_stdout(output)):
            evaluate.semester_search(session, folder, [row] * 3, False)
        self.assertIn("first 1, top 3 2, first with passage 0", output.getvalue())
        self.assertIn("within 8 results 1", output.getvalue())

    def test_missing_fixture_is_not_a_search_miss(self):
        session = SimpleNamespace(meta=dict(documents={}))
        with self.assertRaisesRegex(ValueError, "Missing benchmark passage"):
            evaluate.semester_search(session, Path("courses"), semester.SEARCHES, False)
