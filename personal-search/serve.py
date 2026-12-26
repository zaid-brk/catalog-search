"""Answer an app's requests from one warm process, as lines of JSON on stdin and stdout.

{"id": 1, "do": "find", "text": "lab report"} gets one reply with the same id.
SIGINT cancels the request being worked on. The process ends when stdin closes.
"""
from datetime import datetime
import json
import os
from pathlib import Path
import signal
import subprocess
import sys

import ask
import lexical
import search
import snapshots as store


def marked(text, terms):
    """Split text into [piece, matched] pairs so the app can emphasize the query's words."""
    parts, end = [], 0
    for word in lexical.WORD.finditer(text):
        if lexical.stem(word[0].lower()) in terms:
            parts += [[text[end:word.start()], False], [word[0], True]]
            end = word.end()
    return [part for part in parts + [[text[end:], False]] if part[0]]


def place(session, row, terms=()):
    path = Path(session.meta["documents"][row["document"]]["path"])
    return dict(target=search.token_for(row["id"]), path=str(path), name=search.printable(path.name),
                folder=search.home(path.parent), location=row["location"], ocr=row["method"] == "ocr",
                text=marked(search.excerpt(row["quote"] if "quote" in row else row["text"], terms), terms))


def documents(session, text):
    query, found = session.find(text, limit=8)
    return dict(kind="documents", corrected=query.corrected, documents=[dict(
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
        return dict(kind="answer", lines=[dict(text=search.printable(line), source=number)
                                          for line, number in result["claims"]],
                    sources=[place(session, item) for item in result["citations"]],
                    conflicts=[place(session, item) for item in result["conflicts"]])
    query, hits = session.search(text, limit=4, per_document=2)
    return dict(kind="passages", status=result["status"],
                passages=[place(session, row, query.terms) for row in hits])


def status(session):
    docs = list(session.meta["documents"].values())
    base = session.directory / session.version / "passages.json"
    return dict(kind="status", passages=len(session.meta["passages"]),
                changed=datetime.fromtimestamp(base.stat().st_mtime).timestamp(),
                sources=[dict(path=root, name=search.home(root), missing=not Path(root).exists(),
                              documents=sum(store.permitted(doc, [root]) for doc in docs))
                         for root in session.roots])


def respond(session, request):
    action, text = request.get("do"), str(request.get("text", ""))
    if action == "find":
        return documents(session, text)
    if action == "ask":
        return answer(session, text)
    session.refresh()
    if action == "status":
        return status(session)
    if action == "open":
        session.resolve(text)
        subprocess.Popen([sys.executable, search.__file__, "open", str(session.directory), text],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        return dict(kind="opened")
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
