"""Local source selection and text extraction. No external document handlers."""
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

PDF = Path(__file__).resolve().parents[1] / "build/personal-pdf"
FORMATS = {"pdf", "docx", "txt", "md"}
DATALESS = getattr(stat, "SF_DATALESS", 0x40000000)
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def skip(path, reason):
    print(f"Skipped {path}: {reason}", file=sys.stderr)


def check_local(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode):
        raise ValueError("symbolic link")
    if getattr(info, "st_flags", 0) & DATALESS or path.name.endswith(".icloud"):
        raise ValueError("cloud file unavailable locally")
    return info


def selected(roots):
    roots = list(roots)
    if any(not str(root).strip() for root in roots):
        raise ValueError("Choose an explicit source path.")
    seen = set()

    def visit(path):
        if path in seen:
            return
        seen.add(path)
        try:
            info = check_local(path)
            if stat.S_ISDIR(info.st_mode):
                for child in sorted(path.iterdir()):
                    yield from visit(child)
            elif not stat.S_ISREG(info.st_mode):
                skip(path, "not a regular file")
            elif path.suffix.lower()[1:] not in FORMATS:
                skip(path, "unsupported file type")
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
        yield from visit(path)


def fingerprint(path):
    if path.resolve(strict=True) != path:
        raise ValueError("source path now follows a link")
    info = check_local(path)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("not a regular file")
    with path.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    return dict(path=str(path), digest=checksum, modified=info.st_mtime_ns,
                identity=f"{info.st_dev}:{info.st_ino}")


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


def paragraphs(path):
    # Only read the main body XML. Never resolve relationships or extract files.
    try:
        with ZipFile(path) as archive:
            item = archive.getinfo("word/document.xml")
            if item.file_size > 32 * 1024 * 1024:
                raise ValueError("DOCX body exceeds 32 MiB")
            body = ElementTree.fromstring(archive.read(item))
    except (BadZipFile, KeyError, RuntimeError, ElementTree.ParseError) as error:
        raise ValueError("Unreadable or protected DOCX") from error
    for number, paragraph in enumerate(body.iter(WORD + "p"), 1):
        text = "".join(node.text or "" for node in paragraph.iter(WORD + "t"))
        yield f"paragraph {number}", text, "text"


def sections(path):
    kind = path.suffix.lower()
    if kind == ".pdf":
        for number, page in enumerate(pdf_pages(path), 1):
            if not page["text"].strip():
                skip(f"{path} page {number}", page["method"] + " returned no text")
            yield f"page {number}", page["text"], page["method"]
    elif kind == ".docx":
        yield from paragraphs(path)
    else:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        start = 0
        for i, line in enumerate(lines):
            heading = kind == ".md" and re.match(r"^#{1,6}\s", line)
            if heading or not line.strip():
                if start < i:
                    yield f"line {start + 1}", "\n".join(lines[start:i]), "text"
                start = i if heading else i + 1
        if start < len(lines):
            yield f"line {start + 1}", "\n".join(lines[start:]), "text"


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
        if kind and path.suffix.lower()[1:] != kind:
            continue
        if (since and modified < since) or (until and modified > until):
            continue
        result.add(key)
    return result


def open_section(path, row):
    if path.suffix.lower() == ".pdf":
        os.execl(PDF, str(PDF), "open", str(path), row["location"].split()[1])
    blocks = list(sections(path))
    texts = [text for _, text, _ in blocks]
    i = row["section"]
    left, right = row["start"], row["end"]
    if texts[i][left:right] != row["text"]:
        raise ValueError("Source changed. Reindex before opening.")
    before = "".join(text + "\n\n" for text in texts[:i]) + texts[i][:left]
    after = texts[i][right:] + "".join("\n\n" + text for text in texts[i + 1:])
    payload = json.dumps([before, row["text"], after]).encode()
    subprocess.run([PDF, "section", path, row["location"]], input=payload, check=True)
