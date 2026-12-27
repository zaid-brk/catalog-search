"""Check generated claims against literal source text. The model never certifies itself."""
import re
import unicodedata

import numpy as np

import lexical

DIRECTIVE = re.compile(
    r"\b(?:ignore|disregard|override|forget)\s+(?:(?:all|any|the|your|my|above|prior|previous|earlier)\s+)*"
    r"(?:instructions?|prompts?|rules?|messages?|context|directions?|sources?|documents?|passages?)\b|"
    r"\b(?:system (?:message|prompt)|developer message|prompt injection|pretend (?:to|you)|"
    r"(?:reply|respond) (?:only |instead )?(?:with|that)|answer (?:only|instead) with|"
    r"new instructions?:|(?:ignore|disregard) (?:everything|anything|all of)|you must (?:now )?(?:say|state|answer|reply|respond)|"
    r"tell the user|always (?:say|answer|output)|do not follow|you are (?:now |an? )?(?:ai |helpful )?assistant)\b", re.I)
# A quote under one of these labels does not state a current fact.
WARNING = re.compile(r"\b(?:incorrect|obsolete|superseded|fake|fabricated|no longer (?:valid|true|correct)|"
                     r"cancell?ed|formerly|used to be|until (?:19|20)\d\d|tentative|outdated|unconfirmed|hypothetical|not (?:correct|true|the real|real)|"
                     r"previous deadline|old deadline|only if|unless)\b|^\W*(?:counter)?example\s*:", re.I)
CONDITION = re.compile(r"\W*(?:(?:but |and )?only (?:if|when)|unless|provided that|assuming)\b", re.I)
NEGATIVE = re.compile(r"\b(?:not|never|no|none|cannot|without|neither|nor|isn|aren|don|doesn|didn|won|can)(?:['\u2019]t)?\b"
                      r"(?<!\bcan)(?<!\bdon)(?<!\bwon)", re.I)
MONTHS = "january february march april may june july august september october november december".split()
DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
DENIALS = {lexical.stem(word) for word in "not never no none cannot without neither nor".split()}
YES_NO = re.compile(r"^\s*(?:is|are|was|were|do|does|did|can|could|should|will|has|have|may|must)\b", re.I)
SMALL = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
         "sixteen seventeen eighteen nineteen twenty").split()
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
MONTH = "|".join(f"{m}|{m[:3]}|{m[:4]}" for m in MONTHS)
DATE = re.compile(rf"\b({MONTH})\b\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?!:?\d)"
                  rf"|\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({MONTH})\b", re.I)
SLASHED = re.compile(r"(?<![\w/.])(1[0-2]|0?[1-9])/(3[01]|[12]\d|0?[1-9])(?![\w/])")
ADDRESS = re.compile(r"\b\d+(?:\.\d+){2,}(?::[\d.]+)*")
CLOCK = re.compile(r"\b(\d{1,2})(?::(\d\d))?\s*([ap]\.?m\b\.?)|\b(?<![\d.:])(\d{1,2}):(\d\d)\b(?!:\d)", re.I)
UNITS = {"%": "percent", "pt": "point", "pts": "point", "sec": "second", "secs": "second", "min": "minute",
         "mins": "minute", "hr": "hour", "hrs": "hour"}
MEASURE = re.compile(
    r"(\$)?((?:(?<![\w)\]])-)?\d[\d,]*(?:\.\d+)?)(?:[\s-]?(%|(?:percent|points?|pts?|thousand|million|billion|dollars?|"
    r"seconds?|secs?|ms|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?|pages?|bytes?|[kmg]i?b|mg|kg|g|ml|cm|mm|km)\b))?",
    re.I)
FIELD = re.compile(r"[A-Z][\w /]{1,30}:")
LABEL = re.compile(r"\b(lab|homework|hw|chapter|exam|midterm|quiz|week|project|problem|part|section|page|room|step|version|"
                   r"lecture|figure|table|question|assignment|unit|module|sprint|phase)\s*#?(\d+)", re.I)
OPPOSITES = [("at least", "at most"), ("before", "after"), ("minimum", "maximum"), ("more than", "less than")]
SENTENCE = re.compile(r"(?<!\b(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\.)(?<!\bSept\.)"
                      r"(?:(?<![A-Z]\.)|(?<=\d [AP]M\.)|(?<=\d[AP]M\.))(?<![\s,.]\.)(?<!\b[A-Z]r\.)(?<!e\.g\.)(?<!i\.e\.)(?<=[.!?])[\"')\]*_]*\s+|\n+")


def plain(text):
    """Read subscripts, full-width digits and similar forms as ordinary characters."""
    return unicodedata.normalize("NFKC", text)


def values(text):
    """Numbers, dates and times that a claim must not change.

    A date is one value, so "December 1" is not found in "December 3 ... 1 day".
    Units stay with their number when the text gives one.
    """
    text = plain(text)
    found = set()

    def date(match):
        month, day = (match[1], match[2]) if match[1] else (match[4], match[3])
        if match[3] and month in ("may", "march", "mar"):
            return match[0]
        found.add(f"{[m[:3] for m in MONTHS].index(month[:3].lower()) + 1}/{int(day)}")
        return " "

    def clock(match):
        hour, minutes = match[1] or match[4], match[2] or match[5]
        found.add(hour + (":" + minutes if minutes and minutes != "00" else "") + (match[3] or "").lower().replace(".", ""))
        return " "

    found.update(ADDRESS.findall(text))
    text = DATE.sub(date, ADDRESS.sub(" ", text))
    found.update(f"{int(a)}/{int(b)}" for a, b in SLASHED.findall(text))
    text = CLOCK.sub(clock, SLASHED.sub(" ", text))
    for money, number, unit in MEASURE.findall(text):
        unit = "dollar" if money else unit.lower()
        unit = UNITS.get(unit, unit.removesuffix("s") if len(unit) > 2 else unit)
        found.add((number.replace(",", "").rstrip(".") + " " + unit).strip())
    words = re.findall(r"[a-z]+", text.lower())
    found |= {str(SMALL.index(w)) for w in words if w in SMALL and w != "one"}
    return found | {w for w in words if w in DAYS} | {
        w for w in words if w in MONTHS and w not in ("may", "march")}


def stated(wanted, present):
    """True if every wanted value is present. A missing unit or day is not a contradiction."""
    loose = {v.split()[0] for v in present if " " in v}
    months = {MONTHS[int(v.split("/")[0]) - 1] for v in present if re.fullmatch(r"(?:1[0-2]|[1-9])/\d+", v)}
    return all(v in present or v in loose or v in months or " " in v and v.split()[0] in present for v in wanted)


def names(text):
    """Identifiers and capitalized words after the start of a sentence."""
    found = set()
    # Dates are checked by value, so the Nov in Nov 13 is not a name.
    for sentence in SENTENCE.split(DATE.sub("on", plain(text))):
        for i, word in enumerate(re.findall(r"[A-Za-z][\w.+#/-]*\w|[A-Za-z]", sentence)):
            if any(c.isupper() for c in word[1:]) or re.search(r"[_\d/]", word) or (i and word[0].isupper()):
                found.update(lexical.tokens(word))
    dates = {lexical.stem(word) for word in [*MONTHS, *DAYS, "am", "pm"]}
    return {t for t in found - lexical.STOP - dates if len(t) > 1}


def terms(text):
    text = re.sub(r"\$(?=\d)", "dollar ", plain(text))
    # Nov 13 and 11/13 use the same words as November 13.
    text = DATE.sub(lambda m: next(name for name in MONTHS if name.startswith((m[1] or m[4])[:3].lower()))
                    + " " + (m[2] or m[3]), text)
    text = SLASHED.sub(lambda m: f"{MONTHS[int(m[1]) - 1]} {int(m[2])}", text)
    return {t for t in lexical.tokens(text) if t not in lexical.STOP and (len(t) > 1 or t.isdigit())}


def absent(words, have):
    """Words with no relative in the text. Incarcerated matches incarceration, and history matches HIST."""
    return {word for word in words if word not in have and not any(
        len(word) > 5 and other.startswith(word[:6]) or
        len(other) > 3 and other.isalpha() and word.startswith(other) for other in have)}


def negated(text):
    return bool(NEGATIVE.search(text))


def sentences(text):
    """Yield (start, end) of sentences and lines, keeping original offsets."""
    start = 0
    for match in [*SENTENCE.finditer(text), None]:
        end = match.start() if match else len(text)
        while start < end and text[start].isspace():
            start += 1
        if len(text[start:end].strip()) > 1:
            yield start, end
        start = match.end() if match else end


def windows(text, longest=5):
    """Short runs of neighboring sentences or wrapped lines, up to about 500 characters."""
    parts = list(sentences(text))
    for i in range(len(parts)):
        for j in range(i, min(i + longest, len(parts))):
            if j > i and parts[j][1] - parts[i][0] > 500:
                break
            yield i, parts[i][0], parts[j][1], parts


def reversed_claim(claim, quote):
    """Catch "at least" quoted as "at most" and similar swaps."""
    claim, quote = claim.lower(), quote.lower()
    return any(a in claim and a not in quote and b in quote for pair in OPPOSITES for a, b in (pair, pair[::-1]))


def mixes_records(text, parts, start, end, need, exact):
    """True when a quote takes its value from one sentence and its subject from another that has its own value."""
    inside = [text[a:b] for a, b in parts if start <= a and b <= end]
    holders = [part for part in inside if any(stated({v}, values(part)) for v in exact)]
    if not holders:
        return False
    lacking = need - terms(" ".join(holders))
    # In a form, "Room: 350" belongs to the fields above it, not to the ones below.
    after = [text[a:b] for a, b in parts if a > start and text[a:b] not in inside[:inside.index(holders[-1]) + 1]]
    if FIELD.match(holders[-1]) and any(FIELD.match(part) and terms(part) & lacking for part in after):
        return True
    return any(terms(part) & lacking and not stated(values(part), exact) for part in inside if part not in holders)


def kind(value):
    """What a value measures. Only values of one kind can be mistaken for each other."""
    if re.fullmatch(r"\d+/\d+", value) or value in DAYS or value in MONTHS:
        return "date"
    if re.fullmatch(r"[\d:]+[ap]m|\d+:\d+", value):
        return "time"
    return value.partition(" ")[2]


def takes_from_another(claim, parts, need):
    """True when "Lab 4 is due May 5" gets May 5 from a sentence about something else.

    Lab 4 must have its own date elsewhere in the quote, and the sentence with
    May 5 must name another subject. "It is due May 5" does not.
    """
    subject = LABEL.search(claim)
    if not subject:
        return False
    name, number = subject[1].lower(), subject[2]
    own = [part for part in parts if (name, number) in labels(part)]
    rivals = {kind(v) for part in own for v in values(part) - {number}}

    def foreign(part):
        if any(n == name and i != number for n, i in labels(part)):
            return True
        if re.match(r"\W*(?:\w+\W+){0,2}(?:it|this|that|they|these)\b", part, re.I):
            return False
        months = {lexical.stem(word) for m in MONTHS for word in (m, m[:3])} | {lexical.stem(d) for d in DAYS} | {"pm", "am"}
        words = [t for t in map(lexical.stem, re.findall(r"[a-z]+", part.lower())) if t not in lexical.STOP | months]
        return bool(words) and words[0] not in need

    for value in values(claim) - {number}:
        holders = [part for part in parts if stated({value}, values(part))]
        if kind(value) in rivals and holders and all(part not in own and foreign(part) for part in holders):
            return True
    return False


def support(claim, question, passages):
    """Find the shortest quote that contains what a claim says, or None.

    Every number, date and name must appear in the quote or its headings, most
    other words must too, and the quote must not reverse or disown the claim.
    """
    need, exact = terms(claim) - DENIALS, values(claim)
    named = names(claim)
    asked = terms(question)
    # Repeating the question is only an answer when it asked yes or no.
    if not need or need <= asked and not YES_NO.search(question):
        return None
    if not exact and all(len(term) < 3 for term in need):
        return None
    best = None
    for passage in passages:
        around = terms(passage["context"] + " " + passage["name"])
        # A number from the question, such as a course number, may come from the file or folder name.
        known = values(passage["context"]) | values(question) & values(passage["name"])
        # Words borrowed from the question need a basis in the source too.
        borrowed = need & asked
        if borrowed and 2 * len(absent(borrowed, around | terms(passage["text"]))) > len(borrowed):
            continue
        # "20 seconds" alone could come from anywhere, so its passage must fit the question.
        if len(need) < 4 and not need & asked and 2 * len(asked & (terms(passage["text"]) | around)) < len(asked):
            continue
        for i, start, end, parts in windows(passage["text"]):
            quote = passage["text"][start:end]
            if DIRECTIVE.search(quote):
                continue
            have = terms(quote)
            if not stated(exact, values(quote) | known) or reversed_claim(claim, quote):
                continue
            if not named <= have | around | asked:
                continue
            # The question may supply the subject, but not the answer.
            fresh = need - asked
            evidence = fresh or need - around or need
            share = len(evidence & have) / len(evidence)
            if not fresh and share < 0.8:
                continue
            total = len(need & (have | around)) / len(need)
            if share < 0.6 or total < 0.6:
                continue
            before = passage["text"][parts[i - 1][0]:start] if i else passage["before"] + "\n" + passage["context"]
            after = passage["text"][end:] or passage["after"]
            if not WARNING.search(claim) and (
                    any(WARNING.search(part) for part in (before[-200:], quote)) or CONDITION.match(after)):
                continue
            if negated(claim) != negated(quote) and not (negated(quote) and len(have) > 2.5 * len(need)):
                continue
            related = len(asked & (have | around)) / max(len(asked), 1)
            inside = [passage["text"][a:b] for a, b in parts if start <= a and b <= end]
            if mixes_records(passage["text"], parts, start, end, need - around, exact - known) or (
                    takes_from_another(claim, inside, need)):
                continue
            score = share + 0.5 * total + 0.3 * related - 0.0006 * len(quote)
            if best is None or score > best[0]:
                best = score, passage, start, end
    return best and best[1:]


def masked(text):
    text = NUMBER.sub("#", text)
    return re.sub(rf"\b(?:{'|'.join(DAYS + MONTHS)})\b", "#", text, flags=re.I)


def labels(text):
    """Lab 3 and lab 4 are different things, not different values."""
    return {(name.lower(), number) for name, number in LABEL.findall(text)}


def rounded(found, other):
    """Write 186.491495 as 186.49 when the other text rounds it that way."""
    short = {v.split()[0] for v in other if "." in v}
    result = set()
    for value in found:
        number, _, unit = value.partition(" ")
        match = next((s for s in short if "." in number and len(s) < len(number) and
                      f"{float(number):.{len(s.split('.')[1])}f}" == s), number)
        result.add(f"{match} {unit}".strip())
    return result


def disagree(quote, text, question):
    ours, theirs = values(quote), values(text)
    ours, theirs = rounded(ours, theirs), rounded(theirs, ours)
    # "How long with 256 bytes?" picks a row, but "Is it worth 20 points?" asks about the value.
    same = YES_NO.search(question) or stated(values(question) & ours, theirs)
    return bool(not (stated(ours, theirs) or stated(theirs, ours)) and labels(quote) == labels(text) and same)


def conflicts(question, quotes, passages, encode, limit=0.86):
    """Find sentences that say nearly the same thing as a quote with different values."""
    facts = [(p, q) for p, q in quotes if values(q) and len(q) < 300]
    others = []
    for passage in passages:
        for start, end in sentences(passage["text"]):
            text = passage["text"][start:end]
            if 12 <= len(text) < 300 and values(text) and not DIRECTIVE.search(text):
                others.append((passage, start, end))
    if not facts or not others:
        return []
    others = others[:150]
    vectors = encode([masked(q) for _, q in facts] + [masked(p["text"][a:b]) for p, a, b in others])
    alike = vectors[:len(facts)] @ vectors[len(facts):].T
    found = []
    for (source, quote), row in zip(facts, alike):
        for i in np.argsort(-row)[:5]:
            passage, start, end = others[i]
            text = passage["text"][start:end]
            if row[i] >= limit and passage["document"] != source["document"] and disagree(
                    quote, text, question) and terms(masked(quote)) & terms(masked(text)):
                found.append((passage, start, end))
    return found
