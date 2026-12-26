"""Offline document search. No server, downloads or generated answers."""
import argparse
from datetime import date
import hashlib
import json
from functools import lru_cache
import time
import shlex
import os
from contextlib import contextmanager, ExitStack
from pathlib import Path
import subprocess
import sys
import tempfile

import sources
import snapshots as store

os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from catalog_search.embeddings import Encoder, MODEL_NAME, model_identity
from catalog_search.worker import Worker
from catalog_search.ranking import TitleIndex, fuse_rankings, MODES, HYBRID_DEPTH

ENGINE = ROOT / "build/catalog"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
DEFAULT_MODEL = (Path.home() / ".cache/huggingface/hub" /
                 "models--sentence-transformers--all-MiniLM-L6-v2/snapshots" / REVISION)


def configuration(model):
    required = ("model.safetensors", "tokenizer.json", "config.json", "modules.json",
                "1_Pooling/config.json")
    if not all((model / name).is_file() for name in required):
        raise ValueError("Missing local MiniLM. Follow personal-search/README.md setup or pass --model.")
    files = {str(p.relative_to(model)): store.digest(p) for p in sorted(model.rglob("*"))
             if p.is_file() and p.suffix in {".json", ".safetensors", ".txt", ".bin"}}
    return dict(encoder="minilm", name=MODEL_NAME, files=files, dimensions=384,
                text_recipe="pdf-page-v1", max_seq_length=256, normalization="l2")


def load_encoder(model, config):
    return Encoder(config, model_path=str(model.resolve()), backend="sentence-transformers")


def passages(text, tokenizer, limit):
    # Preserve original character offsets even when a word splits into subwords.
    tokens = tokenizer(text, add_special_tokens=False, return_offsets_mapping=True,
                       truncation=False, verbose=False)["offset_mapping"]
    start = 0
    while start < len(tokens):
        stop = min(start + limit - 2, len(tokens))
        left = tokens[start][0]
        # A window starting inside a word can tokenize differently on its own.
        while stop > start:
            right = tokens[stop - 1][1]
            quote = text[left:right]
            if len(tokenizer(quote, truncation=False, verbose=False)["input_ids"]) <= limit:
                break
            stop -= 1
        else:
            raise ValueError("Cannot fit passage within encoder limit.")
        yield left, right, quote
        if stop == len(tokens):
            return
        start = max(start + 1, stop - 32)



def extract(source):
    return [page["text"] for page in sources.pdf_pages(source)]


def collect(paths, get_encoder, old=None):
    records, documents = {}, {}
    unchanged = {}
    if old:
        for key, row in old["passages"].items():
            doc = old["documents"][row["document"]]
            identity = (doc["identity"], doc["digest"], Path(doc["path"]).suffix.lower())
            unchanged.setdefault(identity, {})[key.split(":", 1)[1]] = row
    for path in sources.selected(paths):
        try:
            doc = sources.fingerprint(path)
            doc_id = hashlib.sha256(os.fsencode(path)).hexdigest()
            identity = (doc["identity"], doc["digest"], path.suffix.lower())
            if identity in unchanged:
                documents[doc_id] = doc
                for suffix, row in unchanged[identity].items():
                    records[f"{doc_id}:{suffix}"] = dict(row, document=doc_id)
                continue
            rows = {}
            for section, (label, text, method) in enumerate(sources.sections(path)):
                if not text.strip():
                    continue
                for left, right, quote in passages(text, get_encoder().model.tokenizer, 256):
                    location = label
                    if label.startswith("line "):
                        line = int(label.split()[1]) + text.count("\n", 0, left)
                        location = f"line {line}"
                    key = f"{doc_id}:{doc['digest']}:{section}:{left}:{right}"
                    rows[key] = dict(document=doc_id, section=section, location=location,
                                     method=method, start=left, end=right, text=quote)
                    if label.startswith("page "):
                        rows[key]["page"] = section + 1
            if not rows:
                raise ValueError("No text extracted")
            documents[doc_id] = doc
            records.update(rows)
        except (OSError, ValueError) as error:
            sources.skip(path, error)
    if not records and not old:
        raise ValueError("No text extracted from selected sources.")
    return dict(documents=documents, model_id=old["model_id"] if old else get_encoder().model_id,
                passages=records)


def build(source, directory, model, also=()):
    if directory.exists():
        raise ValueError("Choose a new index directory.")
    roots = store.roots_for([source, *also], directory)
    encoder = load_encoder(model, configuration(model))
    metadata = collect(roots, lambda: encoder)
    directory.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=directory.parent) as temp:
        stage = Path(temp)
        version, _ = store.write_generation(stage, metadata, {}, lambda: encoder)
        if not all(store.current(doc, roots) for doc in metadata["documents"].values()):
            raise ValueError("Document changed during indexing. Try again.")
        files = [root for root in roots if Path(root).is_file()]
        store.save(stage, dict(version, roots=roots, files=files, paused=False))
        stage.rename(directory)
    print(f"Indexed {len(metadata['passages'])} passages from {len(metadata['documents'])} documents.")


def update(directory, model, action, source=None, interval=2):
    store.state(directory)
    if action in ("pause", "resume", "remove"):
        store.control(directory, action, source)
        if action == "pause":
            return

    @lru_cache(maxsize=1)
    def get_encoder():
        try:
            config = configuration(model)
        except (OSError, ValueError) as error:
            raise RuntimeError(str(error)) from error
        if model_identity(config) != store.load(directory, store.state(directory))["model_id"]:
            raise RuntimeError("Model mismatch. Use the original model or reindex.")
        return load_encoder(model, config)

    # Poll synchronously. Changes during a rebuild coalesce into one next scan.
    while True:
        try:
            if store.state(directory).get("purge"):
                store.refresh(directory, collect, get_encoder, purge_only=True)
                continue
            if action == "remove":
                return
            count = store.refresh(directory, collect, get_encoder, retry=action == "retry")
            if count is not None:
                print(f"Published snapshot. Encoded {count} new passages.", flush=True)
        except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
            if action != "watch":
                raise
            get_encoder.cache_clear()
            print(f"Update failed. Will retry: {error}", file=sys.stderr, flush=True)
        if action != "watch":
            return
        time.sleep(interval)


def legacy(directory):
    data = (directory / "passages.json").read_bytes()
    meta = json.loads(data)
    if "documents" not in meta:
        path = Path(meta["source"])
        doc = sources.fingerprint(path)
        if doc["digest"] != meta["document_id"]:
            raise ValueError("PDF changed. Reindex before continuing.")
        meta["documents"] = {"": doc}
        for row in meta["passages"].values():
            row.update(document="", section=row["page"] - 1, method="text",
                       location=f"page {row['page']}")
    return meta, hashlib.sha256(data).hexdigest()


@contextmanager
def read_index(directory):
    with ExitStack() as stack:
        managed = (directory / "state.json").exists()
        with store.lock(directory, shared=True) if managed else ExitStack():
            if managed:
                control = store.state(directory)
                base = directory / control["version"]
                meta = store.load(directory, control)
                meta["_directory"] = directory
                meta["_version"] = control["version"]
                checksum = control["metadata"]
            else:
                base = directory
                meta, checksum = legacy(directory)
            worker = None
            if meta["passages"]:
                worker = stack.enter_context(Worker(ENGINE, base / "index.csidx"))
                info = worker.request({"info": True})
                if info["provenance"] != checksum or info["model_id"] != meta["model_id"]:
                    raise ValueError("Index and passage metadata do not match.")
        yield meta, worker


def live_documents(meta, candidates=None):
    roots = None
    if "_directory" in meta:
        control = store.state(meta["_directory"])
        roots = control["roots"]
    documents = meta["documents"]
    return {key for key in (documents if candidates is None else candidates)
            if store.current(documents[key], roots)}


def live_hits(meta, hits):
    live = live_documents(meta, {row["document"] for row in hits})
    return [row for row in hits if row["document"] in live]


def grouped(hits, records, limit):
    picked = []
    for hit in hits:
        row = records[hit["id"]]
        if any(row["document"] == old["document"] and row["section"] == old["section"]
               and row["start"] < old["end"] and row["end"] > old["start"] for old in picked):
            continue
        picked.append(dict(row, id=hit["id"]))
        if len(picked) == limit:
            break
    return picked


def rank(meta, worker, question, encoder, mode="semantic", strategy="exact", probes=2, limit=3, **filters):
    if not question.strip():
        raise ValueError("Enter a question.")
    documents, records = meta["documents"], meta["passages"]
    allowed = sources.eligible(documents, **filters) & live_documents(meta)
    if not allowed:
        return []
    if mode != "semantic":
        keywords = TitleIndex(dict(id=key, title=row["text"], brand="", color="")
                              for key, row in records.items() if row["document"] in allowed)
        hits, _ = keywords.search(question, HYBRID_DEPTH)
    if mode != "keyword":
        if encoder.model_id != meta["model_id"]:
            raise ValueError("Model mismatch. Use the original model or reindex.")
        vector = encoder.encode([question])[0].tolist()
        semantic = []
        # Reuse the C++ posting list filter for each eligible document. Scores
        # are cosine similarities in a single index, so they can be merged.
        for doc in ([""] if len(allowed) == len(documents) else sorted(allowed)):
            result = worker.request(dict(strategy=strategy, probes=probes, brand=doc,
                                         k=HYBRID_DEPTH, vector=vector, model_id=encoder.model_id))
            semantic.extend(result["hits"])
        semantic.sort(key=lambda h: (-h["score"], h["row"]))
        semantic = semantic[:HYBRID_DEPTH]
        hits = semantic if mode == "semantic" else fuse_rankings(hits, semantic, HYBRID_DEPTH)
    return live_hits(meta, grouped(hits, records, limit))


def search(directory, model, question, mode, **options):
    with read_index(directory) as (meta, worker):
        if len(meta["documents"]) == 1 and not live_documents(meta):
            raise ValueError("Document or PDF changed or missing. Retry indexing.")
        encoder = None
        if mode != "keyword":
            config = configuration(model)
            if model_identity(config) != meta["model_id"]:
                raise ValueError("Model mismatch. Use the original model or reindex.")
            encoder = load_encoder(model, config)
        hits = rank(meta, worker, question, encoder, mode=mode, **options)
        with store.lock(directory, shared=True) if "_directory" in meta else ExitStack():
            display(directory, meta, live_hits(meta, hits))


def token_for(key):
    return "hit-" + hashlib.sha256(key.encode()).hexdigest()[:24]


def display(directory, meta, hits):
    if not hits:
        print("No matches.")
    for number, row in enumerate(hits, 1):
        path = Path(meta["documents"][row["document"]]["path"])
        method = " (OCR)" if row["method"] == "ocr" else ""
        print(f"{number}. {path.name}, {row['location']}{method}  [{path.parent}]")
        print(row["text"])
        print(shlex.join([sys.executable, __file__, "open", str(directory), token_for(row["id"])]), "\n")
    sys.stdout.flush()


def explicit_source(value):
    if not value.strip():
        raise argparse.ArgumentTypeError("Choose an explicit source path.")
    return value


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    actions = parser.add_subparsers(dest="action", required=True)
    index = actions.add_parser("index")
    index.add_argument("source", type=explicit_source)
    index.add_argument("directory", type=Path)
    index.add_argument("--also", type=explicit_source, action="append", default=[])
    query = actions.add_parser("search")
    query.add_argument("directory", type=Path)
    query.add_argument("question")
    query.add_argument("--mode", choices=MODES, default="semantic")
    query.add_argument("--strategy", choices=["exact", "ivf"], default="exact")
    query.add_argument("--probes", type=int, default=2)
    query.add_argument("--folder", type=lambda value: Path(explicit_source(value)))
    query.add_argument("--type", dest="kind", choices=sorted(sources.FORMATS))
    query.add_argument("--since", type=date.fromisoformat)
    query.add_argument("--until", type=date.fromisoformat)
    viewer = actions.add_parser("open")
    viewer.add_argument("directory", type=Path)
    viewer.add_argument("target")
    for command in ("watch", "pause", "resume", "retry", "remove"):
        control = actions.add_parser(command)
        control.add_argument("directory", type=Path)
        if command == "remove":
            control.add_argument("source", type=explicit_source)
        if command == "watch":
            control.add_argument("--interval", type=int, default=2)
    args = parser.parse_args()
    if args.action in ("watch", "pause", "resume", "retry", "remove"):
        interval = getattr(args, "interval", 2)
        if interval < 1:
            parser.error("Watch interval must be at least one second.")
        return update(args.directory, args.model, args.action, getattr(args, "source", None), interval)
    if args.action == "index":
        build(args.source, args.directory, args.model, args.also)
    elif args.action == "search":
        search(args.directory, args.model, args.question, args.mode, strategy=args.strategy,
               probes=args.probes, folder=args.folder, kind=args.kind, since=args.since,
               until=args.until)
    else:
        with read_index(args.directory) as (meta, _):
            rows = list(meta["passages"].values())
            if args.target.startswith("hit-"):
                row = next((r for key, r in meta["passages"].items()
                            if token_for(key) == args.target), None)
                if "_directory" not in meta and args.target[4:].isdigit():
                    index = int(args.target[4:]) - 1
                    row = rows[index] if 0 <= index < len(rows) else None
            else:
                page = int(args.target)
                row = next((r for r in rows if r.get("page") == page), None)
                if len(meta["documents"]) != 1:
                    raise ValueError("Use the hit ID printed by search.")
            if row is None or row["document"] not in live_documents(meta):
                raise ValueError("No indexed passage on this page.")
            path = Path(meta["documents"][row["document"]]["path"])
        sources.open_section(path, row)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, KeyError) as error:
        sys.exit(f"Personal search: {error}")
