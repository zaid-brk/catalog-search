"""Offline document search. No server, downloads or generated answers."""
import argparse
from datetime import date
import hashlib
import json
import math
import shlex
import os
from contextlib import contextmanager
from pathlib import Path
import subprocess
import sys
import tempfile

import sources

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


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def configuration(model):
    required = ("model.safetensors", "tokenizer.json", "config.json", "modules.json",
                "1_Pooling/config.json")
    if not all((model / name).is_file() for name in required):
        raise ValueError("Missing local MiniLM. Follow personal-search/README.md setup or pass --model.")
    files = {str(p.relative_to(model)): digest(p) for p in sorted(model.rglob("*"))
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


def collect(paths, encoder):
    records, documents = {}, {}
    for path in sources.selected(paths):
        try:
            doc = sources.fingerprint(path)
            doc_id = hashlib.sha256(os.fsencode(path)).hexdigest()
            rows = {}
            for section, (label, text, method) in enumerate(sources.sections(path)):
                if not text.strip():
                    continue
                for left, right, quote in passages(text, encoder.model.tokenizer, 256):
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
    if not records:
        raise ValueError("No text extracted from selected sources.")
    return dict(documents=documents, model_id=encoder.model_id, passages=records)


def validate(documents):
    for doc in documents.values():
        try:
            if sources.fingerprint(Path(doc["path"])) == doc:
                continue
        except (OSError, ValueError):
            pass
        raise ValueError("Document or PDF changed or missing. Reindex before continuing.")


def build(source, directory, model, also=()):
    if directory.exists():
        raise ValueError("Choose a new index directory.")
    encoder = load_encoder(model, configuration(model))
    metadata = collect([source, *also], encoder)
    records = metadata["passages"]
    directory.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=directory.parent) as temp:
        stage = Path(temp)
        sidecar = stage / "passages.json"
        sidecar.write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
        inputs = stage / "vectors.jsonl"
        with inputs.open("w") as stream:
            print(json.dumps(dict(dimensions=384, model_id=encoder.model_id,
                                  provenance=digest(sidecar))), file=stream)
            keys = list(records)
            for i in range(0, len(keys), 32):
                batch = keys[i:i + 32]
                vectors = encoder.encode([records[key]["text"] for key in batch])
                for key, vector in zip(batch, vectors, strict=True):
                    row = dict(id=key, title="Passage", brand=records[key]["document"],
                               vector=vector.tolist())
                    print(json.dumps(row, allow_nan=False), file=stream)
        clusters = min(64, math.isqrt(len(records)))
        subprocess.run([ENGINE, "build", "--input", inputs, "--output", stage / "index.csidx",
                        "--clusters", str(clusters)], stdout=subprocess.DEVNULL, check=True)
        inputs.unlink()
        validate(metadata["documents"])
        stage.rename(directory)
    print(f"Indexed {len(records)} passages from {len(metadata['documents'])} documents.")


@contextmanager
def read_index(directory):
    data = (directory / "passages.json").read_bytes()
    meta = json.loads(data)
    with Worker(ENGINE, directory / "index.csidx") as worker:
        info = worker.request({"info": True})
        if (info["provenance"] != hashlib.sha256(data).hexdigest()
                or info["model_id"] != meta["model_id"]):
            raise ValueError("Index and passage metadata do not match.")
        if "documents" not in meta:
            # Read the original single-PDF format without rewriting the saved index.
            path = Path(meta["source"])
            doc = sources.fingerprint(path)
            if doc["digest"] != meta["document_id"]:
                raise ValueError("PDF changed. Reindex before continuing.")
            meta["documents"] = {"": doc}
            for row in meta["passages"].values():
                row.update(document="", section=row["page"] - 1, method="text",
                           location=f"page {row['page']}")
        validate(meta["documents"])
        yield meta, worker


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


def rank(meta, worker, question, encoder, mode="semantic", strategy="exact", probes=2, **filters):
    if not question.strip():
        raise ValueError("Enter a question.")
    documents, records = meta["documents"], meta["passages"]
    allowed = sources.eligible(documents, **filters)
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
    return grouped(hits, records, 3)


def search(directory, model, question, mode, **options):
    with read_index(directory) as (meta, worker):
        encoder = None
        if mode != "keyword":
            config = configuration(model)
            if model_identity(config) != meta["model_id"]:
                raise ValueError("Model mismatch. Use the original model or reindex.")
            encoder = load_encoder(model, config)
        hits = rank(meta, worker, question, encoder, mode=mode, **options)
        if not hits:
            print("No matches.")
        for number, row in enumerate(hits, 1):
            path = Path(meta["documents"][row["document"]]["path"])
            method = " (OCR)" if row["method"] == "ocr" else ""
            print(f"{number}. {path.name}, {row['location']}{method}  [{path.parent}]")
            print(row["text"])
            token = list(meta["passages"]).index(row["id"]) + 1
            print(shlex.join([sys.executable, __file__, "open", str(directory), f"hit-{token}"]), "\n")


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
    args = parser.parse_args()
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
                index = int(args.target[4:]) - 1
                row = rows[index] if 0 <= index < len(rows) else None
            else:
                page = int(args.target)
                row = next((r for r in rows if r.get("page") == page), None)
                if len(meta["documents"]) != 1:
                    raise ValueError("Use the hit ID printed by search.")
            if row is None:
                raise ValueError("No indexed passage on this page.")
            path = Path(meta["documents"][row["document"]]["path"])
        sources.open_section(path, row)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, KeyError) as error:
        sys.exit(f"Personal search: {error}")
