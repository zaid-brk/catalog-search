"""Turn what someone remembers into ranked documents and passages."""
from calendar import monthrange
from collections import namedtuple
from datetime import date, timedelta
import re
import zlib

import numpy as np

import lexical

MONTHS = "january february march april may june july august september october november december".split()
MONTH = "|".join(f"{m}|{m[:3]}" for m in MONTHS)
DATES = re.compile(
    rf"\b(?:(?:from|in|during|since|around|about|of|for|back in|saved in|dated)\s+)*(?:(early|mid|middle of|late)[\s-]+)?"
    rf"({MONTH})\b\.?(?:\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?!\d))?(?:,?\s+(20\d\d))?", re.I)
RELATIVE = re.compile(r"\b(?:from\s+)?(today|yesterday|this week|last week|this month|last month)\b", re.I)
# Words that ask for a file, not words that describe it.
ASKING = re.compile(
    r"^\s*(?:please\s+)?(?:(?:can|could) you\s+)?(?:(?:help me\s+)?(?:find|locate|look for|search for|show me|pull up|open|get)\b"
    r"|where(?:\s+(?:is|are|was|were|did i (?:put|save)))\b|i(?:'m| am) looking for|there (?:was|is)\b"
    r"|(?:which|what)\s+(?:was |is )?(?:the\s+)?(?:documents?|files?|pdfs?|notes?|slides|reports?|lectures?)\b(?:\s+(?:was|is))?)", re.I)
FILLER = re.compile(
    r"\b(?:(?:that|the|those|a|an|my|some)\s+)?(?:documents?|files?|thing|something)\s+(?:that|which|about|where|i|we)?\b"
    r"|\b(?:where|that|which) (?:i|we)\b|\b(?:mentioned|discuss(?:es|ed)?|talk(?:s|ed)? about|explain(?:s|ed)|described?|describing|covering)\b", re.I)
KINDS = [(re.compile(r"\b(?:slides?|decks?|power ?points?|presentations?|lectures?|pptx?)\b", re.I), "slides"),
         (re.compile(r"\bpdfs?\b", re.I), "pdf"), (re.compile(r"\b(?:docx?|word (?:doc|document|file))\b", re.I), "docx"),
         (re.compile(r"\b(?:web ?pages?|html)\b", re.I), "html"), (re.compile(r"\bmarkdown\b", re.I), "md")]
QUESTION = re.compile(r"^\s*(?:who|what|when|why|how|which|does|do|did|is|are|can|could|should|was|were|compare|"
                      r"explain|summari[sz]e|list)\b", re.I)

# With only these and a date or file type, a search is for any such file.
ANY = re.compile(r"\b(?:all|s|documents?|files?|notes?|(?:any|every|some)?things?|stuff|modified|edited|changed|saved|recent|new)\b", re.I)


def named_kinds(words):
    """Search terms that ask for a kind of file. Read before stemming, which turns "sliding" into "slid" too."""
    return {lexical.stem(word.lower()): kind for word in lexical.WORD.findall(words)
            for pattern, kind in KINDS if pattern.search(word)}


Query = namedtuple("Query", "text words terms kinds period corrected subject")


def intent(text):
    """Guess find or ask. Explicit commands always override this."""
    if ASKING.search(text):
        return "find"
    return "ask" if QUESTION.search(text) or text.rstrip().endswith("?") else "find"


def period(text, today=None):
    """Return (start, end, matched text) for one approximate date in the text."""
    today = today or date.today()
    match = RELATIVE.search(text)
    if match:
        name = match[1].lower()
        monday = today - timedelta(today.weekday())
        first = today.replace(day=1)
        spans = {"today": (today, today), "yesterday": (today - timedelta(1),) * 2,
                 "this week": (monday, today), "last week": (monday - timedelta(7), monday - timedelta(1)),
                 "this month": (first, today),
                 "last month": ((first - timedelta(1)).replace(day=1), first - timedelta(1))}
        return *spans[name], match[0]
    for match in DATES.finditer(text):
        part, name, day, year = match.groups()
        # "may" and "march" are usually ordinary words unless something marks a date.
        if name.lower() in ("may", "march", "mar") and not (
                part or day or year or re.match(r"(?:from|in|during|since|around|of)\b", match[0], re.I)):
            continue
        month = [m[:3] for m in MONTHS].index(name[:3].lower()) + 1
        year = int(year) if year else today.year - (month > today.month)
        last = monthrange(year, month)[1]
        if day and 1 <= int(day) <= last:
            start = end = int(day)
        else:
            start, end = {"early": (1, 11), "mid": (9, 22), "middle of": (9, 22), "late": (19, last)}.get(
                (part or "").lower(), (1, last))
        return date(year, month, start), date(year, month, end), match[0]
    return None


def understand(text, keywords, names, real=lambda word: False, today=None):
    """Clean up a query. `real` spots ordinary words that are absent, not misspelled."""
    if not text.strip():
        raise ValueError("Enter a question.")
    found = period(text, today)
    words = text.replace(found[2], " ") if found else text
    kinds = {kind for pattern, kind in KINDS if pattern.search(words)}
    subject = ANY.sub(" ", ASKING.sub(" ", words))
    for pattern, _ in KINDS:
        subject = pattern.sub(" ", subject)
    subject = any(lexical.stem(word.lower()) not in lexical.STOP for word in lexical.WORD.findall(subject))
    words = FILLER.sub(" ", ASKING.sub(" ", words))
    corrected = {}

    def repair(match):
        term = lexical.stem(match[0].lower())
        if term in names or term in lexical.STOP or real(match[0]):
            return match[0]
        better = keywords.correct(term)
        if better:
            corrected[match[0]] = better
        return better or match[0]

    words = " ".join(lexical.WORD.sub(repair, words).split()).strip(" ?.,") or text
    return Query(text, words, lexical.query_terms(words), kinds, found and found[:2], corrected, subject)


def sketch(text, size=64):
    """Keep the smallest shingle hashes so near copies can be recognized cheaply."""
    words = lexical.WORD.findall(text.lower())
    hashes = {zlib.crc32(" ".join(words[i:i + 4]).encode()) for i in range(max(1, len(words) - 3))}
    return sorted(hashes)[:size]


def similar(a, b):
    if not a or not b or min(len(a), len(b)) < 16:
        return a == b
    size = min(len(a), len(b))
    union = sorted({*a, *b})[:size]
    return len({*a} & {*b} & {*union}) / size >= 0.5


class Catalog:
    """Arrays for one snapshot that let a query score every passage and document."""

    def __init__(self, meta, keywords):
        self.ids = list(meta["passages"])
        self.rows = list(meta["passages"].values())
        self.docs = list(meta["documents"])
        self.info = list(meta["documents"].values())
        position = {key: i for i, key in enumerate(self.docs)}
        self.owner = np.array([position[row["document"]] for row in self.rows], dtype=np.int32)
        self.keywords = keywords
        self.names = [set(lexical.tokens(doc["name"])) for doc in self.info]
        self.titles = [set(lexical.tokens(doc["title"])) for doc in self.info]
        self.known = set().union(*self.names, *self.titles)

    def per_document(self, values, floor=0.0):
        result = np.full(len(self.docs), floor, dtype=np.float32)
        np.maximum.at(result, self.owner, values)
        return result

    def naming(self, query, fields):
        """Weighted share of the query found in each document's name or title.

        Folder names are often abbreviated, so HIST counts for history. Asking
        for slides counts as naming a deck even when its filename says L07.
        """
        found = np.zeros((len(query.terms), len(self.docs)), dtype=bool)
        kinds = named_kinds(query.words)
        for i, term in enumerate(query.terms):
            short = {term[:n] for n in range(4, len(term))} if term.isalpha() else set()
            for j, names in enumerate(fields):
                found[i, j] = term in names or bool(short & names) or bool(
                    term in kinds and self.matches_kind(self.info[j], {kinds[term]}))
        rarity = np.log1p((len(self.docs) - found.sum(1) + 0.5) / (found.sum(1) + 0.5))
        return rarity @ found / max(rarity.sum(), 1e-9)

    def phrase(self, query, passage):
        """Mark passages holding the exact words in order, among the best candidates."""
        words = [w.lower() for w in lexical.WORD.findall(query.words)]
        marks = np.zeros(len(self.rows), dtype=np.float32)
        if len(words) > 1:
            pattern = re.compile(r"(?<![^\W_])" + r"[\W_]+".join(map(re.escape, words)) + r"(?![^\W_])", re.I)
            for r in np.argsort(-passage, kind="stable")[:400]:
                marks[r] = passage[r] > 0 and bool(pattern.search(self.rows[r]["text"]))
        return marks

    def features(self, query, similarity, allowed):
        """Score passages, then combine evidence for each document."""
        keyword, coverage = self.keywords.score(query.terms)
        visible = allowed[self.owner]
        keyword, coverage = keyword * visible, coverage * visible
        top = keyword.max(initial=0)
        passage = np.where(visible, similarity + 0.35 * coverage + 0.15 * (keyword / top if top else 0), -1)
        passage += 0.2 * self.phrase(query, keyword)
        best = self.per_document(passage, -1)
        # Words can be spread over a whole document rather than one passage.
        spread = np.zeros(len(self.docs), dtype=np.float32)
        total = 0
        for term in query.terms:
            weight = self.keywords.idf(term)
            total += weight
            i = self.keywords.vocabulary.get(term)
            if i is not None:
                rows = self.keywords.rows[self.keywords.starts[i]:self.keywords.starts[i + 1]]
                spread[np.unique(self.owner[rows])] += weight
        spread /= total or 1
        named, titled = self.naming(query, self.names), self.naming(query, self.titles)
        kind = np.array([self.matches_kind(doc, query.kinds) for doc in self.info])
        # The right kind counts for more when the document also has the other words. "Lecture" alone fits every deck.
        kinds = named_kinds(query.words)
        fit = kind * self.per_document(self.keywords.score([term for term in query.terms if term not in kinds])[1])
        return passage, dict(best=best, spread=spread, nearest=self.per_document(similarity, -1),
                             covered=self.per_document(coverage), named=named, whole=named > 0.99, titled=titled,
                             kind=kind, fit=fit,
                             period=np.array([self.matches_period(doc, query.period) for doc in self.info]))

    @staticmethod
    def matches_kind(doc, kinds):
        return float(bool(kinds) and any(doc["slides"] if kind == "slides" else doc["kind"] == kind
                                         for kind in kinds))

    @staticmethod
    def matches_period(doc, span):
        if not span:
            return 0.0
        day = date.fromtimestamp(doc["modified"] / 1e9)
        away = max((span[0] - day).days, (day - span[1]).days, 0)
        return max(0.0, 1 - away / 10)


WEIGHTS = dict(best=1.0, spread=0.25, named=0.4, whole=0.6, titled=0.15, kind=0.12, fit=0.15, period=0.35)


def close(query, features):
    """False when a document is only the nearest thing, not a likely match. Set with private questions."""
    likely = bool(features["named"] >= 0.5 or features["covered"] >= 0.8 or
                  features["nearest"] + 0.15 * features["covered"] >= 0.44)
    if not query.subject and (query.period or query.kinds):
        # "Lecture" can mean slides or a file with that name.
        return (not query.period or features["period"] >= 1) and (not query.kinds or features["kind"] > 0 or likely)
    return likely


def combine(features):
    return sum(weight * features[name] for name, weight in WEIGHTS.items())
