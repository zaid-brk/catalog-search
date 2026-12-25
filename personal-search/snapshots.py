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

import sources

ENGINE = Path(__file__).resolve().parents[1] / "build/catalog"
VERSION = re.compile(r"snapshot-[0-9a-f]{32}")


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
        raise ValueError("This index predates updates. Build a new index to watch it.")
    data = json.loads(file.read_bytes())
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
            for name in ("index.csidx", "vectors.jsonl", "passages.json", "vectors.npy"):
                (path / name).unlink(missing_ok=True)
            try:
                path.rmdir()
            except OSError as error:
                # Finder may add files that do not belong to the index.
                if error.errno != errno.ENOTEMPTY:
                    raise


def current(doc, roots):
    path = Path(doc["path"])
    if roots is not None and not any(path.is_relative_to(root) for root in roots):
        return False
    try:
        observed = sources.fingerprint(path)
        return all(observed.get(key) == value for key, value in doc.items())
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
    return {row["text"]: vec for row, vec in zip(meta["passages"].values(), vectors, strict=True)}


def write_generation(directory, metadata, cache, get_encoder):
    records = metadata["passages"]
    missing = list(dict.fromkeys(r["text"] for r in records.values() if r["text"] not in cache))
    for offset in range(0, len(missing), 32):
        batch = missing[offset:offset + 32]
        cache.update(zip(batch, get_encoder().encode(batch), strict=True))
    stage = directory / ("snapshot-" + uuid.uuid4().hex)
    stage.mkdir(mode=0o700)
    vectors = stage / "vectors.npy"
    np.save(vectors, np.asarray([cache[r["text"]] for r in records.values()], dtype=np.float32))
    metadata["vector_digest"] = digest(vectors)
    sidecar = stage / "passages.json"
    sidecar.write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
    checksum = digest(sidecar)
    if records:
        inputs = stage / "vectors.jsonl"
        with inputs.open("w") as stream:
            print(json.dumps(dict(dimensions=384, model_id=metadata["model_id"],
                                  provenance=checksum)), file=stream)
            for key, passage in records.items():
                row = dict(id=key, title="Passage", brand=passage["document"],
                           vector=cache[passage["text"]].tolist())
                print(json.dumps(row, allow_nan=False), file=stream)
        clusters = min(64, math.isqrt(len(records)))
        subprocess.run([ENGINE, "build", "--input", inputs, "--output", stage / "index.csidx",
                        "--clusters", str(clusters)], stdout=subprocess.DEVNULL, check=True)
        inputs.unlink()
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
