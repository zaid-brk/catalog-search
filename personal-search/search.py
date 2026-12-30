"""Find documents and passages offline. No server, downloads or generated answers."""
import argparse
from collections import Counter
import contextlib
from datetime import date
from functools import lru_cache
import hashlib
import io
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time

import numpy as np

import chunks
import discover
import grounding
import lexical
import models
import snapshots as store
import sources

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from catalog_search.embeddings import model_identity
from catalog_search.ranking import MODES
from catalog_search.worker import Worker

ENGINE = ROOT / "build/catalog"
DEFAULT_MODEL = models.DEFAULT
DEPTH = 300


@lru_cache(maxsize=4)
def file_digest(path, signature):
    return store.digest(path)


def configuration(model):
    if not all((model / name).is_file() for name in models.FILES):
        raise ValueError("Missing local MiniLM. Follow personal-search/README.md setup or pass --model.")
    files = {name: file_digest(model / name, tuple(sources.signature((model / name).stat())))
             for name in models.FILES}
    return dict(encoder="minilm", name=models.NAME, files=files, dimensions=384,
                text_recipe="headings-v2", max_seq_length=256, normalization="l2")


def load_encoder(model, config):
    return models.Encoder(model.resolve(), model_identity(config))


def describe(path, roots, parts):
    """Searchable facts about a document that its passages do not state."""
    root = next(Path(r) for r in roots if path.is_relative_to(r))
    base = root.parent if path != root else path.parent
    text = "\n".join(part.text for part in parts)
    title = next((names for part in parts for _, names in part.headings if names), "").split(" > ")[0]
    if not title:
        title = next((line.strip() for line in text.splitlines() if len(line.strip()) > 3), "")[:100]
    return dict(kind=sources.kind_of(path), name=str(path.relative_to(base)), title=title,
                slides=sum(part.slide for part in parts) * 2 > len(parts), sketch=discover.sketch(text))


def extract(path, doc_id, doc, roots, encoder):
    rows = {}
    try:
        parts = list(sources.sections(path))
    except (OSError, ValueError):
        raise
    except Exception as error:
        # Parsers fail in many ways on damaged files. One file must not stop the rest.
        raise ValueError(f"Damaged file ({type(error).__name__})") from error
    doc.update(describe(path, roots, parts))
    for section, part in enumerate(parts):
        for left, right in chunks.windows(part.text, encoder.offsets(part.text)):
            quote = part.text[left:right]
            headings = chunks.headings_at(part.headings, left)
            context = " > ".join(dict.fromkeys(filter(None, [doc["title"], *headings.split(" > ")])))
            if quote.startswith(context):
                context = ""
            rows[f"{doc_id}:{doc['digest'][:16]}:{section}:{left}:{right}"] = dict(
                document=doc_id, section=section, location=chunks.location(part.location, part.text, left),
                method=part.method, start=left, end=right, text=quote, context=encoder.shorten(context))
    if not rows:
        raise ValueError("No text extracted")
    return rows


def collect(paths, get_encoder, old=None):
    records, documents = {}, {}
    previous, renamed = {}, {}
    if old:
        for key, row in old["passages"].items():
            previous.setdefault(row["document"], {})[key] = row
        for key, doc in old["documents"].items():
            renamed[doc["identity"], doc["digest"], doc["kind"]] = key
    chosen = list(sources.selected(paths))
    for number, path in enumerate(chosen, 1):
        sources.progress("read", number, len(chosen))
        try:
            doc_id = hashlib.sha256(os.fsencode(path)).hexdigest()[:24]
            known = old and old["documents"].get(doc_id)
            if known and store.current(known, paths):
                documents[doc_id] = known
                records.update(previous[doc_id])
                continue
            doc = sources.fingerprint(path)
            source = renamed.get((doc["identity"], doc["digest"], sources.kind_of(path)))
            if source:
                # Same content under a new name or date. Keep passages and vectors.
                root = next(Path(r) for r in paths if path.is_relative_to(r))
                name = str(path.relative_to(root.parent if path != root else path.parent))
                documents[doc_id] = {**old["documents"][source], **doc, "name": name}
                records.update({f"{doc_id}:{key.split(':', 1)[1]}": dict(row, document=doc_id)
                                for key, row in previous[source].items()})
                continue
            rows = extract(path, doc_id, doc, paths, get_encoder())
            documents[doc_id] = doc
            records.update(rows)
        except (OSError, ValueError) as error:
            sources.skip(path, error)
    if not records and not old:
        names = ", ".join(Path(path).name for path in paths)
        denied = ", ".join(Path(path).name for path in paths if sources.denied(Path(path)))
        if denied:
            raise ValueError(f"No permission to read {denied}. Allow it in System Settings, Privacy & Security, Files and Folders.")
        if not chosen:
            raise ValueError(f"Nothing to search in {names}. Supported files are {sources.READS}.")
        raise ValueError(f"No text could be read from {names}.")
    return dict(documents=documents, model_id=old["model_id"] if old else get_encoder().model_id,
                passages=records)


def build(source, directory, model, also=()):
    if directory.exists():
        raise ValueError("Choose a new index directory.")
    roots = store.roots_for([source, *also], directory)
    encoder = load_encoder(model, configuration(model))
    metadata = collect(roots, lambda: encoder)
    directory.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=directory.parent, prefix=f".{directory.name}-") as temp:
        stage = Path(temp)
        version, _ = store.write_generation(stage, metadata, {}, lambda: encoder)
        if not all(store.current(doc, roots) for doc in metadata["documents"].values()):
            raise ValueError("Document changed during indexing. Try again.")
        files = [root for root in roots if Path(root).is_file()]
        store.save(stage, dict(version, format=store.FORMAT, roots=roots, files=files, paused=False))
        stage.rename(directory)
    print(f"Indexed {len(metadata['passages'])} passages from {len(metadata['documents'])} documents.")


def update(directory, model, action, source=None, interval=2):
    store.state(directory)
    if action in ("pause", "resume", "remove", "add"):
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

    shown = ""
    # Poll synchronously. Changes during a rebuild coalesce into one next scan.
    while True:
        try:
            if store.state(directory).get("purge"):
                store.refresh(directory, collect, get_encoder, purge_only=True)
                continue
            if action == "remove":
                return
            notes = io.StringIO()
            try:
                with contextlib.redirect_stderr(notes):
                    count = store.refresh(directory, collect, get_encoder, retry=action in ("retry", "update", "add"))
            finally:
                # Watching repeats the scan, so only show skipped files when the list changes.
                if notes.getvalue() != shown:
                    shown = notes.getvalue()
                    print(shown, end="", file=sys.stderr, flush=True)
            if count is not None:
                print(f"Published snapshot. Encoded {count} new passages.", flush=True)
            elif action == "update":
                print("Already up to date.")
        except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
            if action != "watch":
                raise
            get_encoder.cache_clear()
            print(f"Update failed. Will retry: {error}", file=sys.stderr, flush=True)
        if action != "watch":
            return
        time.sleep(interval)


class Session:
    """Keep one index, engine worker and encoder loaded between queries.

    Every query rereads the control file, so new snapshots load and removed
    sources disappear without a restart.
    """

    def __init__(self, directory, model=DEFAULT_MODEL, encoder=None):
        self.directory, self.model, self.encoder = Path(directory), model, encoder
        self.version = self.worker = None
        self.refresh()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        worker, self.worker = self.worker, None
        if worker:
            try:
                worker.close()
            except (OSError, RuntimeError):
                # Ctrl-C in a terminal reaches the worker too. It only reads, so nothing is lost.
                worker.process.kill()
                worker.process.wait()

    def refresh(self):
        control = store.state(self.directory)
        if self.worker and self.worker.process.poll() is not None:
            self.version = None
        if control["version"] != self.version:
            with store.lock(self.directory, shared=True):
                control = store.state(self.directory)
                base = self.directory / control["version"]
                meta = store.load(self.directory, control)
                file = base / "keywords.npz"
                if store.digest(file) != meta["keyword_digest"]:
                    raise ValueError("Keyword index does not match snapshot.")
                with np.load(file, allow_pickle=False) as data:
                    keywords = lexical.Keywords({name: data[name] for name in data.files})
                self.close()
                self.version = None
                if meta["passages"]:
                    self.worker = Worker(ENGINE, base / "index.csidx")
                    info = self.worker.request({"info": True})
                    if info["provenance"] != control["metadata"] or info["model_id"] != meta["model_id"]:
                        raise ValueError("Index and passage metadata do not match.")
            self.meta, self.catalog = meta, discover.Catalog(meta, keywords)
            self.version = control["version"]
        self.roots = control["roots"]
        return control

    def get_encoder(self):
        if self.encoder is None:
            config = configuration(self.model)
            if model_identity(config) != self.meta["model_id"]:
                raise ValueError("Model mismatch. Use the original model or reindex.")
            self.encoder = load_encoder(self.model, config)
        if self.encoder.model_id != self.meta["model_id"]:
            raise ValueError("Model mismatch. Use the original model or reindex.")
        return self.encoder

    def live(self, key):
        """Check permissions and revision again for one document."""
        doc = self.meta["documents"].get(key)
        return doc is not None and store.current(doc, self.roots)

    def allowed(self, **filters):
        keys = sources.eligible(self.meta["documents"], **filters)
        return np.array([key in keys and store.permitted(doc, self.roots)
                         for key, doc in self.meta["documents"].items()], dtype=bool)

    def vector_scores(self, words, allowed, strategy, probes):
        """Cosine similarity from the C++ engine. Passages it did not return get its lowest score."""
        catalog, count = self.catalog, int(allowed.sum())
        vector = self.get_encoder().query(words).tolist()
        # The engine filters one document at a time. For larger selections take
        # its deepest list and drop the rest here.
        if count == len(allowed):
            names, k = [""], DEPTH
        elif count <= 40:
            names, k = [catalog.docs[i] for i in np.flatnonzero(allowed)], DEPTH
        else:
            names, k = [""], 1000
        scores = np.full(len(catalog.rows), -1, dtype=np.float32)
        try:
            for name in names:
                for hit in self.worker.request(dict(strategy=strategy, probes=probes, brand=name, k=k, vector=vector,
                                                    model_id=self.encoder.model_id))["hits"]:
                    scores[hit["row"]] = hit["score"]
        except BaseException:
            # A reply may still be on its way. Start a new worker for the next query.
            self.version = None
            self.close()
            raise
        found = scores > -1
        scores[~found] = scores[found].min(initial=0.2) - 0.02
        return scores

    def score(self, text, mode="hybrid", strategy="exact", probes=2, **filters):
        self.refresh()
        catalog = self.catalog
        real = {} if mode == "keyword" else dict(real=self.get_encoder().common)
        query = discover.understand(text, catalog.keywords, catalog.known, **real)
        allowed = self.allowed(**filters)
        if not allowed.any() or not catalog.rows:
            return query, allowed, None, None
        if mode == "keyword":
            similarity = np.zeros(len(catalog.rows), dtype=np.float32)
        else:
            similarity = self.vector_scores(query.words, allowed, strategy, probes)
        if mode == "semantic":
            query = query._replace(terms=[])
        passages, features = catalog.features(query, similarity, allowed)
        # A source may have been removed while the query was running.
        self.roots = store.state(self.directory)["roots"]
        return query, allowed, passages, features

    def find(self, text, limit=5, **options):
        """Rank documents. Near copies are folded into the best ranked one."""
        query, allowed, passages, features = self.score(text, **options)
        found = []
        if passages is None:
            return query, found
        catalog = self.catalog
        scores = np.where(allowed, discover.combine(features), -np.inf)
        matched = (features["spread"] > 0) | (features["named"] > 0) | (options.get("mode") != "keyword")
        for i in np.argsort(-scores, kind="stable"):
            if not allowed[i]:
                break
            doc = catalog.info[i]
            original = next((item for item in found if discover.similar(item["info"]["sketch"], doc["sketch"])), None)
            if original is None and len(found) == limit:
                break
            if not matched[i] or not self.live(catalog.docs[i]):
                continue
            if original:
                if len(original["copies"]) < 5:
                    original["copies"].append(dict(info=doc, exact=doc["digest"] == original["info"]["digest"]))
                continue
            rows = np.flatnonzero(catalog.owner == i)
            best = rows[np.argsort(-passages[rows], kind="stable")[:3]]
            signals = {name: float(value[i]) for name, value in features.items()}
            found.append(dict(document=catalog.docs[i], info=doc, score=float(scores[i]), copies=[], features=signals,
                              # Keyword mode lists only files with a matching word, so there is nothing to warn about.
                              close=options.get("mode") == "keyword" or discover.close(query, signals),
                              passages=[dict(catalog.rows[r], id=catalog.ids[r]) for r in best]))
        return query, found

    def search(self, text, limit=5, per_document=3, **options):
        """Rank passages, using document evidence to order otherwise similar text."""
        query, allowed, passages, features = self.score(text, **options)
        if passages is None:
            return query, []
        catalog = self.catalog
        support = 0.25 * (discover.combine(features) - features["best"])
        order = np.argsort(-(passages + support[catalog.owner]), kind="stable")
        picked, counts, live, seen = [], Counter(), {}, []
        for r in order[:max(500, limit * 20)]:
            row = catalog.rows[r]
            key = row["document"]
            if not allowed[catalog.owner[r]] or counts[key] >= per_document:
                continue
            if options.get("mode") == "keyword" and passages[r] <= 0:
                break
            if any(key == old["document"] and row["section"] == old["section"] and
                   row["start"] < old["end"] and row["end"] > old["start"] for old in picked):
                continue
            words = grounding.terms(row["text"]), grounding.values(row["text"])
            if any(repeated(words, old) for old in seen):
                continue
            if key not in live:
                live[key] = self.live(key)
            if live[key]:
                picked.append(dict(row, id=catalog.ids[r], score=float(passages[r])))
                counts[key] += 1
                seen.append(words)
                if len(picked) == limit:
                    break
        return query, picked

    def valid(self, version, keys):
        """True when the snapshot, permissions and files behind an answer are unchanged."""
        control = store.state(self.directory)
        self.roots = control["roots"]
        return control["version"] == version and all(self.live(key) for key in keys)

    def resolve(self, token):
        for key, row in self.meta["passages"].items():
            if token_for(key) == token:
                if not self.live(row["document"]):
                    break
                return Path(self.meta["documents"][row["document"]]["path"]), row
        raise ValueError("This result changed or was removed. Search again.")


def repeated(new, old):
    """True for another copy of a passage. Different numbers or dates always count as new."""
    if new[1] != old[1]:
        return False
    return new[0] == old[0] or min(len(new[0]), len(old[0])) >= 20 and (
        len(new[0] & old[0]) >= 0.85 * min(len(new[0]), len(old[0])))


def token_for(key):
    return "hit-" + hashlib.sha256(key.encode()).hexdigest()[:24]


def printable(text):
    return "".join(c if c.isprintable() else " " for c in text)


def excerpt(text, terms, width=260):
    """The part of a passage with the most query words, on one line."""
    text = " ".join(printable(text).split())
    if len(text) <= width:
        return text
    marks = [m.start() for m in lexical.WORD.finditer(text) if lexical.stem(m[0].lower()) in terms]
    start = max(marks, key=lambda s: (sum(s <= m < s + width - 30 for m in marks), -s), default=0)
    start = 0 if start < 60 else text.rfind(" ", 0, start - 30) + 1
    end = len(text) if start + width >= len(text) else text.rfind(" ", start, start + width)
    return ("..." if start else "") + text[start:end] + ("..." if end < len(text) else "")


def home(path):
    path = str(path)
    return printable(path.replace(str(Path.home()), "~", 1))


def reasons(query, item):
    found = set(lexical.tokens(" ".join(row["text"] + " " + row["context"] for row in item["passages"])))
    named = set(lexical.tokens(item["info"]["name"]))
    why = []
    words = [w for w in lexical.WORD.findall(query.words) if lexical.stem(w.lower()) not in lexical.STOP]
    in_name = [w for w in dict.fromkeys(words) if lexical.stem(w.lower()) in named]
    in_text = [w for w in dict.fromkeys(words) if lexical.stem(w.lower()) in found]
    if in_name:
        why.append("name or folder has " + ", ".join(in_name))
    if in_text:
        why.append("text has " + ", ".join(in_text))
    if item["features"]["period"] >= 1:
        why.append("modified in that period")
    return "; ".join(why) or "similar meaning"


def open_command(directory, row):
    return shlex.join([sys.executable, __file__, "open", str(directory), token_for(row["id"])])


def show_query(query):
    if query and query.corrected:
        print("Also tried: " + ", ".join(f"{a} as {b}" for a, b in query.corrected.items()))


def show_documents(directory, query, found, commands=True):
    show_query(query)
    if not found:
        print("No matches.")
    elif not any(item["close"] for item in found):
        print("No close match. These are the nearest:")
    for number, item in enumerate(found, 1):
        doc, row = item["info"], item["passages"][0]
        path = Path(doc["path"])
        day = date.fromtimestamp(doc["modified"] / 1e9)
        print(f"{number}. {printable(path.name)}  [{home(path.parent)}]  {day:%b} {day.day}, {day.year}")
        print(f"   {row['location']}: {excerpt(row['text'], query.terms)}")
        print(f"   Why: {reasons(query, item)}")
        for copy in item["copies"]:
            print(f"   {'Same file' if copy['exact'] else 'Similar'}: {home(copy['info']['path'])}")
        if commands:
            print("   " + open_command(directory, row))
        print()
    sys.stdout.flush()


def show_passages(directory, session, query, hits, commands=True):
    show_query(query)
    if not hits:
        print("No matches.")
    for number, row in enumerate(hits, 1):
        path = Path(session.meta["documents"][row["document"]]["path"])
        method = " (OCR)" if row["method"] == "ocr" else ""
        print(f"{number}. {printable(path.name)}, {row['location']}{method}  [{home(path.parent)}]")
        print("\n".join(printable(line) for line in row["text"].splitlines()))
        if commands:
            print(open_command(directory, row))
        print()
    sys.stdout.flush()


def explicit_source(value):
    if not value.strip():
        raise argparse.ArgumentTypeError("Choose an explicit source path.")
    return value


def add_filters(parser):
    parser.add_argument("--folder", type=lambda value: Path(explicit_source(value)))
    parser.add_argument("--type", dest="kind", choices=sorted(sources.FORMATS - {"htm"}))
    parser.add_argument("--since", type=date.fromisoformat)
    parser.add_argument("--until", type=date.fromisoformat)


def filters_of(args):
    return dict(folder=args.folder, kind=args.kind, since=args.since, until=args.until)


HELP = """Type what you remember. Files are listed unless it reads like a question.
/find, /search or /ask before the text picks the mode. A number opens that result. /quit exits."""


def interactive(directory, model, generate=None):
    """Answer queries from one warm process that ends with the terminal."""
    import ask
    rows = []
    print(HELP)
    with Session(directory, model) as session:
        session.get_encoder()
        while True:
            try:
                line = input("\n> ").strip()
            except EOFError:
                return
            if not line:
                continue
            if line in ("/quit", "/exit"):
                return
            try:
                if line.isdigit():
                    if not 1 <= int(line) <= len(rows):
                        print("No result with that number.")
                        continue
                    subprocess.Popen([sys.executable, __file__, "open", str(directory),
                                      token_for(rows[int(line) - 1]["id"])], stdout=subprocess.DEVNULL)
                    continue
                command, _, text = line.partition(" ")
                if command not in ("/find", "/search", "/ask"):
                    if line.startswith("/"):
                        print(HELP)
                        continue
                    command, text = "/" + discover.intent(line), line
                if command == "/ask":
                    rows = ask.show(session, text, commands=False)
                elif command == "/find":
                    query, found = session.find(text)
                    rows = [item["passages"][0] for item in found]
                    show_documents(directory, query, found, commands=False)
                else:
                    query, rows = session.search(text)
                    show_passages(directory, session, query, rows, commands=False)
            except KeyboardInterrupt:
                print("Cancelled.")
            except (OSError, ValueError, RuntimeError) as error:
                print(f"Personal search: {error}")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    actions = parser.add_subparsers(dest="action", required=True)
    index = actions.add_parser("index", help="build a new index from selected files or folders")
    index.add_argument("source", type=explicit_source)
    index.add_argument("directory", type=Path)
    index.add_argument("--also", type=explicit_source, action="append", default=[])
    for name, about in [("find", "list documents that match a description"),
                        ("search", "list matching passages"), ("ask", "answer from cited passages")]:
        query = actions.add_parser(name, help=about)
        query.add_argument("directory", type=Path)
        query.add_argument("question")
        add_filters(query)
        if name != "ask":
            query.add_argument("--mode", choices=MODES, default="hybrid")
            query.add_argument("--strategy", choices=["exact", "ivf"], default="exact")
            query.add_argument("--probes", type=int, default=2)
            query.add_argument("--limit", type=int, default=5)
    actions.add_parser("session", help="keep the model loaded and take many queries").add_argument("directory", type=Path)
    actions.add_parser("serve", help="answer JSON requests from an app").add_argument("directory", type=Path)
    viewer = actions.add_parser("open", help="open a result at its page or passage")
    viewer.add_argument("directory", type=Path)
    viewer.add_argument("target")
    for command in ("watch", "update", "pause", "resume", "retry", "add", "remove"):
        control = actions.add_parser(command)
        control.add_argument("directory", type=Path)
        if command in ("add", "remove"):
            control.add_argument("source", type=explicit_source)
        if command == "watch":
            control.add_argument("--interval", type=int, default=2)
    args = parser.parse_args()
    if args.action in ("watch", "update", "pause", "resume", "retry", "add", "remove"):
        interval = getattr(args, "interval", 2)
        if interval < 1:
            parser.error("Watch interval must be at least one second.")
        return update(args.directory, args.model, args.action, getattr(args, "source", None), interval)
    if args.action == "index":
        return build(args.source, args.directory, args.model, args.also)
    if args.action == "session":
        return interactive(args.directory, args.model)
    if args.action == "serve":
        import serve
        return serve.serve(args.directory, args.model)
    with Session(args.directory, args.model) as session:
        if args.action == "open":
            path, row = session.resolve(args.target)
        elif args.action == "ask":
            import ask
            ask.show(session, args.question, **filters_of(args))
        else:
            if args.limit < 1:
                parser.error("Limit must be at least one.")
            options = dict(limit=args.limit, mode=args.mode, strategy=args.strategy, probes=args.probes,
                           **filters_of(args))
            if args.action == "find":
                query, found = session.find(args.question, **options)
                show_documents(args.directory, query, found)
            else:
                query, hits = session.search(args.question, **options)
                show_passages(args.directory, session, query, hits)
    if args.action == "open":
        sources.open_section(path, row)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, KeyError) as error:
        sys.exit(f"Personal search: {error}")
