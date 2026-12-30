"""Check generated claims against literal source text. The model never certifies itself."""
import re
from functools import lru_cache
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
HOURS = re.compile(r"\b(?<![\d.:])\d{1,2}:\d\d\b(?!:\d|\s*[ap]\.?m\b)", re.I)
PAST = re.compile(r"\b(?:was|were|originally)\b", re.I)
UNITS = {"%": "percent", "pt": "point", "pts": "point", "sec": "second", "secs": "second", "min": "minute",
         "mins": "minute", "hr": "hour", "hrs": "hour"}
MEASURE = re.compile(
    r"(\$)?((?:(?<![\w)\]])-)?\d[\d,]*(?:\.\d+)?)(?:[\s-]?(%|(?:percent|points?|pts?|thousand|million|billion|dollars?|"
    r"seconds?|secs?|ms|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?|pages?|bytes?|[kmg]i?b|mg|kg|g|ml|cm|mm|km)\b))?",
    re.I)
# "Submit by May 5" and "It is due May 5" go on about the subject before them.
UPDATED = re.compile(
    r"\b(?:new|now|updated?|corrections?|corrected|extensions?|extended|extends?|moved|moves|postponed|rescheduled|changed|"
    r"revised|edit|actually|delayed|pushed|deadline|instead|until|due date)\b", re.I)
# "The deadline was pushed to November 13" is about whatever came before. "The quiz deadline" is not.
CHANGED = re.compile(
    r"\b(?:now|updated?|correct(?:ed|ions?)?|extend(?:ed|s)?|extensions?|moved?|push(?:ed|es)?|postponed?|delayed?|reschedul\w+|"
    r"revised?|changed?|instead|edit|actually|(?:ha[sd]|have|got) until|it|"
    r"accepting submissions until|giving (?:everyone|you|us|students|the class) until|submit by|"
    r"(?:the|a|new|this|our|your|final|due)\s+(?:deadline|date|due date))\b", re.I)
OWNED = re.compile(
    r"\b(?!(?:the|an?|new|old|final|actual|correct|current|original|extended|revised|updated|this|that|our|your|its|due|submission)\b)"
    r"[a-z]\w*\s+(?:deadline|due date)\b|\b(?:deadline|date|extension)\s+(?:for|of|on)\s+(?!it\b|this\b|that\b|\d|"
    rf"(?:{MONTH}|{'|'.join(DAYS)})\b)", re.I)
CONTINUES = re.compile(
    r"\W*(?:(?:\w+\W+){0,3}(?:it|this|that|they|these|now|instead|moved|changed|extended)|"
    r"(?:(?:the|please|all|final|your)\s+)*(?:submit|submissions?|turn|hand|"
    r"upload|send|bring|read|deadline|due|last|opens?|closes?|starts?|ends?|times?|dates?|when|where|location|place|"
    r"room|reports|work|answers|you|we))\b", re.I)
FIELD = re.compile(r"[A-Z][\w /]{1,30}:")
ITEM = (r"lab|homework|hw|chapter|exam|midterm|quiz|week|project|problem|part|section|page|room|step|version|"
        r"lecture|figure|table|question|assignment|unit|module|sprint|phase")
LABEL = re.compile(rf"\b({ITEM})\s*#?(\d+)", re.I)
OTHER_ITEM = re.compile(rf"\b(?:{ITEM}|essay|report|proposal)\b", re.I)
OPPOSITES = [("at least", "at most"), ("before", "after"), ("minimum", "maximum"), ("more than", "less than")]
SENTENCE = re.compile(r"(?<!\b(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\.)(?<!\bSept\.)"
                      r"(?<![A-Z]\.)(?<![\s,.]\.)(?<!\b[A-Z]r\.)(?<!e\.g\.)(?<!i\.e\.)(?<=[.!?])[\"')\]*_]*\s+|\n+")


def plain(text):
    """Read subscripts, full-width digits and similar forms as ordinary characters."""
    return unicodedata.normalize("NFKC", text)


def dates(text):
    """Prefer 6 November in '6 November 20 points', but November 6 in 'Lab 4 November 6'."""
    start = 0
    while match := DATE.search(text, start):
        following = match[3] and DATE.match(text, match.start(4))
        if following:
            # An unknown heading can also be numbered, as in "Essay 4 November 6".
            prefix = text[start:match.start()].rstrip()
            day_first = re.search(r"\b(?:due|by|on|until|before|after)\W*$", prefix, re.I)
            time_after = re.match(r"\s*[ap]\.?m\b", text[following.end():], re.I)
            points_after = re.match(r"\s*(?:points?|pts?)\b", text[following.end():], re.I)
            if not (day_first or time_after or points_after):
                match = following
        yield match
        start = match.end()


def replace_dates(text, replacement):
    parts = []
    start = 0
    for match in dates(text):
        parts.extend((text[start:match.start()], replacement(match)))
        start = match.end()
    return "".join(parts) + text[start:]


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
    text = replace_dates(ADDRESS.sub(" ", text), date)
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
    for sentence in SENTENCE.split(plain(text)):
        for i, word in enumerate(re.findall(r"[A-Za-z][\w.+#/-]*\w|[A-Za-z]", sentence)):
            if any(c.isupper() for c in word[1:]) or re.search(r"[_\d/]", word) or (i and word[0].isupper()):
                found.update(lexical.tokens(word))
    dates = {lexical.stem(word) for word in [*MONTHS, *DAYS, "am", "pm"]}
    return {t for t in found - lexical.STOP - dates if len(t) > 1}


def terms(text):
    text = re.sub(r"\$(?=\d)", "dollar ", plain(text))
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
    # "The new deadline is November 13" names nothing else, so it updates what came before.
    if UPDATED.search(holders[-1]) and not topic(holders[-1]) - need - NEWS:
        return False
    return any(terms(part) & lacking and not stated(values(part), exact) for part in inside if part not in holders)


def kind(value):
    """Tell dates and times apart from other values."""
    if re.fullmatch(r"\d+/\d+", value) or value in DAYS or value in MONTHS:
        return "date"
    return "time" if re.fullmatch(r"[\d:]+[ap]m|\d+:\d+", value) else ""


def when(text):
    """The dates and times in a text."""
    return {v for v in values(text) if kind(v)}


def records(text):
    """Split a line with several dates so each keeps its own words. Yields (text, whether it reads "date: item")."""
    starts = []
    matches = list(dates(text))
    for match in sorted([*matches, *HOURS.finditer(text)], key=lambda m: m.start()):
        # In "The exam is on November 6: bring an ID" the subject comes first, so that is not a schedule.
        if re.match(r"\s*:(?!\d)", text[match.end():]) and (
                starts or re.fullmatch(r"\W*(?:due|by|on)?\W*", text[:match.start()], re.I)):
            starts.append(match.start())
    edges = {0, *starts, len(text)}
    if not starts:
        # "Lab 4 Nov 6, Lab 5 Nov 13" ends each part with its date. "Nov 6 to Nov 13" stays whole.
        leads = matches and not topic(text[:matches[0].start()])
        for left, right in zip(matches, matches[1:]):
            a, b = right.start(), left.end()
            if topic(text[b:a]) - {"through", "until", "till", "thru"}:
                edges.add(a if leads else b)
    edges = sorted(edges)
    for a, b in zip(edges, edges[1:]):
        if text[a:b].strip():
            yield text[a:b], any(a <= start < b for start in starts)


def undated(text):
    text = replace_dates(text, lambda m: " ")
    for pattern in (SLASHED, CLOCK):
        text = pattern.sub(" ", text)
    return text


def spelled(text):
    """Write Nov 13 as November 13. Lowercase "dec 5" may not be a date."""
    return replace_dates(text, lambda m: m[0] if (m[1] or m[4])[0].islower() else " ".join(
        [next(name for name in MONTHS if name.startswith((m[1] or m[4])[:3].lower())), str(int(m[2] or m[3]))]))


@lru_cache(4096)
def topic(text):
    """The words of a claim or line, leaving out dates and numbers."""
    return {term for term in terms(undated(text)) if not term.isdigit()} - set(map(lexical.stem, DAYS)) - {"am", "pm"}


def about(claim, text):
    """Share of a claim's subject found in a text. Lab 4 is never about Lab 5."""
    subject = LABEL.search(claim)
    if subject and (subject[1].lower(), subject[2]) not in labels(text):
        return 0
    need = topic(claim) - {"due"}
    return len(need & topic(text)) / len(need) if need else 0


NEWS = topic("new now edit actually moved back note update correction correct extension extend move change revise postpone reschedule delay push "
             "deadline due date everyone until instead")


def extra(claim, text):
    """Words a line adds to a claim. "A draft of the essay" or "Lab 4 opens" may be about something else."""
    return topic(text) - topic(claim) - {"due"}


def names_item(claim, text):
    """True for "The midterm is on May 5" or "Midterm: May 5", but not "The dean gave us more time, until May 5"."""
    text = replace_dates(CLOCK.sub(" @ ", text), lambda m: " @ ")
    text = re.sub(r"^\W*(?:(?:and|but|on|by|at)\b\W*)*", "", text, flags=re.I)
    verbs = topic(claim)
    words = re.findall(r"[\w'@]+|[:|,;]", text)[:7]
    for i, word in enumerate(words):
        if word in ",;" or word == "@" and i and words[i - 1].lower() in ("until", "of", "to", "through", "by"):
            return False
        if word in "@:|" or i and (word.lower() in ("is", "are", "was", "were", "will", "due") or terms(word) & verbs):
            return i > 0
    return False


def clause(claim, value):
    """The part of a claim that states a value: "lab 4 is due May 5" in "Lab 3 is due May 1 and lab 4 is due May 5"."""
    parts = re.split(r"\s*(?:[;,]|\band\b|\bbut\b)\s+", claim)
    part = next((part for part in parts if value in values(part)), claim)
    return part if LABEL.match(part) or re.match(r"the\b|[A-Z]", part) else claim


@lru_cache(64)
def lines(passage):
    # "Closes at 5 PM. Room 210" is two lines here, so that each keeps its own time.
    return [record for a, b in sentences(passage)
            for part in re.split(r"(?<=[AP]M\.)\s+(?=[A-Z])", passage[a:b]) for record in records(part)]


@lru_cache(64)
def schedule(passage):
    """Use the full passage to recognize a schedule even when a quote is just one row."""
    rows = set()
    leading = set()
    for text, scheduled in lines(passage):
        if scheduled:
            rows.add(text)
        first = DATE.search(text)
        if first and re.fullmatch(r"\W*(?:due|by|on)?\W*", text[:first.start()], re.I) and topic(text) - {"due"}:
            leading.add(text)
    return rows | leading if len(leading) > 1 else rows


@lru_cache(64)
def pairs(passage):
    """Match items to dates when they take turns on separate lines."""
    texts = [text for text, _ in lines(passage)]
    bare = [bool(when(text)) and not topic(text) for text in texts]
    if len(texts) < 4 or bare[0] == bare[-1]:
        return []
    step = 1 if bare[-1] else -1
    return [(texts[i - step], texts[i]) for i, date in enumerate(bare) if date and not bare[i - step]]


@lru_cache(256)
def rivals(claim, value, passage):
    """Lines that say just what the claim does, with another date."""
    part, wanted = clause(claim, value), when(claim)
    # Hours for the whole week do not rule out other hours on Sunday.
    days = {v for v in wanted if v in DAYS} if kind(value) == "time" else set()
    return [line for line, _ in lines(passage) if about(part, line) == 1
            # Where it is does not matter: "The midterm is on October 21 in Room 350."
            and not extra(part, re.sub(r"\b(?:in|at)\s.*", " ", line, flags=re.I | re.S))
            and not PAST.search(line) and stated(days, when(line))
            and any(kind(v) == kind(value) for v in when(line))
            # "Opens March 3 and closes April 9" states both dates, so neither rules out the other.
            and not any(stated({v}, when(line)) and clause(claim, v) == part for v in wanted)]


def dated(claim, quote, passage):
    """Whether the quote ties the claim's dates and times to their subject.

    False when one comes from a line about something else, and another line
    says just what the claim does with its own date. True when every date shares
    a line with its subject. None when neither is certain.
    """
    wanted, clear = when(claim), True
    for value in wanted:
        part = clause(claim, value)
        fit = lambda line: (about(part, line), -len(extra(part, line)))
        # A later line may replace this date.
        clear = clear and not any(UPDATED.search(line) and when(line) and not stated({value}, when(line))
                                  for line, _ in lines(passage))
        mine = [stated({value}, when(date)) for item, date in pairs(passage) if about(part, item) == 1]
        if mine and not any(mine) and any(stated({value}, when(date)) for _, date in pairs(passage)):
            return False
        for text, _ in lines(quote):
            if not stated({value}, values(text)):
                continue
            share, same, more = about(part, text), sum(kind(v) == "date" for v in when(text)), extra(part, text)
            clear = clear and share >= 0.5 and same == 1 and (share == 1 or not more) and not PAST.search(text) and (
                "due" not in topic(part) - topic(text) or not more)
            if text in schedule(passage) and (share < 0.5 or same > 1 or
                                              any(fit(line) > fit(text) for line in schedule(passage))):
                return False
            subject = LABEL.search(part)
            other = subject and not share and any(name == subject[1].lower() for name, _ in labels(text))
            another_item = any(terms(m[0]) & more for m in OTHER_ITEM.finditer(text))
            follows = not more - NEWS or not OWNED.search(text) and not another_item and (
                not names_item(part, text) or CONTINUES.match(text) or CHANGED.search(text))
            if share < 1 and (other or not follows) and rivals(claim, value, passage):
                return False
    return bool(wanted) and clear or None


def support(claim, question, passages):
    """Find the shortest quote that contains what a claim says, or None.

    Every number, date and name must appear in the quote or its headings, most
    other words must too, and the quote must not reverse or disown the claim.
    """
    need, exact = terms(claim) - DENIALS, values(claim)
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
            if not stated(exact, values(quote) | known) or reversed_claim(claim, quote):
                continue
            tied = dated(claim, quote, passage["text"])
            if tied is False:
                continue
            # Nov 13 is the same as November 13, once it is clear what the date is for.
            # Jan and April can also be people.
            write = spelled if tied and not {m[:n] for m in MONTHS for n in (3, 9)} & topic(claim) else str
            needed, titles, topics = terms(write(claim)) - DENIALS, names(write(claim)), terms(write(question))
            have = terms(write(quote))
            if not titles <= have | around | topics:
                continue
            # The question may supply the subject, but not the answer.
            fresh = needed - topics
            evidence = fresh or needed - around or needed
            share = len(evidence & have) / len(evidence)
            if not fresh and share < 0.8:
                continue
            total = len(needed & (have | around)) / len(needed)
            if share < 0.6 or total < 0.6:
                continue
            before = passage["text"][parts[i - 1][0]:start] if i else passage["before"] + "\n" + passage["context"]
            after = passage["text"][end:] or passage["after"]
            if not WARNING.search(claim) and (
                    any(WARNING.search(part) for part in (before[-200:], quote)) or CONDITION.match(after)):
                continue
            if negated(claim) != negated(quote) and not (negated(quote) and len(have) > 2.5 * len(needed)):
                continue
            related = len(topics & (have | around)) / max(len(topics), 1)
            if mixes_records(passage["text"], parts, start, end, needed - around, exact - known):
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
