"""Local source selection and text extraction. No external document handlers."""
from collections import Counter
from datetime import date
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import posixpath
import re
import stat
import subprocess
import sys
import time
from typing import NamedTuple
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

PDF = Path(__file__).resolve().parents[1] / "build/personal-pdf"
FORMATS = {"pdf", "docx", "pptx", "txt", "md", "html", "htm"}
READS = "PDF, Word, PowerPoint, text, Markdown and web pages"
# Installed packages and build output are not the user's documents. Generic
# names only count as output beside the project file that produces them.
PRUNED = {"node_modules", "bower_components", "__pycache__", "site-packages", "venv"}
OUTPUT = {"build", "dist", "out", "target", "coverage"}
PROJECT = ("package.json", "Cargo.toml", "pom.xml", "build.gradle", "CMakeLists.txt", "pyproject.toml")
MAX_XML = 32 * 1024 * 1024
MAX_TEXT = 64 * 1024 * 1024
DATALESS = getattr(stat, "SF_DATALESS", 0x40000000)
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DRAW = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
SLIDE = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
LINK = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
LIGATURES = str.maketrans({"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl"})


class Section(NamedTuple):
    location: str
    text: str
    method: str = "text"
    headings: list = []
    slide: bool = False


def kind_of(path):
    kind = path.suffix.lower()[1:]
    return "html" if kind == "htm" else kind


def progress(step, done, total, last=[0.0]):
    """Tell the app how far along an update is, at most ten times a second."""
    if "CATALOG_PROGRESS" in os.environ and (done == total or time.monotonic() - last[0] > 0.1):
        last[0] = time.monotonic()
        print(f"Progress {step} {done} {total}", flush=True)


def denied(path):
    """True when macOS or the file's permissions keep us out of a selected source."""
    try:
        if path.is_dir():
            os.scandir(path).close()
        else:
            path.open("rb").close()
    except PermissionError:
        return True
    except OSError:
        pass
    return False


def skip(path, reason):
    if isinstance(reason, PermissionError):
        reason = "no permission to read it"
    elif isinstance(reason, OSError) and reason.strerror:
        reason = reason.strerror
    text = f"Skipped {path}: {reason}"
    print("".join(c if c.isprintable() else " " for c in text), file=sys.stderr)


def check_local(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode):
        raise ValueError("symbolic link")
    if getattr(info, "st_flags", 0) & DATALESS or path.name.endswith(".icloud"):
        raise ValueError("cloud file unavailable locally")
    return info


def pruned(path):
    name = path.name
    return (name.startswith(".") or name in PRUNED or (path / "pyvenv.cfg").is_file() or
            name in OUTPUT and any((path.parent / marker).is_file() for marker in PROJECT))


def selected(roots):
    roots = list(roots)
    if any(not str(root).strip() for root in roots):
        raise ValueError("Choose an explicit source path.")
    seen = set()
    ignored = Counter()

    def visit(path, root=False):
        if path in seen:
            return
        seen.add(path)
        try:
            info = check_local(path)
            if stat.S_ISDIR(info.st_mode):
                if not root and pruned(path):
                    ignored["folder", "of hidden, package or build files"] += 1
                    return
                for child in sorted(path.iterdir()):
                    yield from visit(child)
            elif not stat.S_ISREG(info.st_mode):
                skip(path, "not a regular file")
            elif path.suffix.lower()[1:] not in FORMATS:
                ignored["file", "of an unsupported type"] += 1
            else:
                yield path
        except (OSError, ValueError) as error:
            skip(path, error)

    for root in roots:
        if "://" in str(root) or str(root).startswith("//"):
            skip(root, "remote reference")
            continue
        path = Path(os.path.abspath(Path(root).expanduser()))
        # Canonicalize the user's parent (e.g. /tmp on macOS), never a child link.
        if path.parent.resolve() != path.parent:
            skip(path, "parent path changed to a symbolic link")
            continue
        yield from visit(path, root=True)
    if ignored:
        print("Ignored " + ", ".join(f"{n} {what}{'s' * (n > 1)} {why}" for (what, why), n in sorted(ignored.items())) + ".",
              file=sys.stderr)


def signature(info):
    # Any write, rename or metadata edit moves ctime, and programs cannot set it.
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def fingerprint(path):
    if path.resolve(strict=True) != path:
        raise ValueError("source path now follows a link")
    info = check_local(path)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("not a regular file")
    with path.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    if signature(path.lstat()) != signature(info):
        raise ValueError("source changed while reading")
    return dict(path=str(path), digest=checksum, modified=info.st_mtime_ns,
                identity=f"{info.st_dev}:{info.st_ino}", signature=signature(info))


def pdf_pages(path):
    result = subprocess.run([PDF, "extract", path], capture_output=True)
    if result.returncode:
        if b"Protected PDF" in result.stderr:
            raise ValueError("Protected PDF is not supported.")
        raise ValueError("Cannot read PDF.")
    pages = json.loads(result.stdout)
    if not any(page["text"].strip() for page in pages):
        raise ValueError("No text extracted from PDF or local OCR.")
    return pages


class Archive:
    """Read named XML parts. Never follow external relationships or extract files."""

    def __init__(self, path):
        self.zip = ZipFile(path)

    def xml(self, name):
        item = self.zip.getinfo(name)
        if item.file_size > MAX_XML:
            raise ValueError("Office document part exceeds 32 MiB")
        return ElementTree.fromstring(self.zip.read(item))

    def links(self, name):
        folder, base = posixpath.split(name)
        try:
            root = self.xml(f"{folder}/_rels/{base}.rels")
        except KeyError:
            return {}
        return {r.get("Id"): (r.get("Type", "").rsplit("/", 1)[-1],
                              posixpath.normpath(posixpath.join(folder, r.get("Target", ""))).lstrip("/"))
                for r in root if r.get("TargetMode") != "External"}


def word_blocks(archive):
    for paragraph in archive.xml("word/document.xml").iter(WORD + "p"):
        text = "".join(node.text or "" for node in paragraph.iter(WORD + "t"))
        style = paragraph.find(f"{WORD}pPr/{WORD}pStyle")
        name = style.get(WORD + "val", "").lower() if style is not None else ""
        match = re.fullmatch(r"heading ?([1-6])", name)
        yield int(match[1]) if match else name == "title", text.replace("\n", " ")


def slide_text(root):
    return "\n".join(filter(None, ("".join(t.text or "" for t in p.iter(DRAW + "t")).strip()
                                   for p in root.iter(DRAW + "p"))))


def slides(archive):
    deck = "ppt/presentation.xml"
    links = archive.links(deck)
    for item in archive.xml(deck).iter(SLIDE + "sldId"):
        name = links[item.get(LINK + "id")][1]
        text = slide_text(archive.xml(name))
        for kind, target in archive.links(name).values():
            if kind == "notesSlide":
                notes = slide_text(archive.xml(target))
                if re.search(r"[^\W\d]", notes):
                    text += "\n\nNotes: " + notes
        yield text


class Html(HTMLParser):
    HIDDEN = {"script", "style", "noscript", "template", "svg"}
    BLOCK = {"p", "div", "li", "br", "tr", "section", "article", "table", "ul", "ol", "pre", "dt",
             "dd", "blockquote", "header", "footer", "nav", "main", "details", "summary", "figure"}

    def __init__(self):
        super().__init__()
        self.blocks, self.text, self.level, self.hidden, self.pre = [], "", 0, 0, 0
        self.titled = False

    def flush(self):
        for line in self.text.split("\n") if self.pre else [" ".join(self.text.split())]:
            if line.strip():
                self.blocks.append((self.level, line.rstrip()))
        self.text = ""

    def handle_starttag(self, tag, attrs):
        if tag == "title" and not self.blocks:
            self.titled, self.level = True, 1
        elif tag in self.HIDDEN:
            self.hidden += 1
        elif re.fullmatch("h[1-6]", tag):
            self.flush()
            self.level = int(tag[1])
        elif tag in self.BLOCK:
            self.flush()
            self.pre += tag == "pre"
        elif tag in ("td", "th"):
            self.text += " "

    def handle_endtag(self, tag):
        if tag == "title" and self.titled:
            self.flush()
            self.titled, self.level = False, 0
        elif tag in self.HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        elif re.fullmatch("h[1-6]", tag):
            self.flush()
            self.level = 0
        elif tag in self.BLOCK:
            self.flush()
            self.pre = max(0, self.pre - (tag == "pre"))

    def handle_data(self, data):
        if self.titled or not self.hidden:
            self.text += data


def line_blocks(text, markdown):
    fence = None
    for line in text.splitlines():
        mark = re.match(r"\s*(```|~~~)", line)
        if markdown and mark:
            fence = None if fence == mark[1] else fence or mark[1]
        heading = markdown and not fence and re.match(r"(#{1,6})\s", line)
        yield len(heading[1]) if heading else 0, line


def grouped(blocks, label):
    """Join neighboring blocks into sections of related text, split at headings.

    One paragraph or table cell rarely says enough to match a question alone.
    Each section keeps the headings above it, with the offset where they apply.
    """
    trail, lines, crumbs, start, size = [], [], [], 1, 0
    for number, (level, text) in enumerate(blocks, 1):
        text = text.translate(LIGATURES)
        if level and size >= 300 or not text.strip() and size >= 900:
            yield Section(f"{label} {start}", "\n".join(lines), "text", crumbs)
            lines, crumbs, size = [], [], 0
        if not lines:
            if not text.strip():
                continue
            start = number
            crumbs.append([0, " > ".join(name for _, name in trail)])
        if level:
            trail = [item for item in trail if item[0] < level]
            name = " ".join(text.lstrip("# ").split())[:80]
            trail.append((level, name))
            crumbs.append([size + len(text), " > ".join(name for _, name in trail)])
        lines.append(text)
        size += len(text) + 1
    if any(line.strip() for line in lines):
        yield Section(f"{label} {start}", "\n".join(lines), "text", crumbs)


def sections(path):
    """Yield extracted sections in reading order."""
    kind = path.suffix.lower()
    if kind == ".pdf":
        for number, page in enumerate(pdf_pages(path), 1):
            if not page["text"].strip():
                skip(f"{path} page {number}", page["method"] + " returned no text")
            yield Section(f"page {number}", page["text"].translate(LIGATURES), page["method"],
                          slide=page.get("shape") == "wide")
    elif kind in (".docx", ".pptx"):
        try:
            archive = Archive(path)
            with archive.zip:
                if kind == ".docx":
                    blocks = list(word_blocks(archive))
                else:
                    pages = list(slides(archive))
        except (BadZipFile, KeyError, RuntimeError, ElementTree.ParseError) as error:
            raise ValueError("Unreadable or protected Office document") from error
        if kind == ".docx":
            yield from grouped(blocks, "paragraph")
        else:
            for number, text in enumerate(pages, 1):
                yield Section(f"slide {number}", text.translate(LIGATURES), slide=True)
    else:
        if path.stat().st_size > MAX_TEXT:
            raise ValueError("Text file exceeds 64 MiB")
        text = path.read_text(encoding="utf-8-sig")
        if kind in (".html", ".htm"):
            parser = Html()
            parser.feed(text)
            parser.close()
            parser.flush()
            yield from grouped(parser.blocks, "paragraph")
        else:
            yield from grouped(line_blocks(text, kind == ".md"), "line")


def eligible(documents, folder=None, kind=None, since=None, until=None):
    if since and until and since > until:
        raise ValueError("Start date must precede end date.")
    if folder:
        folder = folder.expanduser().resolve()
    result = set()
    for key, doc in documents.items():
        path = Path(doc["path"])
        modified = date.fromtimestamp(doc["modified"] / 1e9)
        if folder and folder not in path.parents:
            continue
        if kind and kind_of(path) != kind:
            continue
        if (since and modified < since) or (until and modified > until):
            continue
        result.add(key)
    return result


def open_section(path, row):
    if path.suffix.lower() == ".pdf":
        os.execl(PDF, str(PDF), "open", str(path), row["location"].split()[1])
    blocks = list(sections(path))
    texts = [block.text for block in blocks]
    i = row["section"]
    left, right = row["start"], row["end"]
    if texts[i][left:right] != row["text"]:
        raise ValueError("Source changed. Reindex before opening.")
    before = "".join(text + "\n\n" for text in texts[:i]) + texts[i][:left]
    after = texts[i][right:] + "".join("\n\n" + text for text in texts[i + 1:])
    payload = json.dumps([before, row["text"], after]).encode()
    subprocess.run([PDF, "section", path, row["location"]], input=payload, check=True)
