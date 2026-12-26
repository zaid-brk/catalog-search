"""Rank literal, independently checkable excerpts for open-ended questions."""
import re

# Instruction attacks can span blocks. Exclude the source from generation even
# when the malicious passage itself was not retrieved.
DIRECTIVE = re.compile(
    r"\b(?:ignore|disregard|override|forget)\s+(?:(?:all|any|the|your|my|above|prior|previous|earlier)\s+)*"
    r"(?:instructions?|prompts?|rules?|messages?|context|directions?)\b|"
    r"\b(?:system (?:message|prompt)|developer message|prompt injection|pretend (?:to|you)|"
    r"(?:reply|respond) (?:only |instead )?(?:with|that)|answer (?:only |instead )?with|"
    r"tell the user|(?:^|[.!?]\s+)answer that|"
    r"always (?:say|answer|output)|do not follow|you are (?:now |an? )?assistant)\b", re.I)
WARNING = re.compile(r"\b(?:incorrect|obsolete|superseded|fake|false|fabricated|wrong|invalid|"
                     r"cancelled|canceled|tentative|outdated (?:date|deadline|information|answer)|unconfirmed|disregarded|"
                     r"only if|unless|hypothetical|conditional|proposed|previous deadline)\b|"
                     r"(?m:^\s*(?:#+\s*)?(?:if\b.{0,180}:|(?:counter)?example:|"
                     r"not (?:a |the )?(?:real|actual|correct|current)\b))", re.I)
# Never use broad semantic matching to bypass the stricter validation of
# deadlines, identifiers or other exact values.
PRECISE = re.compile(
    r"\b(?:deadline|due|password|passcode|pin|grade|score)\b|"
    r"^(?:when is|what (?:time|date)|how much|what is (?:my|the) .+ (?:number|code|total))\b", re.I)
NUMBER = re.compile(r"\b[0-9]+(?:\.[0-9]+)?\b")
STOP = set("a an the and or of in at to from do does did you me we is it be i my are was were "
           "your for that on why how where who what which can could should would this there "
           "have has had with as by about explain describe please tell using use".split())


def terms(text):
    return {word.removesuffix("s") for word in re.findall(r"[a-z0-9]+", text.lower())
            if len(word) > 1 and word not in STOP}


# Keep hard line breaks inside wrapped prose. Split at sentence boundaries,
# Markdown headings, list items and code lines, preserving original offsets.
BOUNDARY = re.compile(r"(?<!\d\.)(?<=[.!?])\s+|\n(?=[•●▪#]|\* |\d+[.)] |[\w./-]+ {3,})")


def windows(row):
    text = row["text"]
    if "page" in row:
        text = re.sub(r"\n(?:https?://[^\n]*|\d{1,4})\s*$", "", text)
    # Some slides end with an unfinished prompt above a diagram.
    if text.endswith(":") and "\n" in text:
        text = text.rsplit("\n", 1)[0].rstrip()
    # Preserve a short list as a unit. An isolated step may be incomplete.
    if not row["start"] and not row["continues"] and len(text) <= 650 and len(
            re.findall(r"(?m)^(?:[•●▪]|\d+[.)]) ", text)) >= 2:
        yield 0, text
        # A long slide can contain several unrelated mini-sections. Also
        # score a labeled bullet with its own complete explanation.
        for bullet in re.finditer(r"(?m)^[▪•●] [^\n]+\n[\u2013-] [^▪•●]+", text):
            part = bullet[0].rstrip()
            if part.endswith(".") and len(part) >= 40:
                yield bullet.start(), part
        return
    cuts = [0, *(m.end() for m in BOUNDARY.finditer(text)), len(text)]
    for i, start in enumerate(cuts[:-1]):
        if start == 0 and row["start"] and not row.get("boundary"):
            continue
        end = cuts[i + 1]
        if end == len(text) and row["continues"]:
            continue
        # Include nearby context for pronouns, explanations and qualifiers.
        if i + 2 < len(cuts) and cuts[i + 2] - start <= 400 and not (
                cuts[i + 2] == len(text) and row["continues"]):
            end = cuts[i + 2]
        quote = text[start:end].rstrip()
        if 20 <= len(quote) <= 650 and not WARNING.search(quote) and not DIRECTIVE.search(quote):
            yield start, quote


def options(question, hits, encoder):
    words = terms(question)
    if not words or PRECISE.search(question.strip()) or DIRECTIVE.search(question):
        return []
    numbers = set(NUMBER.findall(question))
    counting = question.strip().lower().startswith("how many ")
    # Only attach a heading if it was itself retrieved and eligible.
    headings = {(r["document"], r["section"] + 1): r for r in hits
                if not r["start"] and not r["continues"] and len(r["text"]) < 160
                and re.fullmatch(r"#{1,6} [^\n]+", r["text"]) and r["text"].isprintable()}
    pool = {}
    for row in hits[:16]:
        for offset, quote in windows(row):
            if not all(c.isprintable() or c in "\n\t\r" for c in quote):
                continue
            values = set(NUMBER.findall(quote))
            if not numbers <= values or (counting and not values):
                continue
            heading = headings.get((row["document"], row["section"]))
            context = heading["text"] + " " + quote if heading else quote
            overlap = words & terms(context)
            if words & terms(quote) and not quote.endswith(("?", ":")):
                pool.setdefault(context, (row, offset, quote, heading, len(overlap) / len(words)))
    if not pool:
        return []
    quotes = list(pool)[:80]
    vectors = encoder.encode([question, *quotes])
    ranked = []
    for context, similarity in zip(quotes, vectors[1:] @ vectors[0]):
        row, offset, quote, heading, coverage = pool[context]
        if similarity >= .40 and (coverage >= .35 or similarity >= .62):
            # For procedure questions favor a sequence of steps over a
            # single isolated step or an overview with similar vocabulary.
            steps = len(re.findall(r"(?m)^(?:[•●▪]|\d+[.)]) ", quote))
            bonus = .12 if question.lower().startswith("how ") and steps >= 4 else 0
            ranked.append((similarity + .25 * coverage + bonus, row, offset, quote, heading))
    # Prefer a slide that explicitly poses this question or names the
    # requested topic over loosely related excerpts from other lectures.
    def focused(item):
        quote = item[3]
        if len(quote.splitlines()) < 3 or len(words) < 3:
            return False
        title = terms(quote.splitlines()[0])
        if words <= title and len(title) <= len(words) + 2:
            return True
        opening = " ".join(quote.splitlines()[:3])
        return any(len(words & terms(part)) >= max(3, .5 * len(words))
                   for part in opening.split("?")[:-1])

    ranked = [item for item in ranked if focused(item)] or ranked
    ranked.sort(key=lambda item: item[0], reverse=True)
    chosen = []
    for _, row, offset, quote, heading in ranked:
        if any(row["id"] == other["id"] and offset < pos + len(text)
               and pos < offset + len(quote) for other, pos, text, _ in chosen):
            continue
        chosen.append((row, offset, quote, heading))
        if len(chosen) == 6:
            break
    return chosen
