"""Answer an app's requests from one warm process, as lines of JSON on stdin and stdout.

{"id": 1, "do": "find", "text": "lab report"} gets one reply with the same id.
SIGINT cancels the request being worked on. The process ends when stdin closes.
"""
from datetime import datetime
import json
import os
from pathlib import Path
import re
import signal
import sys

import ask
import grounding
import lexical
import search
import snapshots as store
import sources


def marked(text, terms):
    """Split text into [piece, matched] pairs so the app can emphasize the query's words."""
    parts, end = [], 0
    for word in lexical.WORD.finditer(text):
        if lexical.stem(word[0].lower()) in terms:
            if parts and not text[end:word.start()].strip():
                parts[-1][0] += text[end:word.end()]
            else:
                parts += [[text[end:word.start()], False], [word[0], True]]
            end = word.end()
    return [part for part in parts + [[text[end:], False]] if part[0]]


def place(session, row, terms=()):
    path = Path(session.meta["documents"][row["document"]]["path"])
    text = row["quote"] if "quote" in row else row["text"]
    if path.suffix.lower() == ".md":
        text = re.sub(r"(?m)^\s*#+\s+", "", text)
    # A quote behind an answer is shown whole. A match in a long passage is cut to fit.
    text = search.excerpt(text, terms, *([len(text)] if "quote" in row else []))
    return dict(target=search.token_for(row["id"]), path=str(path), name=search.printable(path.name),
                folder=search.home(path.parent), location=row["location"], ocr=row["method"] == "ocr",
                text=marked(text, terms))


def documents(session, text):
    query, found = session.find(text, limit=8)
    close = any(item["close"] for item in found)
    return dict(kind="documents", corrected=query.corrected, close=close, documents=[dict(
        place(session, item["passages"][0], query.terms),
        type=item["info"]["kind"], modified=item["info"]["modified"] / 1e9, why=search.reasons(query, item),
        more=[place(session, row, query.terms) for row in item["passages"][1:]],
        copies=[dict(path=copy["info"]["path"], folder=search.home(Path(copy["info"]["path"]).parent),
                     name=search.printable(Path(copy["info"]["path"]).name), exact=bool(copy["exact"]))
                for copy in item["copies"]]) for item in found])


def answer(session, text):
    if ask.LISTING.search(text):
        return documents(session, text)
    try:
        result = ask.answer(session, text)
    except (OSError, ValueError, RuntimeError) as error:
        result = dict(claims=[], status=str(error) if type(error) is ValueError else "Ask is unavailable.")
    if result["claims"]:
        said = [grounding.terms(" ".join(line for line, number in result["claims"] if number == i))
                for i in range(len(result["citations"]))]
        return dict(kind="answer", lines=[dict(text=search.printable(line), source=number)
                                          for line, number in result["claims"]],
                    sources=[place(session, *pair) for pair in zip(result["citations"], said)],
                    conflicts=[])
    if result.get("conflicts"):
        found = {}
        for item in result["conflicts"]:
            shown = place(session, item)
            if shown["target"] in found:
                # Two lines of one passage share a card, since the app identifies cards by passage.
                found[shown["target"]]["text"] += [[" ... ", False], *shown["text"]]
                continue
            # The folder or heading often says which term or version a date belongs to.
            if item["note"]:
                shown["text"].insert(0, [search.printable(item["note"]) + ": ", False])
            found[shown["target"]] = shown
        return dict(kind="passages", status=result["status"], passages=list(found.values()))
    query, hits = session.search(text, limit=4, per_document=2)
    return dict(kind="passages", status=result["status"],
                passages=[place(session, row, query.terms) for row in hits])


def status(session):
    docs = list(session.meta["documents"].values())
    base = session.directory / session.version / "passages.json"
    return dict(kind="status", passages=len(session.meta["passages"]),
                changed=datetime.fromtimestamp(base.stat().st_mtime).timestamp(),
                sources=[dict(path=root, name=search.home(root), missing=not Path(root).exists(),
                              denied=sources.denied(Path(root)),
                              documents=sum(store.permitted(doc, [root]) for doc in docs))
                         for root in session.roots])


def single(path):
    """False for a hard link. Removing one frees nothing, and the other name may matter."""
    return path.lstat().st_nlink == 1


def copies(session):
    """Groups of files with exactly the same bytes. Similar files are never included."""
    groups = {}
    for doc in session.meta["documents"].values():
        if store.current(doc, session.roots) and single(Path(doc["path"])):
            groups.setdefault(doc["digest"], []).append(doc)
    return dict(kind="copies", groups=[dict(
        id=key, name=search.printable(Path(docs[0]["path"]).name), size=docs[0]["signature"][2],
        files=[dict(path=doc["path"], name=search.printable(Path(doc["path"]).name),
                    folder=search.home(Path(doc["path"]).parent), modified=doc["modified"] / 1e9,
                    # The same README in two repositories is usually meant to be there.
                    project=any((folder / ".git").exists() for folder in Path(doc["path"]).parents))
               for doc in sorted(docs, key=lambda doc: doc["path"])])
        for key, docs in sorted(groups.items(), key=lambda group: -group[1][0]["signature"][2]) if len(docs) > 1])


def removable(session, chosen):
    """Read every chosen file and one that stays again, right before the app moves anything."""
    docs = {doc["path"]: doc for doc in session.meta["documents"].values()}

    def unchanged(path):
        try:
            return (store.permitted(docs[path], session.roots) and single(Path(path)) and
                    sources.fingerprint(Path(path))["digest"] == docs[path]["digest"])
        except (KeyError, OSError, ValueError, RuntimeError):
            return False

    if not chosen or not all(unchanged(path) for path in chosen):
        raise ValueError("A file changed or is missing. Nothing was moved.")
    for digest in {docs[path]["digest"] for path in chosen}:
        if not any(doc["digest"] == digest and path not in chosen and unchanged(path) for path, doc in docs.items()):
            raise ValueError("No other copy would be left. Nothing was moved.")
    return dict(kind="removable", paths=chosen)


def respond(session, request):
    action, text = request.get("do"), str(request.get("text", ""))
    if action == "find":
        return documents(session, text)
    if action == "ask":
        return answer(session, text)
    session.refresh()
    if action == "status":
        return status(session)
    if action == "copies":
        return copies(session)
    if action == "removable":
        return removable(session, sorted(set(json.loads(text))))
    if action == "open":
        # Permission and revision are checked here. The app opens the file.
        path, row = session.resolve(text)
        page = row["location"].split()[1] if path.suffix.lower() == ".pdf" else None
        return dict(kind="open", path=str(path), page=page)
    raise ValueError("Unknown request.")


def serve(directory, model):
    # Only replies may reach the app. Anything a library prints goes to stderr.
    replies = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    working = False

    def cancel(*_):
        if working:
            raise KeyboardInterrupt

    signal.signal(signal.SIGINT, cancel)
    with search.Session(directory, model) as session:
        session.get_encoder()
        print(json.dumps(dict(status(session), id=0)), file=replies, flush=True)
        for line in sys.stdin:
            number = None
            try:
                request = json.loads(line)
                number = request["id"]
                try:
                    working = True
                    reply = respond(session, request)
                finally:
                    working = False
            except KeyboardInterrupt:
                reply = dict(kind="cancelled")
            except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError) as error:
                reply = dict(kind="error", message=str(error) if type(error) is ValueError else "Search failed. Try again.")
                print(f"Request failed: {error!r}", file=sys.stderr, flush=True)
            print(json.dumps(dict(reply, id=number)), file=replies, flush=True)
