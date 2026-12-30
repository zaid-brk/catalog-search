"""Find statements that answer the same question with another date, time or place.

A checked quote proves that one document says something. It does not prove that
the others agree, and the model often reports just one side.
"""
from datetime import date, datetime
from pathlib import Path
import re

import grounding
import lexical
from grounding import topic

SEASONS = "fall autumn spring summer winter".split()
TERM = re.compile(r"(?<![a-z])(fall|autumn|spring|summer|winter)(?![a-z])(?:[\s_,-]*((?:20|')?[2-4]\d)(?![\d:]))?"
                  r"|(?<!\d)(20[2-4]\d)[\s_-]*(fall|autumn|spring|summer|winter)(?![a-z])"
                  r"|(?<![a-z])(fa|sp|su)[\s_-]?(2\d)(?![\da-z])", re.I)
SHORT = dict(fa="fall", sp="spring", su="summer", autumn="fall")
YEAR = re.compile(r"(?<![\d/])20[2-4]\d(?!\d)")
ORIGINAL = re.compile(r"(?<![a-z])(?:original(?:ly)?|old|initial(?:ly)?|previous(?:ly)?|superseded|outdated|obsolete|formerly)(?![a-z])", re.I)
REVISED = re.compile(r"(?<![a-z])(?:revis(?:ed?|ions?)|updated?|correct(?:ed|ions?)|amend(?:ed|ments?)|extended|extensions?|postponed|"
                     r"delayed|pushed|reschedul(?:ed?|ing)|moved?|moves|changed|now|new|latest|current(?:ly)?|most recent|instead)(?![a-z])", re.I)
REPLACES = re.compile(r"\b(?:this|these|it)\s+(?:\w+\s+){0,2}(?:replaces?|supersedes?)\b", re.I)
NAMED = re.compile(r"\b(?:according to|based on|per)\s+(?:the\s+|my\s+|our\s+)?(.+)|"
                   r"\b(?:in|on|from)\s+(?:the|my|our)\s+((?:[\w-]+\s+){0,3}?(?:schedule|syllabus|announcement|notice|calendar|"
                   r"rubric|handout|email|notes|slides|file|document|pdf))\b", re.I)
COURSE = re.compile(r"\b[A-Z]{2,5}[\s-]?\d{3}\b")
LIMIT = re.compile(r"\b(?:by|until|till|before|through)\b", re.I)
# "Quiz 1", "labs 3 and 4", "WebAssign 12.1-12.3" and "Part A/B", but not "the lab I missed" or "lab w/ partner".
# "Quiz 2 - 10 points" and "homework 2, 25 points" name one thing, so a dash must be tight and a list needs its "and".
# "Journal 3 questions" is still journal 3, so amounts only end a list.
JOIN = r"(?:\s*(?:and|or|to|through|&)\s*|[/-])"
AMOUNTS = r"(?!\s*(?:%|(?:points?|pts?|percent|minutes?|mins?|hours?|hrs?|pages?|words?|questions?)\b))"
COUNTED, LETTERED = (re.compile(rf"\b({name})\s*#?({one}(?!\s*%)(?:(?:\s*,\s*{one})*,?{JOIN}{one}{AMOUNTS})?)") for name, one in [
    (r"[A-Za-z]{2,}", r"\d{1,2}(?:\.\d+)*\b"),
    (rf"(?i:(?:{grounding.ITEM}|group|option|essay|form)s?)\s", r"[A-HJ-Zb-hj-vxz]\b(?!['\u2019]|[-.]\w)")])
WHERE = re.compile(r"\bwhere\b|\b(?:what|which)\s+(?:room|building|hall|place|location)\b", re.I)
DAY_ONLY = re.compile(r"\b(?:what|which)\s+(?:day|date|month|weekday)\b", re.I)


def words(text):
    return frozenset(lexical.stem(word) for word in text.split())


# Interchangeable words for the thing itself. "The database final exam" is "the database final".
SAME = words("report assignment submission writeup deliverable exam")
# "Tuition must be paid" and "the tuition payment" are about the same thing.
ACTIONS = words("pay paid payment payments register registration apply application applications enroll enrollment renew renewal")
ITEMS = SAME | words("lab homework hw project quiz midterm test essay paper proposal presentation problem")
DUE = words("due deadline submit submission turn hand upload close closes")
VERSIONS = grounding.NEWS | words("original originally old initial initially previous previously latest amended moves current currently recent")
# A line with one of these is about another step, not the due date.
EVENTS = words("discuss discussed discussion open opens opened release released assign assigned post posted available grade graded "
               "grades perform performed return returned feedback review reviewed reviewing session workshop talk talked office hours start starts begin begins")
# "Grades posted by October 16" and "available until October 16" are not due dates either.
AFTER = words("grade graded grades feedback return returned release released available")
# Words that make another item out of the same subject, such as "essay draft".
PARTS = words("prelab postlab draft outline practice sample mock makeup bibliography checkpoint milestone demo slides video rough peer optional "
              "handout rubric topic topics solution solutions guide group party trip")
VERBS = words("finish complete accept send bring returning get have give giving")
GENERIC = DUE | VERSIONS | words(
    "start starts begin begins held hold scheduled takes take place meet meets please reminder must need no later than "
    "time day week noon midnight tonight room building hall location located according sharp still point points pts") | words(" ".join(SEASONS))


def seasons(text):
    """Academic terms as (season, year). Either part may be missing."""
    found = set()
    for match in TERM.finditer(text):
        season = (match[1] or match[4] or match[5]).lower()
        year = match[2] or match[3] or match[6]
        found.add((SHORT.get(season, season), int(year[-2:]) + 2000 if year else None))
    return found


def asked_terms(question):
    return seasons(question) or {(None, int(year)) for year in YEAR.findall(question)}


def compatible(one, two):
    return any(all(a is None or b is None or a == b for a, b in zip(x, y)) for x in one for y in two)


def term(item, line=""):
    """The term a passage belongs to. "Spring 2027 registration" in a fall folder is about spring.

    Otherwise the path is the best evidence, then its headings, then its text.
    """
    return seasons(line) or seasons(item["name"]) or seasons(item["context"]) or {
        found for found in seasons(item["text"]) if found[1]}


def titled(question, item):
    """True when a season is part of a name the passage uses too, such as "Spring Career Fair" or "Silent Spring"."""
    found = [word.lower() for word in lexical.WORD.findall(question)]
    text = " ".join(word.lower() for word in lexical.WORD.findall(item["name"] + " " + item["context"] + " " + item["text"]))
    skip = lexical.STOP | set("last next previous past original revised new this".split())
    return any(one in SEASONS and not two.isdigit() and two not in skip or two in SEASONS and one not in skip
               for one, two in zip(found, found[1:]) if f" {one} {two} " in f" {text} ")


def out_of_term(question, item, line):
    """True when the question names a term and this text belongs to another."""
    wanted, own = asked_terms(question), term(item, line)
    return bool(wanted and own) and not compatible(wanted, own) and not titled(question, item)


def holding(claim, quote):
    """The lines of a quote that carry the claim's values, or all of it when it has none."""
    found = [line for line, _ in grounding.lines(quote) if grounding.values(claim) & grounding.values(line)]
    return " ".join(found) or quote


def mislabeled(question, claim, quote):
    """True when a claim about midterm 2 takes its date from the line about midterm 1."""
    asked, used = numbered(question, question), moments(claim)
    holders = [numbered(line, question) for line, _ in grounding.lines(quote)
               if any(moments(line)[kind] & used[kind] for kind in used)]
    return bool(holders) and all(differ(asked, found) for found in holders)


def version(line, item):
    """Whether a statement is the original, a revision or unmarked."""
    for text in (line, Path(item["name"]).stem + " " + item["context"]):
        if ORIGINAL.search(text):
            return "original"
        if REVISED.search(text):
            return "revised"
    return "revised" if REPLACES.search(item["text"]) else ""


def moments(text):
    """Dates, weekdays and minutes after midnight. Noon counts as a time."""
    text = re.sub(r"\b(?:12(?::00)?\s*)?noon\b", "12:00 PM", text, flags=re.I)
    text = re.sub(r"\b(?:12(?::00)?\s*)?midnight\b", "11:59 PM", text, flags=re.I)
    found = dict(date=set(), day=set(), time=set())
    for value in grounding.when(text):
        clock = re.fullmatch(r"(\d+)(?::(\d+))?([ap]m)?", value)
        if value in grounding.DAYS:
            found["day"].add(value)
        elif re.fullmatch(r"\d+/\d+", value):
            found["date"].add(value)
        elif clock:
            hour = int(clock[1]) % 12 + 12 * (clock[3] == "pm") if clock[3] else int(clock[1])
            found["time"].add(60 * hour + int(clock[2] or 0))
    return found


def weekdays(dates, item):
    years = {year for _, year in term(item) if year} or {datetime.fromtimestamp(item["modified"] / 1e9).year}
    found = set()
    for value in dates:
        month, day = map(int, value.split("/"))
        for year in years:
            try:
                found.add(grounding.DAYS[date(year, month, day).weekday()])
            except ValueError:
                pass
    return found


def apart(one, two):
    return bool(one and two) and not (one <= two or two <= one)


def clash(ours, theirs, item, rival):
    """True when both statements cannot hold. A missing time or weekday is not a clash."""
    if any(apart(ours[kind], theirs[kind]) for kind in ours):
        return True
    # "Friday" and "October 16" agree when that date is a Friday.
    for one, two, source in ((ours, theirs, rival), (theirs, ours, item)):
        if one["day"] and two["date"] and not one["date"] and not one["day"] & weekdays(two["date"], source):
            return True
    return False


def spots(text, known):
    """Capitalized places and room numbers."""
    text = grounding.undated(text)
    return (grounding.names(text) | set(re.findall(r"\b\d{2,4}\b", text))) - known - words("room hall building")


def statements(item):
    """Each line cleaned and as written, with the four lines before it."""
    rows = [line for line, _ in grounding.lines(item["text"])]
    for i, line in enumerate(rows):
        if len(line) < 400 and not grounding.DIRECTIVE.search(line):
            yield clean(line), line, rows[max(0, i - 4):i]


def head(line):
    """A line up to its last date or time. What follows is usually a detail."""
    ends = [m.end() for m in [*grounding.dates(line), *grounding.CLOCK.finditer(line), *grounding.SLASHED.finditer(line),
                              *re.finditer(rf"\b(?:noon|midnight|{'|'.join(grounding.DAYS)})\b", line, re.I)]]
    text = line[:max(ends)] if ends else line
    # Where it is does not change what it is.
    text = re.sub(r"\b(?:in|at|from)\s+[A-Z]\w*(?:\s+[A-Z\d]\w*)*", " ", text)
    # "Reminder from Professor Lee: the kernel lab" is about the lab.
    return re.sub(r"^[^:,|]*[:,]\s+(?=(?:the|your|our)\b)", "", text, flags=re.I)


def subject(question, line, item, before):
    """The words of the question that say which thing it is about."""
    asked = topic(question) - GENERIC
    found = asked & topic(line)
    if not found - ITEMS:
        # "The lab is due May 4" may sit under a "Kernel lab" heading.
        found |= asked & topic(item["context"] + " " + before) - grounding.terms(item["name"])
    return found - SAME - ACTIONS or found - SAME or found


def numbered(text, question):
    """Numbered things such as lab 3, or journal 2 when the question is about a journal.

    Taking names from the question keeps "allow 90 minutes" out. PEAP 208 is a room.
    """
    named = {lexical.stem(word.lower()) for word in lexical.WORD.findall(question)} - GENERIC - lexical.STOP
    pairs = set()
    for name, listed in COUNTED.findall(grounding.undated(text)):
        found = re.findall(r"\d+(?:\.\d+)*", listed)
        if re.search(r"\d\s*(?:-|to|through)\s*\d", listed) and found[-1].isdigit() and found[-2].isdigit():
            found += map(str, range(int(found[-2]), int(found[-1])))
        pairs |= {(lexical.stem(name.lower()), number) for number in found}
    decimals = {(name, number.split(".")[0]) for name, number in pairs if "." in number}
    known = {(lexical.stem(name), number) for name, number in grounding.labels(text)}
    known |= {(lexical.stem(name.strip().lower()), letter.upper()) for name, listed in LETTERED.findall(text)
              for letter in re.findall(r"\b[A-Za-z]\b", listed)}
    return known - decimals | {(name, number) for name, number in pairs if name in named}


def differ(one, two):
    """True when both number the same kind of thing and share none, such as lab 3 and labs 4 and 5."""
    return any(not {pair for pair in one if pair[0] == kind} & two for kind in {k for k, _ in one} & {k for k, _ in two})


def bare(line):
    """What a line names. "Due: October 2" and "Available until October 2 | Due October 2" name nothing."""
    found = topic(line)
    return found - GENERIC - (EVENTS if found & DUE else set())


def labels(line, item, before, question):
    """The numbers of a line. "Due: October 2" takes them from the title above it, then the heading or file name."""
    above = [] if bare(line) else before[::-1]
    return next(filter(None, (numbered(text, question) for text in [
        line, *above, item["context"], Path(item["name"]).stem])), set())


def modifiers(line, about):
    """Words before the subject that narrow it, such as kernel in "the kernel lab"."""
    text = grounding.undated(head(line))
    starts = [m.start() for m in lexical.WORD.finditer(text) if lexical.stem(m[0].lower()) in about]
    return topic(text[:max(starts)]) - about - GENERIC - SAME if starts else set()


def neighbors(line, about):
    """Words that touch the subject on each side, as in "shell lab demo". Its number does not count."""
    text = re.sub(r"['\u2019]s\b", "", grounding.undated(line))
    text = re.sub(r"(?<=[A-Za-z])\s*#?\d+(?:\.\d+)*(?=\s+[a-z])", "", text)
    found = [(lexical.stem(m[0].lower()), m.start(), m.end()) for m in lexical.WORD.finditer(text)]
    before, after = set(), set()
    for left, right in zip(found, found[1:]):
        if text[left[2]:right[1]].strip(" -"):
            continue
        if right[0] in about and left[0] not in about:
            before.add(left[0])
        if left[0] in about and right[0] not in about:
            after.add(right[0])
    return before, after


def clean(line):
    """Drop phrases that only look like a denial, and dates a correction rules out."""
    line = re.sub(r"\bmove-(in|out)\b", r"move\1", line, flags=re.I)
    line = re.sub(r"\b(?:do not|don['\u2019]?t|never) forget\b|\b(?:no|not) later than\b|\bwithout (?:a )?(?:penalty|losing)\b", " ", line, flags=re.I)
    return re.sub(r",?\s+(?:and )?(?:not|instead of|rather than)\s+(?:on\s+)?(?=[A-Z\d]).*", "", line)


def under(about, line, before, rival):
    """True when the subject is in the line, or in the nearest line or heading above a line that names nothing."""
    theirs, title = topic(line), topic(rival["context"]) | topic(Path(rival["name"]).stem)
    if about <= theirs:
        return True
    if not about & theirs and bare(line) - SAME - grounding.terms(rival["name"]) - spots(line, set()):
        return False
    # "Final review: May 3" below "Midterm review: March 3" is its own item.
    before = [text for text in before if not (about & theirs and any(moments(text).values()))]
    for text in reversed(before):
        if topic(text) & (about | ITEMS):
            return about <= topic(text) | theirs | title
    return about <= theirs | title


def same_thing(question, claim, about, line, item, lead, other, before, rival):
    """True unless something shows that another line about the subject means a different thing.

    People announce dates in too many ways to require a known phrasing.
    """
    if not under(about, other, before, rival):
        return False
    theirs, wanted = topic(other), topic(question) | topic(line)
    # Lab 3 and lab 4 are different things, unless the answer hides which one it took.
    asked, ours, rivals = numbered(question, question), labels(line, item, lead, question), labels(other, rival, before, question)
    known = grounding.terms(question) | grounding.terms(claim)
    hidden = bool(modifiers(line, about) - known or ours - asked - numbered(claim, question))
    usual = {(lexical.stem(name), number) for name, number in grounding.labels(question)}
    if not usual & asked <= rivals or differ(asked, rivals) or not hidden and differ(ours, rivals):
        return False
    shared = ITEMS & wanted & theirs or ACTIONS & wanted and ACTIONS & theirs
    if ITEMS & wanted and ITEMS & theirs and not shared:
        return False
    due = bool(DUE & wanted)
    limit = bool(DUE & theirs) or not AFTER & theirs and bool(grounding.NEWS & theirs or LIMIT.search(other))
    if not due and DUE & theirs or (not due or not limit) and EVENTS & theirs - wanted:
        return False
    place = GENERIC | SAME | ACTIONS | wanted | VERBS | grounding.terms(" ".join([*Path(rival["name"]).parent.parts, *COURSE.findall(other)]))
    if (PARTS | ITEMS - SAME) & topic(head(other)) - wanted:
        return False
    # "Lab 4 prelab" is not the lab 4 report, but "lab 4" may be.
    named = (SAME | ACTIONS) & topic(question)
    absent = named and not named & theirs and not (ACTIONS & named and ACTIONS & theirs)
    left, right = (found - place - lexical.STOP - {t for t in found if t.isdigit() or len(t) == 1} for found in neighbors(other, about))
    # "The field trip" is not the field report, but "the poster goes" is still the poster.
    return not (left if not hidden else set()) and not (right and absent) and not (
        right and (ITEMS | ACTIONS) & wanted and not shared and not (ITEMS | ACTIONS) & about)


def code(text):
    return re.sub(r"[\s-]", "", text).upper()


def course(line, item, codes):
    """The course code in a line, or the last one above it. Rooms such as WEB 236 look the same.

    So another code counts only at the start of a line, unless it is one the question names.
    """
    end = item["text"].find(line)
    above = item["text"][:end] if end > 0 else ""
    for text in (line, above, item["context"], item["name"]):
        found = [code(m[0]) for m in COURSE.finditer(text)
                 if code(m[0]) in codes or not text[:m.start()].rpartition("\n")[2].strip(" -*#|\t")]
        if found:
            return found[-1]
    return ""


def specific(item, question, about):
    """Words that place a document, such as its course. Item names like "lab" do not."""
    title = "" if item["text"].startswith(item["title"][:40]) else item["title"]
    return grounding.terms(" ".join([item["name"], item["context"], title])) - ITEMS - GENERIC - about


def settled(question, about, line, item, rival_line, rival):
    """True when the question itself says to use our statement and not the rival."""
    wanted, ours, theirs = asked_terms(question), term(item, line), term(rival, rival_line)
    if wanted and ours and not compatible(wanted, ours) and titled(question, item):
        wanted = set()
    # One planner can list several courses.
    codes = {code(found) for found in re.findall(COURSE.pattern, question, re.I)}
    if codes and course(line, item, codes) in codes and course(rival_line, rival, codes) not in codes | {""}:
        return True
    elsewhere = bool(ours and theirs) and not compatible(ours, theirs)
    if wanted and theirs and not compatible(wanted, theirs):
        return not ours or compatible(wanted, ours)
    if len(wanted) > 1 and elsewhere:
        return True
    old, new = bool(ORIGINAL.search(question)), bool(REVISED.search(question))
    mine, other = version(line, item), version(rival_line, rival)
    if old and new and mine != other:
        return True
    if old != new:
        aim = "original" if old else "revised"
        if mine == aim and other != aim:
            return True
        if other == aim and mine != aim:
            return False
        if old and other == "revised" and not mine and not elsewhere:
            return True
    # One document that corrects itself has already settled it.
    if item["document"] == rival["document"] and mine == "revised" and other != "revised" and not old:
        return True
    place, rest = specific(item, question, about), grounding.terms(" ".join(
        [rival["name"], rival["context"], rival["title"], rival["text"]]))
    source = NAMED.search(question)
    if source:
        cited = grounding.terms(source[1] or source[2]) - about
        own = grounding.terms(" ".join([Path(item["name"]).stem, item["context"]]))
        others = grounding.terms(" ".join([Path(rival["name"]).stem, rival["context"]]))
        if grounding.absent(cited, others) - grounding.absent(cited, own):
            return True
    # An unmarked update in the same folder, such as "Midterm 2 has moved", may be about this course.
    if Path(item["name"]).parent == Path(rival["name"]).parent and other == "revised" and mine != "revised" and not COURSE.search(
            " ".join([rival["name"], rival["context"], rival["text"]])):
        return False
    chosen = grounding.terms(grounding.undated(question)) - about - GENERIC - ITEMS
    chosen -= {word for word in chosen if any(word == str(year) for _, year in wanted)}
    return bool(grounding.absent(chosen, rest) - grounding.absent(chosen, place))


def find(question, claims, passages):
    """Yield (passage, line) for each unsettled rival of the checked claims.

    Claims are (text, passage, quote). Pass everything the user allowed, not just
    what the model saw, since a rival may rank too low to reach it.
    """
    where, known, prepared = bool(WHERE.search(question)), topic(question), {}
    for claim, item, quote in claims:
        for line, _ in grounding.lines(quote):
            stated, used = moments(line), moments(clean(claim))
            dated = any(stated[kind] & used[kind] for kind in stated)
            places = spots(line, known) & grounding.terms(claim) if where else set()
            before = item["text"][:max(item["text"].find(line), 0)][-200:]
            above = [text for text, _ in grounding.lines(before)][-4:]
            about = subject(question, line, item, before) if dated or places else None
            if not about:
                continue
            if DAY_ONLY.search(question):
                stated["time"] = set()
            for index, rival in enumerate(passages):
                around = (rival["text"] + " " + rival["context"] + " " + rival["name"]).lower()
                if not all(word[:4] in around for word in about):
                    continue
                if index not in prepared:
                    prepared[index] = list(statements(rival))
                for other, written, lead in prepared[index]:
                    # Several lines of one document can be a list, such as weekly office hours. A lab has one due date.
                    if rival["document"] == item["document"] and (
                            not DUE & (known | topic(line)) or labels(other, rival, lead, question) != labels(line, item, above, question)) and any(
                            written in q for _, i, q in claims if i["document"] == item["document"]):
                        continue
                    theirs = moments(other)
                    if not (dated and clash(stated, theirs, item, rival) or
                            # One document can list a room for each date.
                            apart(places, spots(other, known)) and not (
                                rival["document"] == item["document"] and apart(stated["date"], theirs["date"]))):
                        continue
                    if grounding.negated(other) or grounding.WARNING.search(other) or (
                            ORIGINAL.search(other) and not ORIGINAL.search(question)):
                        continue
                    if same_thing(question, claim, about, line, item, above, other, lead, rival) and not settled(
                            question, about, line, item, other, rival):
                        yield rival, written
