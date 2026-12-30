"""Answer a question from local passages. Optional, on-device and always cited."""
import ctypes
import json
import os
from pathlib import Path
import re
import select
import subprocess
import time

import disputes
import grounding
import lexical
import search

HELPER = search.ROOT / "build/personal-generate"
UNKNOWN = "I couldn't verify an answer in your documents."
DISPUTED = "Your documents give different answers. Check these, or say which term or version you mean."
STALE = "Sources changed while answering. Ask again."
# The Apple model accepts 4,096 tokens for instructions, passages and output.
BUDGET = 6000
TIMEOUT = 45
# Passages shown when documents disagree.
MOST = 6
LISTING = re.compile(r"^\s*(?:which|what)\s+(?:of my\s+)?(?:documents?|files?|notes|pdfs?|reports?)\b", re.I)
COMPARE = re.compile(r"\b(?:compare|differ\w*|versus|vs|both|between)\b|(?-i:[A-Z]\w+,? and [A-Z])", re.I)
AMOUNT = re.compile(r"\bhow (?:many|much|long|old|far|fast|big)\b", re.I)
EXPLAIN = re.compile(r"^\s*(?:how (?:do|does|did|can|should|to)|why|explain)\b", re.I)
SUMMARY = re.compile(r"^\s*(?:please\s+)?(?:summari[sz]e|give me a summary of|what is .{3,60} about\??$)", re.I)


class Generator:
    """One sandboxed helper process that stays ready between questions."""

    def __init__(self):
        self.process = None

    def start(self):
        if not HELPER.is_file():
            raise ValueError("Missing Ask helper. See personal-search/README.md.")
        # macOS refuses to nest sandbox-exec. Only reuse a profile already
        # denying outbound traffic, as in the offline acceptance tests.
        blocked = ctypes.CDLL(None).sandbox_check(os.getpid(), b"network-outbound", 0)
        command = [HELPER]
        if blocked != 1:
            command = ["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny network*)", HELPER]
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, env={})

    def close(self):
        process, self.process = self.process, None
        if process:
            process.kill()
            process.wait()
            try:
                process.stdin.close()
            except BrokenPipeError:
                # Closing retries the buffered write if the helper exited before reading it.
                pass
            finally:
                process.stdout.close()

    def __call__(self, request):
        reused = self.process is not None and self.process.poll() is None
        line = b""
        try:
            if not reused:
                self.close()
                self.start()
            process = self.process
            process.stdin.write(json.dumps(request).encode() + b"\n")
            process.stdin.flush()
            # Wait in short steps so Ctrl-C works even if another thread receives it.
            end = time.monotonic() + TIMEOUT
            while not line.endswith(b"\n"):
                if select.select([process.stdout], [], [], 0.2)[0]:
                    part = os.read(process.stdout.fileno(), 65536)
                    if not part:
                        break
                    line += part
                elif time.monotonic() > end:
                    process.kill()
                    break
        except BrokenPipeError:
            pass
        except BaseException:
            # An interrupted request must not leave its answer for the next one.
            self.close()
            raise
        if line.endswith(b"\n"):
            return json.loads(line)
        code = process.wait()
        self.close()
        if reused and code >= 0:
            # The idle helper had already exited. Start it again once.
            return self(request)
        if code == 2:
            raise ValueError("On-device Apple model unavailable. Check Apple Intelligence settings.")
        raise ValueError("Local generation failed.")


generate = Generator()


def gather(session, question, **filters):
    """Pick passages and widen the best ones with the text around them."""
    _, hits = session.search(question, limit=14, per_document=4, **filters)
    neighbors = {}
    for item in ordered(session, {hit["document"] for hit in hits}):
        neighbors.setdefault((item[1]["document"], item[1]["section"]), []).append(item)
    chosen, used, size = [], {}, 0
    for rank, hit in enumerate(hits):
        spans = neighbors[hit["document"], hit["section"]]
        i = next(n for n, (key, _) in enumerate(spans) if key == hit["id"])
        reach = 1 if rank < 4 else 0
        group = [item for item in spans[max(0, i - reach):i + reach + 1]
                 if item[0] == hit["id"] or item[0] not in used]
        if hit["id"] in used:
            continue
        # Adjacent passages overlap, so join them by offset.
        text, end = "", group[0][1]["start"]
        for _, row in group:
            if row["start"] > end:
                text += "\n" + row["text"]
            else:
                text += row["text"][end - row["start"]:]
            end = max(end, row["end"])
        if size + len(text) > BUDGET:
            text, group = hit["text"], [(hit["id"], hit)]
            if size + len(text) > BUDGET:
                continue
        used.update((key, True) for key, _ in group)
        size += len(text)
        chosen.append(passage(session, hit, text, group))
    return surrounded(session, chosen)


def ordered(session, documents):
    """Passages of these documents in reading order."""
    rows = [(key, row) for key, row in session.meta["passages"].items() if row["document"] in documents]
    return sorted(rows, key=lambda item: (item[1]["document"], item[1]["section"], item[1]["start"]))


def surrounded(session, chosen):
    """Attach nearby text. A warning just outside a passage can still change its meaning."""
    rows = ordered(session, {item["document"] for item in chosen})
    position = {key: i for i, (key, _) in enumerate(rows)}
    for item in chosen:
        first, last = position[item["group"][0][0]], position[item["group"][-1][0]]
        near = [rows[i][1]["text"] if 0 <= i < len(rows) and rows[i][1]["document"] == item["document"] else ""
                for i in (first - 1, last + 1)]
        item["before"], item["after"] = near[0][-200:], near[1][:200]
        item["suspicious"] = any(grounding.DIRECTIVE.search(text) for text in [item["text"], *near])
    return chosen


def passage(session, row, text, group):
    doc = session.meta["documents"][row["document"]]
    return dict(document=row["document"], text=text, context=row["context"], name=doc["name"], group=group,
                title=doc["title"], modified=doc["modified"])


def outline(session, question, **filters):
    """Take the start of each part of one document for a summary."""
    topic = SUMMARY.sub("", question).strip(" ?.") or question
    _, found = session.find(topic, limit=1, **filters)
    if not found:
        return []
    rows = ordered(session, {found[0]["document"]})
    count = max(1, min(len(rows), BUDGET // 900))
    step = len(rows) / count
    picked = [rows[int(i * step)] for i in range(count)]
    return surrounded(session, [passage(session, row, row["text"][:900], [(key, row)]) for key, row in picked])


def locate(item, start, end):
    """Map a quote back to the stored passage that literally contains it."""
    quote = item["text"][start:end]
    for key, row in item["group"]:
        at = row["text"].find(quote)
        if at >= 0:
            label = row["location"]
            if label.split()[0] in ("line", "paragraph"):
                kind, number = label.split()
                label = f"{kind} {int(number) + row['text'].count(chr(10), 0, at)}"
            return dict(id=key, document=row["document"], location=label, method=row["method"], quote=quote)
    return None


def folder_terms(session):
    return grounding.terms(" ".join(" ".join(Path(doc["name"]).parent.parts[:2]) for doc in session.catalog.info))


def places(question, session):
    """Question words that name one of the user's top folders, such as a course."""
    folders = folder_terms(session)
    return {word for word in grounding.terms(question) if not missing({word}, folders)}


def subjects(question, session):
    """Question words that pick a subject: names, numbers, dates and top folders."""
    fixed = {lexical.stem(word) for word in grounding.DAYS + grounding.MONTHS if word != "may"}
    return grounding.names(question) | places(question, session) | {
        word for word in grounding.terms(question) if word[0].isdigit() or word in fixed}


def scope(item, session):
    """Everything known about where a passage came from. HIST-200 also counts as history."""
    doc = session.meta["documents"][item["document"]]
    return grounding.terms(" ".join([item["text"], item["context"], doc["title"], doc["name"]]))


def missing(words, around):
    return {word for word in words if word not in around and not any(
        word[:n] in around for n in range(4, len(word)) if word.isalpha())}


def lines(text):
    """Read "A sentence. [2]" lines. Yields (sentence, passage number or None)."""
    # Sometimes the model puts the number first, with several answers on one line.
    text = re.sub(r"(?m)^\s*\[\d+\] .*", lambda line: re.sub(
        r"\s*\[(\d+)\]\s+([^\[\n]+)", lambda m: f"{m[2].strip()} [{m[1]}]\n", line[0]), text)
    for line in text.splitlines():
        numbers = re.findall(r"\[(\d+)", line)
        line = re.sub(r"\s*\[\d+(?:\s*,\s*\d+)*\]|(?<=[.!?])\s+\d+\s*$", "", line)
        line = " ".join(re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", "", line).split())
        for start, end in grounding.sentences(line):
            claim = line[start:end]
            if len(claim) <= 600 and claim.strip(".").upper() != "NONE" and not (
                    claim.endswith("?") or re.fullmatch(r"\W*\d{0,2}\W*", claim)):
                yield claim, int(numbers[0]) if numbers else None


def answer(session, question, generate_answer=None, **filters):
    """Return dict(claims, citations, conflicts, status). Nothing unverified is included."""
    generate_answer = generate_answer or generate
    empty = dict(claims=[], citations=[], conflicts=[], status=UNKNOWN)
    passages = (outline if SUMMARY.search(question) else gather)(session, question, **filters)
    version, keys = session.version, {item["document"] for item in passages}
    if not passages:
        return empty
    if not session.valid(version, keys):
        return dict(empty, status=STALE)
    # Injected instructions never reach the model, but the rest of that
    # document still counts, so an attack cannot hide a competing source.
    offered = [item for item in passages if not item["suspicious"]]
    while offered:
        result = generate_answer(dict(question=question, passages=[
            dict(id=i, source=Path(item["name"]).name, text=item["text"]) for i, item in enumerate(offered, 1)]))
        if not isinstance(result, dict) or result.get("error") != "length":
            break
        offered = offered[:len(offered) * 2 // 3]
    else:
        return empty
    claims, cited, used = [], [], []
    text = result.get("text") if isinstance(result, dict) else None
    around = {id(item): scope(item, session) for item in passages}
    asked = subjects(question, session)
    for text, choice in lines(text) if isinstance(text, str) else []:
        # A lone date or number does not explain anything.
        if EXPLAIN.search(question) and all(term[0].isdigit() for term in grounding.terms(text) - set(grounding.MONTHS)):
            continue
        if any(grounding.terms(text) <= grounding.terms(old) for old, _ in claims):
            continue
        # The source of each line must be about what was asked. Only a comparison may
        # take its subjects from different sources.
        named = grounding.terms(text) & asked if COMPARE.search(question) else asked
        usable = [item for item in offered if not missing(named, around[id(item)]) and (
            not disputes.out_of_term(question, item, "") or not disputes.out_of_term(question, item, item["text"]))]
        hinted = [offered[choice - 1]] if choice and choice <= len(offered) else []
        proof = grounding.support(text, question, [item for item in usable if item in hinted]) or (
            grounding.support(text, question, usable))
        citation = proof and locate(*proof)
        if not citation or disputes.out_of_term(
                question, proof[0], disputes.holding(text, citation["quote"])) or disputes.mislabeled(question, text, citation["quote"]):
            continue
        # List items rarely repeat the question, so trust the passage that held the
        # first claim. Text from elsewhere must mention most of what was asked.
        if used and proof[0] is not used[0]:
            wanted = grounding.terms(question)
            if len(missing(wanted, grounding.terms(citation["quote"] + " " + proof[0]["context"]))) * 2 > len(wanted):
                continue
        number = next((i for i, old in enumerate(cited) if old["quote"] == citation["quote"]
                       and old["document"] == citation["document"]), len(cited))
        if number == len(cited):
            cited.append(citation)
            used.append(proof[0])
        claims.append((text, number))
    if AMOUNT.search(question) and not any(grounding.values(text) or re.search(
            r"\b(?:one|once|half|no|none|dozen)\b", text, re.I) for text, _ in claims):
        claims = []
    # The question may assume something no cited source mentions. A "why" question
    # asserts its whole premise, so most of its words must appear.
    sources, wanted = set().union(*(around[id(item)] for item in used)), grounding.terms(question)
    if missing(asked, sources) or re.match(r"\s*why\b", question, re.I) and (
            2 * len(missing(wanted, sources)) > len(wanted)):
        claims = []
    # Lines about the right course still have to touch what was asked about it.
    quoted = grounding.terms(" ".join(
        " ".join([c["quote"], item["context"], Path(item["name"]).stem]) for c, item in zip(cited, used)))
    # "Histogram" also starts like HIST-200. If the text uses the word, it is the topic.
    course = {word for word in places(question, session) if word not in quoted or word in folder_terms(session)}
    topic = wanted - (asked - quoted) - course - {"many", "much", "long"}
    if course and 2 * len(grounding.absent(topic, quoted)) >= max(1, len(topic)):
        claims = []
    rivals = contested(session, question, claims, cited, used, passages, around, **filters) if claims else []
    if not session.valid(version, keys | {item["document"] for item in rivals}):
        return dict(empty, status=STALE)
    if rivals:
        return dict(empty, conflicts=rivals, status=DISPUTED)
    if not claims:
        return empty
    return dict(claims=claims, citations=cited, conflicts=[], status="")


def contested(session, question, claims, cited, used, passages, around, **filters):
    """Every side of a disagreement the question does not settle, starting with the quotes behind the answer."""
    allowed, catalog = session.allowed(**filters), session.catalog
    everything = [passage(session, row, row["text"], [(key, row)])
                  for key, row, owner in zip(catalog.ids, catalog.rows, catalog.owner) if allowed[owner]]
    checked = [(text, used[number], cited[number]["quote"]) for text, number in claims]
    sides = []

    def add(item, line):
        start = item["text"].find(line)
        citation = locate(item, start, start + len(line))
        if citation and not any(citation["quote"] in old["quote"] and citation["document"] == old["document"]
                                for old in [*cited, *(old for _, old in sides)]):
            sides.append((item, citation))
    disputed = False
    for item, line in disputes.find(question, checked, everything):
        if session.live(item["document"]):
            disputed = True
            add(item, line)
        if len(sides) == MOST:
            break
    # Other values, such as points, are compared by similar wording among the closest passages.
    about = grounding.names(question) | places(question, session)
    facts = [(item, line) for text, item, quote in checked for line, _ in grounding.lines(quote)
             if grounding.values(text) & grounding.values(line) and not grounding.when(line)]
    for item, start, end in grounding.conflicts(question, facts, [
            item for item in passages if not missing(about, around[id(item)])], session.get_encoder().encode):
        line = item["text"][start:end]
        if not any(disputes.settled(question, grounding.topic(ours), ours, source, line, item) for source, ours in facts):
            disputed = True
            add(item, line)
    if not disputed:
        return []
    sides = [*zip(used, cited), *sides][:MOST]
    shared = os.path.commonpath([Path(item["name"]).parent for item, _ in sides])
    return [dict(citation, note=origin(item, shared)) for item, citation in sides]


def origin(item, shared):
    """Say which term, course and section a passage is from, such as "Fall-2026/BIO-140, Pond survey"."""
    folder = os.path.relpath(Path(item["name"]).parent, shared or ".")
    parts = [part for part in (folder, item["context"]) if part and part != "."]
    if not disputes.seasons(" ".join([item["name"], *parts])):
        parts += sorted(f"{season} {year}".capitalize() for season, year in disputes.term(item))
    return ", ".join(parts)


def show(session, question, generate_answer=None, commands=True, **filters):
    """Print a checked answer, or useful search results when there is none."""
    if LISTING.search(question):
        query, found = session.find(question, **filters)
        search.show_documents(session.directory, query, found, commands)
        return [item["passages"][0] for item in found]
    try:
        result = answer(session, question, generate_answer, **filters)
    except (OSError, ValueError, RuntimeError) as error:
        result = dict(claims=[], status=str(error) if type(error) is ValueError else "Ask is unavailable.")
    if result.get("conflicts"):
        print(result["status"] + "\n")
        hits = [dict(item, text="\n".join(filter(None, [item["note"], item["quote"]]))) for item in result["conflicts"]]
        search.show_passages(session.directory, session, None, hits, commands)
        return hits
    if not result["claims"]:
        print(result["status"] + " Closest passages:\n")
        query, hits = session.search(question, limit=3, per_document=1, **filters)
        search.show_passages(session.directory, session, query, hits, commands)
        return hits
    several = len(result["claims"]) > 1
    for text, number in result["claims"]:
        print(f"{'- ' if several else ''}{search.printable(text)} [{number + 1}]")
    print()
    for number, item in enumerate(result["citations"], 1):
        name = Path(session.meta["documents"][item["document"]]["path"]).name
        method = " (OCR)" if item["method"] == "ocr" else ""
        print(f'[{number}] {search.printable(name)}, {item["location"]}{method}')
        print(f'    "{" ".join(search.printable(item["quote"]).split())}"')
        if commands:
            print("    " + search.open_command(session.directory, item))
    return result["citations"]
