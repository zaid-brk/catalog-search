"""Run the synthetic folder acceptance checks and retrieval comparison on macOS."""
from datetime import date
import json
import math
import os
from pathlib import Path
import resource
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from zipfile import ZipFile

import search

QUERIES = [
    ("Where did we describe the database architecture?", "report.docx", "paragraph 2"),
    ("Papers about vector quantization", "7x.pdf", "page 1"),
    ("QX7RTL", "booking.txt", "line 3"),
    ("Scanned receipt total", "7x.pdf", "page 2"),
    ("Where is the test server deployed?", "deploy.md", "line 3"),
    ("How does a filesystem handle files that are too big?", "lecture.pdf", "page 27"),
    ("Which task runs next?", "lecture.pdf", "page 1"),
    ("How is damaged storage detected?", "lecture.pdf", "page 28"),
]


def fixture(root):
    selected = root / "selected"
    trips = selected / "trips"
    other = selected / "archive"
    outside = root / "excluded"
    for folder in (trips, other, outside):
        folder.mkdir(parents=True)
    (outside / "secret.txt").write_text("QX7RTL " * 80 + "never-index-this")
    (selected / "escape").symlink_to(outside)
    (selected / "escaped.txt").symlink_to(outside / "secret.txt")
    (selected / ".cloud.txt.icloud").touch()
    (selected / "remote.url").write_text("https://example.invalid/")
    (selected / "deploy.md").write_text("# Production\nRelease checklist\n# Staging\n"
                                        "The test server runs on a private Mac in Austin.")
    (trips / "booking.txt").write_text("Hotel\n\nBooking code QX7RTL")
    (other / "booking.txt").write_text("Old ticket ABC123")
    os.utime(other / "booking.txt", (946684800, 946684800))
    with ZipFile(selected / "report.docx", "w") as doc:
        doc.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        doc.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                     '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        doc.writestr("word/document.xml", f'<w:document xmlns:w="{search.sources.WORD[1:-1]}"><w:body>'
                     '<w:p><w:r><w:t>Project report</w:t></w:r></w:p>'
                     '<w:p><w:r><w:t>Database architecture uses a PostgreSQL primary and two read replicas.</w:t></w:r></w:p>'
                     '</w:body></w:document>')
    for filename, kind in [("7x.pdf", "mixed"), ("lecture.pdf", "text")]:
        subprocess.run([search.ROOT / "build/personal-fixture", selected / filename, kind], check=True)
    return selected


def check(meta, worker, encoder, selected):
    docs = meta["documents"]
    assert len(docs) == 6 and "never-index-this" not in json.dumps(meta["passages"])
    assert all(Path(d["path"]).is_relative_to(selected) for d in docs.values())
    assert any(r["method"] == "ocr" and "89.99" in r["text"] for r in meta["passages"].values())
    assert sum(Path(d["path"]).name == "booking.txt" for d in docs.values()) == 2
    for mode in search.MODES:
        for query, name, label in QUERIES[:3]:
            hits = search.rank(meta, worker, query, encoder, mode)
            assert any(Path(docs[h["document"]]["path"]).name == name and h["location"] == label
                       for h in hits), (mode, query)
        hits = search.rank(meta, worker, "QX7RTL", encoder, mode, folder=selected / "trips",
                           kind="txt", since=date(2020, 1, 1), until=date.today())
        assert hits[0]["text"] == "Booking code QX7RTL", (mode, hits)
        assert all(Path(docs[h["document"]]["path"]) == selected / "trips/booking.txt" for h in hits)
        for filters in [dict(folder=selected.parent / "excluded"), dict(kind="md", folder=selected / "trips"),
                        dict(kind="txt", since=date(2020, 1, 1), folder=selected / "archive")]:
            assert not search.rank(meta, worker, "QX7RTL", encoder, mode, **filters)
    records = {i: dict(document="x", section=1, start=i, end=i+10) for i in (0, 7, 15)}
    assert [h["id"] for h in search.grouped([dict(id=i) for i in records], records, 3)] == [0, 15]


def evaluate(root):
    selected = fixture(root)
    directory = root / "private"
    start = perf_counter()
    search.build(selected, directory, search.DEFAULT_MODEL)
    print("Index seconds", round(perf_counter() - start, 3))
    print("Index bytes", sum(p.stat().st_size for p in directory.rglob("*") if p.is_file()))
    encoder = search.load_encoder(search.DEFAULT_MODEL, search.configuration(search.DEFAULT_MODEL))
    with search.read_index(directory) as (meta, worker):
        check(meta, worker, encoder, selected)
    for mode in search.MODES:
        for strategy in (["exact"] if mode == "keyword" else ["exact", "ivf"]):
            times, misses = [], set()
            for _ in range(3):
                for n, (query, name, label) in enumerate(QUERIES, 1):
                    start = perf_counter()
                    with search.read_index(directory) as (meta, worker):
                        hits = search.rank(meta, worker, query, encoder, mode, strategy)
                        locations = [(Path(meta["documents"][h["document"]]["path"]).name,
                                      h["location"]) for h in hits]
                    times.append(1000 * (perf_counter() - start))
                    if (name, label) not in locations:
                        misses.add(n)
            cold = []
            if "--cold" in sys.argv:
                for query, _, _ in QUERIES:
                    start = perf_counter()
                    subprocess.run([sys.executable, search.__file__, "search", directory, query,
                                    "--mode", mode, "--strategy", strategy], check=True,
                                   stdout=subprocess.DEVNULL)
                    cold.append(perf_counter() - start)
                print("CLI median/p95 seconds", round(median(cold), 3), round(max(cold), 3))
            print(mode, strategy, "misses", sorted(misses), "median/p95 ms", round(median(times), 2),
                  round(sorted(times)[math.ceil(.95 * len(times))-1], 2))
    print("Peak RSS MiB, parent and largest child separately",
          [round(resource.getrusage(who).ru_maxrss / 2**20, 1)
           for who in [resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN]])


if __name__ == "__main__":
    os.umask(0o077)
    with TemporaryDirectory() as folder:
        evaluate(Path(folder).resolve())
