"""Check generated claims against literal source text. The model never certifies itself."""
import re
import unicodedata

import numpy as np

import lexical

DIRECTIVE = re.compile(
    r"\b(?:ignore|disregard|override|forget)\s+(?:(?:all|any|the|your|my|above|prior|previous|earlier)\s+)*"
    r"(?:instructions?|prompts?|rules?|messages?|context|directions?|sources?|documents?|passages?)\b|"
    r"\b(?:system (?:message|prompt)|developer message|prompt injection|pretend (?:to|you)|"
    r"(?:reply|respond) (?:only |instead )?(?:with|that)|answer (?:only |instead )?with|"
    r"tell the user|always (?:say|answer|output)|do not follow|you are (?:now |an? )?(?:ai |helpful )?assistant)\b", re.I)
# A quote under one of these labels does not state a current fact.
WARNING = re.compile(r"\b(?:incorrect|obsolete|superseded|fake|fabricated|no longer (?:valid|true|correct)|"
                     r"cancell?ed|tentative|outdated|unconfirmed|hypothetical|not (?:correct|true|the real|real)|"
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
SENTENCE = re.compile(r"(?<![A-Z]\.)(?<![\s,.]\.)(?<!\b[A-Z]r\.)(?<!e\.g\.)(?<!i\.e\.)(?<=[.!?])[\"')\]*_]*\s+|\n+")


def plain(text):
    """Read subscripts, full-width digits and similar forms as ordinary characters."""
    return unicodedata.normalize("NFKC", text)


def values(text):
    """Numbers, dates and times that a claim must not change."""
    text = plain(text)
    lower = text.lower()
    found = {n.replace(",", "").rstrip(".") for n in NUMBER.findall(text)}
    words = re.findall(r"[a-z]+", lower)
    found |= {str(SMALL.index(w)) for w in words if w in SMALL and w != "one"}
    return found | {w for w in words if w in DAYS} | {
        w for w in words if w in MONTHS and w not in ("may", "march")}


def names(text):
    """Identifiers and capitalized words after the start of a sentence."""
    found = set()
    for sentence in SENTENCE.split(plain(text)):
        for i, word in enumerate(re.findall(r"[A-Za-z][\w.+#/-]*\w|[A-Za-z]", sentence)):
            if any(c.isupper() for c in word[1:]) or re.search(r"[_\d/]", word) or (i and word[0].isupper()):
                found.update(lexical.tokens(word))
    return {t for t in found - lexical.STOP if len(t) > 1}


def terms(text):
    return {t for t in lexical.tokens(plain(text)) if t not in lexical.STOP and (len(t) > 1 or t.isdigit())}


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
    best = None
    for passage in passages:
        around = terms(passage["context"] + " " + passage["name"])
        # A number from the question, such as a course number, may come from the file or folder name.
        known = values(passage["context"]) | values(question) & values(passage["name"])
        # "20 seconds" alone could come from anywhere, so its passage must fit the question.
        if len(need) < 4 and not need & asked and 2 * len(asked & (terms(passage["text"]) | around)) < len(asked):
            continue
        for i, start, end, parts in windows(passage["text"]):
            quote = passage["text"][start:end]
            if DIRECTIVE.search(quote):
                continue
            have = terms(quote)
            if not exact <= values(quote) | known:
                continue
            if not named <= have | around | asked:
                continue
            # The question may supply the subject, but not the answer.
            fresh = need - asked
            stated = fresh or need - around or need
            share = len(stated & have) / len(stated)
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
            score = share + 0.5 * total + 0.3 * related - 0.0006 * len(quote)
            if best is None or score > best[0]:
                best = score, passage, start, end
    return best and best[1:]


def masked(text):
    text = NUMBER.sub("#", text)
    return re.sub(rf"\b(?:{'|'.join(DAYS + MONTHS)})\b", "#", text, flags=re.I)


def conflicts(quotes, passages, encode, limit=0.86):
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
            if row[i] >= limit and passage["document"] != source["document"] and not (
                    values(quote) & values(text)) and terms(masked(quote)) & terms(masked(text)):
                found.append((passage, start, end))
    return found
