"""One local text PDF per index. No server, downloads or generated answers."""
import argparse
import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path
import subprocess
import sys
import tempfile

os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from catalog_search.embeddings import Encoder, MODEL_NAME, model_identity
from catalog_search.worker import Worker

PDF = ROOT / "build/personal-pdf"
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
    result = subprocess.run([PDF, "extract", source], capture_output=True)
    if result.returncode:
        if b"Protected PDF" in result.stderr:
            raise ValueError("Protected PDF is not supported.")
        raise ValueError("Cannot read PDF.")
    pages = json.loads(result.stdout)
    if not any(page.strip() for page in pages):
        raise ValueError("No text extracted. Scanned or blank PDFs need a text layer.")
    return pages


def build(source, directory, model):
    if directory.exists():
        raise ValueError("Choose a new index directory.")
    source = source.resolve(strict=True)
    doc_id = digest(source)
    pages = extract(source)
    config = configuration(model)
    encoder = load_encoder(model, config)
    records = {}
    for page, text in enumerate(pages, 1):
        for start, end, quote in passages(text, encoder.model.tokenizer, config["max_seq_length"]):
            key = f"{doc_id}:{page}:{start}:{end}"
            records[key] = dict(page=page, start=start, end=end, text=quote)
    if not records:
        raise ValueError("No text extracted.")
    metadata = dict(source=str(source), document_id=doc_id, model_id=encoder.model_id,
                    passages=records)
    directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory.parent) as temp:
        stage = Path(temp)
        sidecar = stage / "passages.json"
        sidecar.write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
        inputs = stage / "vectors.jsonl"
        with inputs.open("w") as stream:
            print(json.dumps(dict(dimensions=config["dimensions"], model_id=encoder.model_id,
                                  provenance=digest(sidecar))), file=stream)
            keys = list(records)
            for i in range(0, len(keys), 32):
                batch = keys[i:i + 32]
                vectors = encoder.encode([records[key]["text"] for key in batch])
                for key, vector in zip(batch, vectors, strict=True):
                    print(json.dumps(dict(id=key, title="Passage", vector=vector.tolist()),
                                     allow_nan=False), file=stream)
        subprocess.run([ENGINE, "build", "--input", inputs, "--output", stage / "index.csidx",
                        "--clusters", "1"], stdout=subprocess.DEVNULL, check=True)
        inputs.unlink()
        if digest(source) != doc_id:
            raise ValueError("PDF changed during indexing. Try again.")
        stage.rename(directory)
    print(f"Indexed {len(records)} passages from {len(pages)} pages.")


@contextmanager
def read_index(directory):
    sidecar = directory / "passages.json"
    data = sidecar.read_bytes()
    meta = json.loads(data)
    source = Path(meta["source"])
    if not source.is_file() or digest(source) != meta["document_id"]:
        raise ValueError("PDF changed or missing. Reindex before continuing.")
    with Worker(ENGINE, directory / "index.csidx") as worker:
        info = worker.request({"info": True})
        if (info["provenance"] != hashlib.sha256(data).hexdigest()
                or info["model_id"] != meta["model_id"]):
            raise ValueError("Index and passage metadata do not match.")
        yield meta, worker


def search(directory, model, question):
    if not question.strip():
        raise ValueError("Enter a question.")
    with read_index(directory) as (meta, worker):
        config = configuration(model)
        if model_identity(config) != meta["model_id"]:
            raise ValueError("Model mismatch. Use the original model or reindex.")
        encoder = load_encoder(model, config)
        vector = encoder.encode([question])[0].tolist()
        hits = worker.request(dict(strategy="exact", k=3, vector=vector,
                                   model_id=encoder.model_id))["hits"]
    for rank, hit in enumerate(hits, 1):
        passage = meta["passages"][hit["id"]]
        print(f"{rank}. {Path(meta['source']).name}, page {passage['page']}")
        print(passage["text"], "\n")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    actions = parser.add_subparsers(dest="action", required=True)
    index = actions.add_parser("index")
    index.add_argument("pdf", type=Path)
    index.add_argument("directory", type=Path)
    query = actions.add_parser("search")
    query.add_argument("directory", type=Path)
    query.add_argument("question")
    viewer = actions.add_parser("open")
    viewer.add_argument("directory", type=Path)
    viewer.add_argument("page", type=int)
    args = parser.parse_args()
    if args.action == "index":
        build(args.pdf, args.directory, args.model)
    elif args.action == "search":
        search(args.directory, args.model, args.question)
    else:
        with read_index(args.directory) as (meta, _):
            if not any(row["page"] == args.page for row in meta["passages"].values()):
                raise ValueError("No indexed passage on this page.")
        os.execl(PDF, str(PDF), "open", meta["source"], str(args.page))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, KeyError) as error:
        sys.exit(f"Personal search: {error}")
