"""Split sections into passages that end at natural boundaries and keep their headings."""
import re

# 200 tokens of text plus up to 40 of headings stay inside MiniLM's 256.
SIZE, OVERLAP, CONTEXT = 200, 40, 40
SENTENCE = re.compile(r"[.!?:;][\"')\]]*$")


def boundary(text, end, following):
    """Rank a cut after a token: paragraph, line ending a sentence, line, sentence, anything."""
    gap = text[end:following]
    ended = bool(SENTENCE.search(text[max(0, end - 4):end]))
    if gap.count("\n") > 1:
        return 4
    if "\n" in gap:
        return 3 if ended else 2
    return 1 if ended and gap else 0


def windows(text, offsets, size=SIZE, overlap=OVERLAP):
    """Yield (start, end) character ranges covering every token."""
    start = 0
    while start < len(offsets):
        stop = min(start + size, len(offsets))
        if stop < len(offsets):
            def best(low, high):
                # Prefer the strongest boundary, then the latest one.
                return max(range(low, high), key=lambda i: (
                    boundary(text, offsets[i - 1][1], offsets[i][0]), i))
            stop = best(start + size // 2, stop + 1)
            # A paragraph break needs no overlap. Elsewhere repeat some context.
            following = stop if boundary(text, offsets[stop - 1][1], offsets[stop][0]) > 2 else (
                best(max(start + 1, stop - overlap), stop))
        else:
            following = stop
        yield offsets[start][0], offsets[stop - 1][1]
        start = following


def headings_at(crumbs, offset):
    found = ""
    for position, names in crumbs:
        if position <= offset:
            found = names
    return found


def location(label, text, offset):
    """Sections of flowing text start at a numbered line or paragraph."""
    kind, number = label.split()
    return f"{kind} {int(number) + text.count(chr(10), 0, offset)}" if kind in ("line", "paragraph") else label
