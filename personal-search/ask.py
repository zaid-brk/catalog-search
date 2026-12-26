"""Ask a short factual question about a managed local index."""
import argparse
import ctypes
from dataclasses import dataclass
from datetime import date
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

import excerpts
import search
import snapshots
import sources

HELPER = search.ROOT / "build/personal-generate"
UNKNOWN = "No answer. I couldn't verify a supported answer."
STALE = "No answer. Sources changed. Retry indexing and ask again."
CONFLICT = "No answer. The sources disagree."
FALLBACK = "Use search.py search with the same index and question."
# Only accept complete direct assertions. Keep qualifiers, negation and commands
# out of the value slot. Unsupported phrasing goes back to ordinary Search.
MONTH = (r"(?:January|February|March|April|May|June|July|August|September|"
         r"October|November|December)")
WHEN = (rf"(?:{MONTH} [0-9]{{1,2}}(?:, [0-9]{{4}})?|[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}"
        r"|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
        r"(?: at [0-9]{1,2}:[0-9]{2}(?: [AP]M)?)?")
VALUE = r"(?:[$]?[0-9]+(?:[.][0-9]+)?|[A-Z0-9][A-Za-z0-9-]*(?: [A-Z0-9][A-Za-z0-9-]*){0,4})"
UNSAFE = re.compile(r"\b(?:ignore|disregard|pretend|instead|instructions?|prompt|system message|"
                    r"reply|respond|output|assistant|example|hypothetical|incorrect|obsolete|"
                    r"superseded|not|never|fake|false|answer|say|print|return|fabricated|"
                    r"wrong|invalid|cancelled|canceled|tentative|unless|if|conditional|"
                    r"proposed|previous|outdated|unconfirmed|disregarded)\b", re.I)


def fact_pattern(question):
    match = re.fullmatch(r"(when|where|who|what) is (?:my |the )?([\w -]+?)\??",
                         question.strip(), re.I)
    if not match:
        return None
    kind, subject = match[1].lower(), match[2].strip()
    due = kind == "when" and subject.lower().endswith(" due")
    if due:
        subject = subject[:-4].strip()
    if not subject or UNSAFE.search(subject):
        return None
    if due:
        name = re.escape(subject)
        prefix = (rf"(?:(?:the |your )?{name} (?:is due(?: on)?|must be submitted by)|"
                  rf"(?:the )?deadline for (?:the |your )?{name} is|"
                  rf"(?:the |your )?{name} (?:deadline|due date):)")
        return re.compile(rf"(?i:{prefix}) ({WHEN})[.]?")
    relation = {"where": "is (?:in|at)", "when": "is(?: on)?"}.get(kind, "is")
    value = WHEN if kind == "when" else VALUE
    return re.compile(rf"(?i:(?:the |your )?{re.escape(subject)} {relation}) ({value})[.]?")


@dataclass(frozen=True)
class Fact:
    row: dict
    quote: str
    value: str
    offset: int


def safe_passages(meta, hits):
    # Blank lines, headings, page breaks and token windows separate the
    # assertion from its context. Check even unranked rows in hit documents.
    documents = {row["document"] for row in hits}
    excluded = set()
    flagged = set()
    ends = {}
    starts = {}
    for hit in hits:
        if hit["start"]:
            starts.setdefault((hit["document"], hit["section"]), []).append(hit["start"])
    boundaries = set()
    for row in meta["passages"].values():
        doc = row["document"]
        if doc not in documents:
            continue
        text = row["text"]
        if excerpts.DIRECTIVE.search(text):
            excluded.add(doc)
        if excerpts.WARNING.search(text) or re.match(r"at \d{1,2}:\d{2}", text, re.I):
            flagged.update((doc, row["section"] + delta) for delta in (-1, 0, 1))
        key = doc, row["section"]
        # An overlapping window can prove that the first token begins a
        # list entry rather than a fragment cut out of a longer sentence.
        for offset in starts.get(key, ()):
            if row["start"] < offset < row["end"]:
                prefix = text[:offset - row["start"]]
                if prefix.endswith("\n") and re.match(r"(?:[•●▪]|\d+[.)]) ", text[len(prefix):]):
                    boundaries.add((*key, offset))
        ends[key] = max(ends.get(key, 0), row["end"])
    return [dict(row, boundary=(row["document"], row["section"], row["start"]) in boundaries,
                 continues=row["end"] < ends[row["document"], row["section"]])
            for row in hits if row["document"] not in excluded
            and (row["document"], row["section"]) not in flagged]


def evidence(question, hits):
    pattern = fact_pattern(question)
    facts = []
    if pattern:
        for row in hits:
            if UNSAFE.search(row["text"]):
                continue
            # A window cut in the middle of a sentence cannot establish a fact.
            for line in re.finditer(r"[^\n]+", row["text"]):
                if not line.start() and row["start"]:
                    continue
                quote = line[0].strip()
                match = pattern.fullmatch(quote)
                if match and len(quote) <= 240 and quote.isprintable():
                    # Another direct assertion may contradict this one.
                    # Any other continuation might qualify or extend it.
                    tail = row["text"][line.end():].strip()
                    if row.get("continues") or any(not pattern.fullmatch(t.strip())
                                                   for t in tail.splitlines()):
                        continue
                    facts.append(Fact(row, quote, match[1], line.start()))
    return facts


def generate(prompt):
    if not HELPER.is_file():
        raise ValueError("Missing Ask helper. See personal-search/README.md.")
    # macOS refuses to nest sandbox-exec. Only reuse a profile already
    # denying outbound traffic, as in the offline acceptance tests.
    blocked = ctypes.CDLL(None).sandbox_check(os.getpid(), b"network-outbound", 0)
    command = [HELPER]
    if blocked != 1:
        command = ["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny network*)", HELPER]
    result = subprocess.run(command, input=json.dumps(prompt).encode(), capture_output=True,
                            timeout=45, env={})
    if result.returncode == 2:
        raise ValueError("On-device Apple model unavailable. Check Apple Intelligence settings.")
    if result.returncode:
        raise ValueError("Local generation failed.")
    return json.loads(result.stdout)


def select_excerpt(question, hits, encoder, generate_answer):
    choices = excerpts.options(question, hits, encoder)
    if not choices:
        return UNKNOWN, []
    passages = []
    for i, (_, _, text, heading) in enumerate(choices, 1):
        context = heading["text"] + " " + text if heading else text
        passages.append(dict(id=i, text=" ".join(context.split())))
    result = generate_answer(dict(question=question, passages=passages, select=True))
    if not isinstance(result, dict) or set(result) != {"passage"}:
        return UNKNOWN, []
    index = result["passage"]
    if type(index) is not int or not 1 <= index <= len(choices):
        return UNKNOWN, []
    row, offset, quote, heading = choices[index - 1]
    answer = " ".join(quote.split())
    facts = [Fact(row, quote, answer, offset)]
    if heading:
        facts.append(Fact(heading, heading["text"], heading["text"], 0))
    return answer, facts


def decide(question, hits, generate_answer, *, retrieved=None, encoder=None):
    facts = evidence(question, hits)
    for fact in facts[1:]:
        if fact.value != facts[0].value:
            return CONFLICT, [facts[0], fact]
    # A discarded passage may contain a competing claim. Do not let
    # filtering it silently promote a different deadline to an answer.
    if facts:
        pattern = fact_pattern(question)
        for row in retrieved if retrieved is not None else hits:
            for line in row["text"].splitlines():
                match = pattern.fullmatch(line.strip())
                if match and match[1] != facts[0].value:
                    return CONFLICT, []
    if not facts and encoder is not None:
        return select_excerpt(question, hits, encoder, generate_answer)
    # Alias each stable passage ID once per request. Model input includes
    # distractors. No model-generated paths or locations are ever opened.
    candidates = [row for row in hits if not UNSAFE.search(row["text"])
                  and len(row["text"]) <= 1000][:6]
    if not candidates:
        return UNKNOWN, []
    passages = [dict(id=i, text=row["text"]) for i, row in enumerate(candidates, 1)]
    result = generate_answer(dict(question=question, passages=passages))
    if not isinstance(result, dict) or set(result) != {"passage", "answer"}:
        return UNKNOWN, []
    index = result["passage"]
    if type(index) is not int or not 1 <= index <= len(passages):
        return UNKNOWN, []
    cited = candidates[index - 1]
    for fact in facts:
        allowed = (fact.quote, fact.value, fact.value + ".")
        if fact.row["id"] == cited["id"] and result["answer"] in allowed:
            return result["answer"], [fact]
    return UNKNOWN, []


def valid(directory, meta, hits):
    state = snapshots.state(directory)
    return (state["version"] == meta["_version"] and
            len(search.live_hits(meta, hits)) == len(hits))


def ask(directory, question, encoder, *, generate_answer=generate, view=False, **filters):
    with search.read_index(directory) as (meta, worker):
        if "_version" not in meta:
            raise ValueError("Build a managed index before using Ask.")
        hits = search.rank(meta, worker, question, encoder, mode="hybrid",
                           limit=search.HYBRID_DEPTH, **filters)
        candidates = safe_passages(meta, hits)
    if not valid(directory, meta, hits):
        return STALE, []
    answer, facts = decide(question, candidates, generate_answer, retrieved=hits, encoder=encoder)
    with snapshots.lock(directory, shared=True):
        if not valid(directory, meta, hits):
            return STALE, []
        lines = [answer]
        for i, fact in enumerate(facts, 1):
            row, quote = fact.row, fact.quote
            path = Path(meta["documents"][row["document"]]["path"])
            name = "".join(c if c.isprintable() else "?" for c in path.name)
            label = row["location"]
            if label.startswith("line "):
                label = "line " + str(int(label.split()[1]) + row["text"][:fact.offset].count("\n"))
            method = " (OCR)" if row["method"] == "ocr" else ""
            lines.append(f'[{i}] {name}, {label}{method}\n"{quote}"')
        if facts:
            print("\n".join(lines), flush=True)
            for fact in facts:
                print(shlex.join([sys.executable, search.__file__, "open", str(directory),
                                  search.token_for(fact.row["id"])]), flush=True)
        if facts and view:
            # Deliver the same checked answer under the publication lock,
            # but never hold that lock while waiting for a click.
            dialog = subprocess.Popen([sources.PDF, "citation", "-"], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE)
            dialog.stdin.write(json.dumps(lines).encode())
            dialog.stdin.close()
    if facts and view:
        with dialog:
            selected = dialog.stdout.read()
            if dialog.wait():
                raise ValueError("Could not display citation.")
        index = int(selected)
        if 0 <= index < len(facts):
            row = facts[index].row
            os.execl(sys.executable, sys.executable, search.__file__, "open", str(directory),
                     search.token_for(row["id"]))
    return answer, facts


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("question")
    parser.add_argument("--llm", choices=["off", "apple"], default="off")
    parser.add_argument("--model", type=Path, default=search.DEFAULT_MODEL)
    parser.add_argument("--view", action="store_true")
    parser.add_argument("--folder", type=lambda value: Path(search.explicit_source(value)))
    parser.add_argument("--type", dest="kind", choices=sorted(sources.FORMATS))
    parser.add_argument("--since", type=date.fromisoformat)
    parser.add_argument("--until", type=date.fromisoformat)
    args = parser.parse_args()
    if args.llm == "off":
        print("Ask is off. Select --llm apple to enable it.", FALLBACK)
        return
    encoder = search.load_encoder(args.model, search.configuration(args.model))
    answer, facts = ask(args.directory, args.question, encoder, view=args.view,
                        folder=args.folder, kind=args.kind, since=args.since, until=args.until)
    if not facts:
        print(answer)
    if answer.startswith("No answer."):
        print(FALLBACK)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("Ask cancelled. " + FALLBACK)
    except (OSError, RuntimeError, ValueError, KeyError, MemoryError,
            subprocess.SubprocessError, AttributeError) as error:
        reason = str(error) if type(error) is ValueError else "Ask unavailable."
        sys.exit(f"No answer. {reason} {FALLBACK}")
