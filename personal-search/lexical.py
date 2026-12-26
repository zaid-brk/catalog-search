"""Keyword index saved with each snapshot. Handles identifiers, word endings and typos."""
from collections import Counter
import re

import numpy as np

WORD = re.compile(r"[^\W_]+")
PIECE = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+|[^\W\d_A-Za-z]+")
COMMON = """a an and are as at be been but by can could did do does for from had has have how i if in
into is it its me my of on or our should so than that the their them then there these they this those to
was we were what when where which who why will with would you your about""".split()


def stem(word):
    """Fold common English endings. Both sides use it, so it only has to be consistent."""
    if len(word) > 4 and word.isalpha():
        if word.endswith(("ies", "ie")):
            word = word[:word.rindex("ie")] + "y"
        elif word.endswith(("sses", "shes", "ches", "xes", "zes")):
            word = word[:-2]
        elif word.endswith("s") and not word.endswith(("ss", "us", "is")):
            word = word[:-1]
        for ending in ("ing", "ed"):
            root = word[:-len(ending)]
            if word.endswith(ending) and len(root) >= 4 and re.search("[aeiouy]", root):
                word = root[:-1] if root[-1] == root[-2] and root[-1] not in "ls" else root
                break
        if len(word) > 4 and word.endswith("e"):
            word = word[:-1]
    elif len(word) == 4 and word.isalpha() and word.endswith("s") and word[-2] not in "sui":
        word = word[:-1]
    return word


STOP = frozenset(COMMON) | {stem(word) for word in COMMON}


def tokens(text):
    """Index L31 and introProbability both whole and in parts."""
    for word in WORD.findall(text):
        yield stem(word.lower())
        if len(word) > 1 and not (word.islower() or word.isdigit()):
            parts = PIECE.findall(word)
            if len(parts) > 1:
                yield from (stem(part.lower()) for part in parts if len(part) > 1 or part.isdigit())
        elif any(c.isdigit() for c in word) and any(c.isalpha() for c in word):
            yield from (stem(part) for part in PIECE.findall(word) if len(part) > 1 or part.isdigit())


def query_terms(text):
    found = list(dict.fromkeys(tokens(text)))
    return [t for t in found if t not in STOP and (len(t) > 1 or t.isdigit())] or found


def build(texts):
    vocabulary, rows, terms, counts = {}, [], [], []
    # Remember one readable spelling per stem so corrections can be shown and encoded.
    spelling = {}
    for text in texts:
        for word in WORD.findall(text):
            spelling.setdefault(stem(word.lower()), word.lower())
    lengths = np.zeros(len(texts), dtype=np.float32)
    for row, text in enumerate(texts):
        found = Counter(tokens(text))
        lengths[row] = sum(found.values())
        for term, count in found.items():
            rows.append(row)
            terms.append(vocabulary.setdefault(term, len(vocabulary)))
            counts.append(count)
    rows, terms = np.array(rows, dtype=np.int32), np.array(terms, dtype=np.int32)
    order = np.argsort(terms, kind="stable")
    join = lambda items: np.frombuffer("\n".join(items).encode(), dtype=np.uint8)
    return dict(words=join(vocabulary), spelling=join(spelling.get(word, word) for word in vocabulary),
                starts=np.searchsorted(terms[order], np.arange(len(vocabulary) + 1)).astype(np.int64),
                rows=rows[order], counts=np.array(counts, dtype=np.float32)[order], lengths=lengths)


def distance(a, b, limit):
    """Edit distance counting a swapped pair as one edit, or limit + 1 when larger."""
    before, previous = None, list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            cost = min(previous[j] + 1, row[-1] + 1, previous[j - 1] + (x != y))
            if before and j > 1 and x == b[j - 2] and a[i - 2] == y:
                cost = min(cost, before[j - 2] + 1)
            row.append(cost)
        if min(row) > limit:
            return limit + 1
        before, previous = previous, row
    return previous[-1]


class Keywords:
    def __init__(self, data):
        words = bytes(data["words"]).decode()
        self.vocabulary = {word: i for i, word in enumerate(words.split("\n"))} if words else {}
        self.spelling = bytes(data["spelling"]).decode().split("\n")
        self.starts, self.rows, self.counts = data["starts"], data["rows"], data["counts"]
        self.size = len(data["lengths"])
        average = float(data["lengths"].mean()) if self.size else 1
        self.norms = 1.2 * (0.25 + 0.75 * data["lengths"] / max(average, 1))

    def frequency(self, term):
        i = self.vocabulary.get(term)
        return 0 if i is None else int(self.starts[i + 1] - self.starts[i])

    def idf(self, term):
        n = self.frequency(term)
        return float(np.log1p((self.size - n + 0.5) / (n + 0.5)))

    def correct(self, term):
        """Closest indexed word for a stem that appears nowhere, or None."""
        if len(term) < 4 or not term.isalpha() or term in self.vocabulary:
            return None
        limit = 1 if len(term) < 6 else 2
        best = None
        for word in self.vocabulary:
            if abs(len(word) - len(term)) > limit or word[0] != term[0] or not word.isalpha():
                continue
            edits = distance(term, word, limit)
            if edits <= limit:
                key = (edits, -self.frequency(word))
                if best is None or key < best[0]:
                    best = key, word
        return best and self.spelling[self.vocabulary[best[1]]]

    def score(self, terms):
        """BM25 for every passage, and each passage's share of the query's weight."""
        scores, coverage = np.zeros((2, self.size), dtype=np.float32)
        total = 0
        for term in terms:
            weight = self.idf(term)
            total += weight
            i = self.vocabulary.get(term)
            if i is None:
                continue
            part = slice(self.starts[i], self.starts[i + 1])
            rows, counts = self.rows[part], self.counts[part]
            scores[rows] += weight * counts * 2.2 / (counts + self.norms[rows])
            coverage[rows] += weight
        return scores, coverage / total if total else coverage
