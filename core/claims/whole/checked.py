"""The product's own check of a claim, and the type code gives it: what core/claims/extract.py does
for a claim read from one paragraph, for one that may also take facts from places it cites."""

from __future__ import annotations

from core.claims import extract as ex
from core.claims import guard, safe_type, written
from core.claims.places import Place
from core.contracts import ClaimType


def check_claim(c: dict, paragraphs: dict[int, str]) -> tuple[str, list[str], list[str]]:
    """The text as kept, the reasons to drop the claim, and the reasons it waits for the examiner.
    A claim may write only what its paragraph says or what the places it cites say, word for
    word."""
    own = paragraphs.get(c.get("paragraph", 0))
    drop: list[str] = []
    wait: list[str] = []
    if own is None:
        return c.get("text", ""), ["no such paragraph"], []
    if not ex.span_in(c.get("span") or " ", own):
        drop.append("span not verbatim in its paragraph")
    sent = []
    for f in c.get("from", []):
        there = paragraphs.get(f.get("paragraph"))
        if there is None or not ex.span_in(f.get("words") or " ", there):
            drop.append(f"cited words not verbatim in paragraph {f.get('paragraph')}")
        else:
            at = f["paragraph"]
            sent.append(Place("name", str(at), f"paragraph {at}", (), f["words"]))
    src = ex.source(own, sent)
    text, moved = ex.settle_quote_ends(c["text"].strip(), src)
    if not ex.quotes_in(text, src):
        drop.append("quote not verbatim in its sources")
    miss = ex.anchors_not_in(text, src) + written.apps_not_in(
        ex._unquoted(text), ex._with_whole_words(src)
    )
    if miss:
        drop.append(f"name not in its sources: {miss[:5]}")
    shown = written.without_worded_numbers(text, src)
    made_up = ex.digit_runs(written.without_row_numbers(shown, own)) - ex.digit_runs(src)
    if made_up:
        drop.append(f"numbers not in its sources: {sorted(made_up)}")
    if n := ex.names_not_in(text, src):
        wait.append(f"writes what its sources don't: {n[:5]}")
    if sent:
        wait.append("takes a fact from another paragraph")
    if moved:
        wait.append("quote end moved")
    if guard.waits(text, ClaimType(c["type"])):
        wait.append("does not say which record")
    return text, drop, wait


def kept(claims: list[dict], paragraphs: dict[int, str]) -> tuple[list[dict], list[dict]]:
    """The claims that pass, typed as the product types them, and those dropped with why."""
    labels = safe_type.defined_labels(paragraphs.values())
    out: list[dict] = []
    gone: list[dict] = []
    seen: set[tuple[int, str]] = set()
    for c in claims:
        text, drop, wait = check_claim(c, paragraphs)
        if (c.get("paragraph", 0), text) in seen:
            drop.append("duplicate")
        if drop:
            gone.append({**c, "dropped": drop})
            continue
        seen.add((c["paragraph"], text))
        was, moved = ClaimType(c["type"]), None
        kind = was
        if (m := safe_type.rests_outside(text, was, labels)) is not None:
            kind, moved = m[0], [was.value, m[1]]
        out.append({**c, "text": text, "type": kind.value, "waits": wait, "moved": moved})
    return out, gone
