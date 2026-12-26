"""One writer builds a private generation. Readers pin the loaded C++ worker."""
from contextlib import contextmanager
import errno
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import uuid

import numpy as np

import lexical
import sources

ENGINE = Path(__file__).resolve().parents[1] / "build/catalog"
VERSION = re.compile(r"snapshot-[0-9a-f]{32}")
# Bump when extraction, passages or saved files change shape.
FORMAT = 2
verified = {}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def contains(root, path):
    # Path comparisons alone miss case and Unicode aliases on macOS.
    if path.is_relative_to(root):
        return True
    for candidate in (path, *path.parents):
        try:
            if root.samefile(candidate):
                return True
        except FileNotFoundError:
            continue
    return False


def roots_for(paths, directory):
    roots = []
    for name in paths:
        if not str(name).strip() or "://" in str(name) or str(name).startswith("//"):
            raise ValueError("Choose an explicit local source.")
        raw = Path(os.path.abspath(Path(name).expanduser()))
        path = raw.parent.resolve() / raw.name
        sources.check_local(path)
        if contains(path, directory.resolve()):
            raise ValueError("Keep the private index outside selected folders.")
        if any(contains(p, path) or contains(path, p) for p in roots):
            raise ValueError("Choose non-overlapping sources.")
        roots.append(path)
    return [str(path) for path in roots]


@contextmanager
def lock(directory, *, writer=False, shared=False):
    # Rebuilds serialize on writer.lock. The state lock covers only publication,
    # control changes and loading a coherent reader, never model inference.
    with (directory / ("writer.lock" if writer else "state.lock")).open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
        yield


def state(directory):
    file = directory / "state.json"
    if not file.is_file():
        raise ValueError("No index here, or it predates this version. Build a new index.")
    data = json.loads(file.read_bytes())
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("This index was made by another version. Build a new index.")
    if not VERSION.fullmatch(data["version"]):
        raise ValueError("Invalid snapshot version.")
    return data


def save(directory, data):
    temp = directory / "state.tmp"
    temp.write_text(json.dumps(data))
    os.replace(temp, directory / "state.json")


def cleanup(directory, current):
    # Only called by the writer. A killed builder may have left a partial snapshot.
    for path in directory.iterdir():
        if path.name != current and VERSION.fullmatch(path.name) and not path.is_symlink():
            for name in ("index.csidx", "vectors.jsonl", "passages.json", "vectors.npy", "keywords.npz"):
                (path / name).unlink(missing_ok=True)
            try:
                path.rmdir()
            except OSError as error:
                # Finder may add files that do not belong to the index.
                if error.errno != errno.ENOTEMPTY:
                    raise


def permitted(doc, roots):
    path = Path(doc["path"])
    return any(path.is_relative_to(root) for root in roots)


def current(doc, roots):
    """Check permission and revision. Hash the file only when its metadata moved.

    macOS updates ctime on every write, and programs cannot set it back. Opening
    a file can also change it, so a mismatch means check the content, not reject.
    """
    path = Path(doc["path"])
    if not permitted(doc, roots):
        return False
    try:
        if path.resolve(strict=True) != path:
            return False
        observed = sources.signature(sources.check_local(path))
        if observed == doc["signature"] or verified.get(doc["path"]) == (observed, doc["digest"]):
            return True
        found = sources.fingerprint(path)
        if any(found[key] != doc[key] for key in ("digest", "modified", "identity")):
            return False
        verified[doc["path"]] = found["signature"], doc["digest"]
        return True
    except (OSError, ValueError, RuntimeError):
        return False


def load(directory, control):
    base = directory / control["version"]
    if digest(base / "passages.json") != control["metadata"]:
        raise ValueError("Index and passage metadata do not match.")
    return json.loads((base / "passages.json").read_bytes())


def reuse(base, meta):
    path = base / "vectors.npy"
    if digest(path) != meta["vector_digest"]:
        raise ValueError("Vector cache does not match snapshot.")
    vectors = np.load(path, allow_pickle=False)
    return {embedded(row): vec for row, vec in zip(meta["passages"].values(), vectors, strict=True)}


def embedded(row):
    """Headings give a passage context that its own words may lack."""
    return f"{row['context']}\n{row['text']}" if row["context"] else row["text"]


def write_generation(directory, metadata, cache, get_encoder):
    records = metadata["passages"]
    inputs = [embedded(row) for row in records.values()]
    missing = list(dict.fromkeys(text for text in inputs if text not in cache))
    if missing:
        cache.update(zip(missing, get_encoder().encode(missing), strict=True))
    stage = directory / ("snapshot-" + uuid.uuid4().hex)
    stage.mkdir(mode=0o700)
    vectors = stage / "vectors.npy"
    np.save(vectors, np.asarray([cache[text] for text in inputs], dtype=np.float32))
    metadata["vector_digest"] = digest(vectors)
    keywords = stage / "keywords.npz"
    np.savez(keywords, **lexical.build(inputs))
    metadata["keyword_digest"] = digest(keywords)
    sidecar = stage / "passages.json"
    sidecar.write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
    checksum = digest(sidecar)
    if records:
        lines = stage / "vectors.jsonl"
        with lines.open("w") as stream:
            print(json.dumps(dict(dimensions=384, model_id=metadata["model_id"],
                                  provenance=checksum)), file=stream)
            for (key, passage), text in zip(records.items(), inputs):
                row = json.dumps(dict(id=key, title="Passage", brand=passage["document"]))
                vector = ",".join(f"{value:.8g}" for value in cache[text].tolist())
                print(f'{row[:-1]},"vector":[{vector}]}}', file=stream)
        clusters = min(64, math.isqrt(len(records)))
        subprocess.run([ENGINE, "build", "--input", lines, "--output", stage / "index.csidx",
                        "--clusters", str(clusters)], stdout=subprocess.DEVNULL, check=True)
        lines.unlink()
    return dict(version=stage.name, metadata=checksum), len(missing)


def control(directory, action, source=None):
    with lock(directory):
        data = state(directory)
        if action == "remove":
            raw = Path(os.path.abspath(Path(source).expanduser()))
            path = str(raw.parent.resolve() / raw.name)
            if path not in data["roots"]:
                requested = Path(path)
                sources.check_local(requested)
                matches = [root for root in data["roots"] if Path(root).exists()
                           and not Path(root).is_symlink() and requested.samefile(root)]
                if len(matches) != 1:
                    raise ValueError("Specify one of the original selected sources.")
                path = matches[0]
            data["roots"].remove(path)
            if path in data["files"]:
                data["files"].remove(path)
            # Readers stop using this source before we wait for the writer.
            data["purge"] = True
        elif action == "add":
            [path] = roots_for([source], directory)
            if any(contains(Path(a), Path(b)) for root in data["roots"] for a, b in ((root, path), (path, root))):
                raise ValueError("This overlaps a source that is already selected.")
            data["roots"].append(path)
            if Path(path).is_file():
                data["files"].append(path)
        else:
            data["paused"] = action == "pause"
        save(directory, data)


def refresh(directory, collect, get_encoder, *, retry=False, purge_only=False):
    with lock(directory, writer=True):
        before = state(directory)
        cleanup(directory, before["version"])
        purge = before.get("purge", False)
        if not purge and (purge_only or (before["paused"] and not retry)):
            return None
        old = load(directory, before)
        if purge:
            allowed = {k: d for k, d in old["documents"].items() if current(d, before["roots"])}
            rows = {k: r for k, r in old["passages"].items() if r["document"] in allowed}
            new = dict(documents=allowed, passages=rows, model_id=old["model_id"])
        else:
            # A single-file grant must never expand into a directory grant.
            paths = []
            for root in before["roots"]:
                if root in before["files"] and Path(root).is_dir():
                    sources.skip(root, "selected file became a folder")
                    continue
                paths.append(root)
            new = collect(paths, get_encoder, old)
            if new["documents"] == old["documents"]:
                return None
        cache = reuse(directory / before["version"], old)
        try:
            version, count = write_generation(directory, new, cache, get_encoder)
            if not purge and not all(current(doc, before["roots"]) for doc in new["documents"].values()):
                raise ValueError("A source changed during indexing. Retry the update.")
            with lock(directory):
                latest = state(directory)
                if latest != before:
                    return None
                latest.update(version, purge=False)
                save(directory, latest)
            return count
        finally:
            cleanup(directory, state(directory)["version"])
