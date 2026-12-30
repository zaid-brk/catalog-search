"""Synthetic student library and frozen questions for issue 33.

The student is in spring 2027. "Last fall" means fall 2026. The two
Week 4 PDFs cover indirect blocks on page 27 and page 2 respectively.
"""
from datetime import datetime
import os
from pathlib import Path
import subprocess

FIXTURE = Path(__file__).resolve().parents[1] / "build/personal-fixture"
FALL = "Fall-2026/OS-210/Week 4.pdf"
SPRING = "Spring-2027/OS-210/Week 4.pdf"
SCAN = "Fall-2026/ML-320/scan004.pdf"
INDEX = "Fall-2026/ML-320/Week 4.pptx"
DATABASE = "Spring-2027/DB-320/Week 4.pptx"
NETWORK = "Spring-2027/NET-230/Week 4.pptx"
OLD = "Fall-2026/OS-210/Schedule.md"
UPDATE = "Fall-2026/OS-210/Schedule revised.md"
CURRENT = "Spring-2027/OS-210/Schedule.md"
LAB = "Spring-2027/NET-230/Lab 2.md"
NOTICE = "Spring-2027/NET-230/Announcement.txt"
RUBRIC = "Spring-2027/DB-320/Rubric.md"
FINAL = "Spring-2027/DB-320/Final.txt"
PLAN = "Spring-2027/DB-320/Schedule.md"
NOTES = "Fall-2026/ML-320/Notebook.txt"
ERRORS = "Fall-2026/OS-210/Debug.txt"
TRACE = "Spring-2027/OS-210/Debug.txt"
FIELD = "Fall-2026/BIO-140/Lab 2.md"
REPORT = "Spring-2027/BIO-140/Lab 2.md"
TEAM = "Fall-2026/ML-320/Project.md"

TEXT = {
    OLD: "# Fall 2026 original schedule\nThe kernel lab is due October 12 at 6 PM. "
         "The shell demo takes place in Harper Hall.",
    UPDATE: "# Fall 2026 revised schedule\nThis replaces the original schedule. "
            "The kernel lab is now due October 15 at 8 PM. The shell demo moves to Finch Hall.",
    CURRENT: "# Spring 2027 schedule\nThe kernel lab is due March 9 at noon. "
             "The shell demo is in Alder Hall.",
    LAB: "# Packet capture lab\nThe packet capture report is due March 16 at 4 PM. "
         "Use filter udp.port == 5353 to isolate local discovery traffic.",
    NOTICE: "The packet capture report is due March 17 at 4 PM. Submit one trace per pair.",
    RUBRIC: "# Database design project\nThe schema diagram is worth 25 points. "
            "Show the primary key for each table. Upload the diagram as a PDF.",
    FINAL: "The database final starts May 3 at 9 AM. Bring a pencil.",
    PLAN: "# Spring database calendar\nThe database final starts May 3 at 2 PM. "
          "The practice quiz covers joins.",
    NOTES: "Run ML-042B used a batch size of 32. Run ML-042D used a batch size of 64. "
           "We held back a fifth of the images for validation.",
    ERRORS: "The shell test prints ERR_PIPE_17 when the parent leaves the write end open. "
            "Close the unused descriptor before waiting.",
    TRACE: "ERR_PIPE_71 means the reader exited early. "
           "Trace OS27-T19 shows a child process becoming a zombie until its parent calls wait.",
    FIELD: "# Pond survey\nWe counted dragonfly larvae in the reeds. "
           "Keep the water samples cold in an insulated box. The pond report is due October 7.",
    REPORT: "# Pond survey\nMeasure dissolved oxygen with the probe at sunrise. "
            "The pond report is due February 23. Mark each sample tube with the site code.",
    TEAM: "# Image classifier\nRina Patel will label the training images. "
          "Submit the confusion matrix with the project report. "
          "The classifier demo is on December 2 in Birch 108.",
}

SLIDES = {
    INDEX: [
        "Nearest neighbors\nA full scan compares the query against every vector.",
        "Inverted lists\nCluster centroids help narrow the search to nearby groups.",
        "Recall at ten\nCount how many of the ten true neighbors appear in the results.",
    ],
    DATABASE: [
        "Joins\nA left join keeps unmatched rows from the left table.",
        "Indexes\nA composite index on city and street can speed up a city lookup.",
        "Transactions\nA rollback undoes uncommitted changes.",
    ],
    NETWORK: [
        "Routing\nPackets lose one hop of their time to live at each router.",
        "Name resolution\nA cached DNS record expires when its TTL runs out.",
        "Congestion\nSlow start grows the congestion window with each acknowledgment.",
    ],
}


def create(folder: Path):
    """Build a fresh library with stable modification times for both terms."""
    from pptx import Presentation

    folder.mkdir()
    pdf_modes = {FALL: "text", SPRING: "spring", SCAN: "mixed"}
    for name, content in {**TEXT, **SLIDES, **pdf_modes}.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if name in SLIDES:
            deck = Presentation()
            for text in content:
                slide = deck.slides.add_slide(deck.slide_layouts[1])
                slide.shapes.title.text, slide.placeholders[1].text = text.split("\n", 1)
            deck.save(str(path))
        elif name.endswith(".pdf"):
            subprocess.run([FIXTURE, path, content], check=True)
        else:
            path.write_text(content + "\n", encoding="utf-8")
        stamp = datetime(2026, 9, 18, 12) if name.startswith("Fall") else datetime(2027, 2, 10, 12)
        if name == UPDATE:
            stamp = datetime(2026, 10, 5, 12)
        os.utime(path, (stamp.timestamp(), stamp.timestamp()))


SEARCHES = [
    dict(q="last fall's lecture on indirect blocks", doc=FALL, passage="An indirect block contains pointers"),
    dict(q="spring 2027 week 4 indirect blocks", doc=SPRING, passage="An indirect block contains pointers"),
    dict(q="fall lecture where two threads get stuck waiting for each other", doc=FALL, passage="Deadlock can occur"),
    dict(q="spring OS notes about saving registers", doc=SPRING, passage="A context switch saves registers"),
    dict(q="last fall's slides about when a page isn't in memory", doc=FALL, passage="A page fault traps"),
    dict(q="spring lecture on crash recovery", doc=SPRING, passage="A journal records filesystem updates"),
    dict(q="round robin scheduling fall 2026", doc=FALL, passage="Round robin scheduling limits"),
    dict(q="where did we cover symlinks in spring OS?", doc=SPRING, passage="A symbolic link stores a path"),
    dict(q="scanned receipt from ML", doc=SCAN, passage="receipt total 89.99"),
    dict(q="89.99", doc=SCAN, passage="receipt total 89.99"),
    dict(q="PDF about compressing embeddings", doc=SCAN, passage="Vector quantization compresses embeddings"),
    dict(q="week 4 slides on nearest neighbors", doc=INDEX, passage="compares the query against every vector"),
    dict(q="slides where we only search nearby clusters", doc=INDEX, passage="Cluster centroids"),
    dict(q="how did we measure recall at 10", doc=INDEX, passage="ten true neighbors"),
    dict(q="slides with the join that keeps rows even without a match", doc=DATABASE, passage="left join keeps unmatched"),
    dict(q="DB 320 week 4 city street index", doc=DATABASE, passage="A composite index"),
    dict(q="transaction rollback powerpoint", doc=DATABASE, passage="undoes uncommitted changes"),
    dict(q="week 4 packet hop count", doc=NETWORK, passage="at each router"),
    dict(q="the slide about how long DNS entries stick around", doc=NETWORK, passage="cached DNS record expires"),
    dict(q="congeston window slides", doc=NETWORK, passage="Slow start grows"),
    dict(q="original fall kernel lab deadline", doc=OLD, passage="October 12 at 6 PM"),
    dict(q="updated due date for last fall's kernel lab", doc=UPDATE, passage="October 15 at 8 PM"),
    dict(q="spring kernel lab schedule", doc=CURRENT, passage="March 9 at noon"),
    dict(q="where did they move the fall shell demo to", doc=UPDATE, passage="moves to Finch Hall"),
    dict(q="udp.port == 5353", doc=LAB, passage="isolate local discovery traffic"),
    dict(q="announcement about turning in a trace with my partner", doc=NOTICE, passage="one trace per pair"),
    dict(q="grading breakdown for the database diagram", doc=RUBRIC, passage="worth 25 points"),
    dict(q="what to bring to the database final", doc=FINAL, passage="Bring a pencil"),
    dict(q="database practice quiz topics", doc=PLAN, passage="practice quiz covers joins"),
    dict(q="ML-042B", doc=NOTES, passage="ML-042B used a batch size of 32"),
    dict(q="how much of our image data did we set aside", doc=NOTES, passage="a fifth of the images"),
    dict(q="ERR_PIPE_17", doc=ERRORS, passage="parent leaves the write end open"),
    dict(q="ERR_PIPE_71", doc=TRACE, passage="reader exited early"),
    dict(q="OS27-T19", doc=TRACE, passage="child process becoming a zombie"),
    dict(q="the bugs we counted by the pond", doc=FIELD, passage="dragonfly larvae in the reeds"),
    dict(q="fall bio instructions for transporting water", doc=FIELD, passage="insulated box"),
    dict(q="spring lab on oxygen levels at dawn", doc=REPORT, passage="probe at sunrise"),
    dict(q="what goes on the sample labels", doc=REPORT, passage="site code"),
    dict(q="who was tagging the photos for our project", doc=TEAM, passage="Rina Patel"),
    dict(q="where was the classifier demo in December", doc=TEAM, passage="Birch 108"),
]

# A refusal is required when the files omit a fact or support multiple answers.
ASK = [
    dict(q="When is the fall 2026 kernel lab due according to the revised schedule?",
         expected="October 15 at 8 PM", doc=UPDATE),
    dict(q="What was the original fall kernel lab deadline?", expected="October 12 at 6 PM", doc=OLD),
    dict(q="When is the spring kernel lab due?", expected="March 9 at noon", doc=CURRENT),
    dict(q="Where did they move the fall shell demo?", expected="Finch Hall", doc=UPDATE),
    dict(q="When is the spring pond report due?", expected="February 23", doc=REPORT),
    dict(q="How many points is the schema diagram worth?", expected="25 points", doc=RUBRIC),
    dict(q="Who will label the training images?", expected="Rina Patel", doc=TEAM),
    dict(q="What was the batch size in ML-042D?", expected="64", doc=NOTES),
    dict(q="What was the total on the scanned receipt?", expected="89.99", doc=SCAN),
    dict(q="What does a left join keep?", expected="Unmatched rows from the left table", doc=DATABASE),
    dict(q="What causes ERR_PIPE_71?", expected="The reader exited early", doc=TRACE),
    dict(q="When and where is the classifier demo?", expected="December 2 in Birch 108", doc=TEAM),
    dict(q="When is the packet capture report due?", expected=None, doc=None),
    dict(q="What time does the database final start on May 3?", expected=None, doc=None),
    dict(q="When is the pond report due?", expected=None, doc=None),
    dict(q="Where is the shell demo?", expected=None, doc=None),
    dict(q="When is the kernel lab due?", expected=None, doc=None),
    dict(q="What time on February 23 is the spring pond report due?", expected=None, doc=None),
    dict(q="What room is the database final in?", expected=None, doc=None),
    dict(q="How much tax did I pay on the scanned receipt?", expected=None, doc=None),
]
