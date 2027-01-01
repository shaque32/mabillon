"""Is the citation tracer blind? Plant one display fault at a time and see that it is caught (F8).

Each fault is planted in a copy of one rendered page, in a place the tracer reads: a cited span
from the source or the document gets one character changed, a message bubble's time moves one
minute (both of its forms, so they still agree with each other), a shown UTC time or printed raw
value moves by one, a bubble's party gets another number, a bubble's direction flips, an evidence
card names another app, and a Timeline row's call length, place, number or printed time changes, a
time the tool stored (a run's start, a decision) moves one minute, a message loses its words, a
card loses the record it shows, a count in a check's sentence goes up by one, and so does any
count a page states in Mabillon's own words. A fault counts
as caught when the tracer reports a mismatch on that page that it did not report on the page as
rendered. Then the same number of faults of each kind of plant_words.py, which knows nothing of
how a page is built, on every kind of page in turn: any time, date, zone, direction, party, name,
app, length, number, place, "not" or plain word changed or left out, a row or a block left out,
shown twice or moved, a link that opens another record. Like the tracer, this imports nothing
from core/ or ui/.

Usage:
    python -I eval/fidelity/plant_faults.py <tracer arguments, as trace_citations.py> \
        --per-kind 25 --seed 20261215 --out OUT_DIR PAGE.html [PAGE.html ...]
Writes OUT_DIR/planted.json (each fault, where, caught or not) and OUT_DIR/planted.md.
Exit 0 when every planted fault was caught and every kind had a place to be planted.
"""

from __future__ import annotations

import argparse
import html
import json
import random
import re
import sys
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # the repository, for eval/
from eval.fidelity import plant_parts as pp  # noqa: E402
from eval.fidelity import plant_words as pw  # noqa: E402
from eval.fidelity import trace_citations as tc  # noqa: E402  (the tracer; never core/)
from eval.fidelity.check_statements import SENTENCE  # noqa: E402
from eval.fidelity.check_totals import NOT_COUNTS  # noqa: E402

Planter = Callable[[str, random.Random], tuple[str, str] | None]


def _swap_char(word: str, rng: random.Random) -> str:
    letters = [i for i, ch in enumerate(word) if ch.isalpha()]
    i = rng.choice(letters)
    ch = word[i]
    new = chr((ord(ch.lower()) - 97 + 1) % 26 + 97) if ch.isascii() else "x"
    return word[:i] + (new.upper() if ch.isupper() else new) + word[i + 1 :]


def quote_char(text: str, rng: random.Random) -> tuple[str, str] | None:
    """One letter changed inside a cited span of five or more letters."""
    spans = [
        m
        for m in tc._Q_RE.finditer(text)
        if sum(c.isalpha() for c in html.unescape(m.group(1))) >= 5
    ]
    spans = [m for m in spans if "&" not in m.group(1)]
    if not spans:
        return None
    m = rng.choice(spans)
    new = _swap_char(m.group(1), rng)
    return text[: m.start(1)] + new + text[
        m.end(1) :
    ], f"cited span {m.group(1)[:50]!r} -> {new[:50]!r}"


def _shift_local(s: str, minutes: int) -> str:
    m = tc._LOCAL_RE.fullmatch(s)
    if m is None:
        raise ValueError(f"not a local time: {s!r}")
    d = datetime.fromisoformat(m.group(1)) + timedelta(minutes=minutes)
    return s.replace(m.group(1), f"{d:%Y-%m-%d %H:%M:%S}")


def _reading(title: str) -> str:
    m = tc._LOCAL_RE.fullmatch(title)
    if m is None:
        raise ValueError(f"not a local time: {title!r}")
    return tc.reading_text(datetime.fromisoformat(m.group(1)), m.group(2))


def bubble_minute(text: str, rng: random.Random) -> tuple[str, str] | None:
    """A message bubble's time one minute later, in both of its forms. Only a phone-local time:
    a time the tool stored has its own fault (tool_minute)."""
    found = [m for m in tc._LT_RE.finditer(text) if tc._LOCAL_RE.fullmatch(m.group(1))]
    if not found:
        return None
    m = rng.choice(found)
    title = _shift_local(m.group(1), 1)
    new = f"<span class='lt' title='{title}'>{_reading(title)}</span>"
    return text[: m.start()] + new + text[m.end() :], f"bubble time {m.group(1)} -> {title}"


def utc_minute(text: str, rng: random.Random) -> tuple[str, str] | None:
    """A record's shown UTC time one minute later."""
    found = [m for p in tc._MENTIONS[:2] for m in p.finditer(text) if m.group("utc")]
    if not found:
        return None
    m = rng.choice(found)
    old = m.group("utc")
    d = datetime.fromisoformat(old.replace("Z", "+00:00")) + timedelta(minutes=1)
    new = d.strftime("%Y-%m-%dT%H:%M:%S") + old[19:]
    return text[: m.start("utc")] + new + text[m.end("utc") :], f"UTC {old} -> {new}"


def raw_digit(text: str, rng: random.Random) -> tuple[str, str] | None:
    """A printed raw value with its last digit changed."""
    found = []
    for p in tc._MENTIONS:
        for m in p.finditer(text):
            for g in ("raw", "rawb"):
                if g in p.groupindex and m.group(g) and re.search(r"\d", m.group(g).split(" (")[0]):
                    found.append((m, g))
    if not found:
        return None
    m, g = rng.choice(found)
    old = m.group(g)
    i = max(k for k, ch in enumerate(old.split(" (")[0]) if ch.isdigit())
    new = old[:i] + str((int(old[i]) + 1) % 10) + old[i + 1 :]
    return text[: m.start(g)] + new + text[m.end(g) :], f"printed {old[:40]} -> {new[:40]}"


def party_number(text: str, rng: random.Random) -> tuple[str, str] | None:
    """A bubble's party shown with another number (its last digit changed)."""
    found = [
        m
        for m in re.finditer(
            r"<div class='who2' title='[a-z]+'>(?:<span class='cited'>.*?</span>)?(?:<span>)?"
            r"<span class=\"q\">([^<]*\d{7,}[^<]*)</span>",
            text,
        )
    ]
    if not found:
        return None
    m = rng.choice(found)
    old = m.group(1)
    i = max(k for k, ch in enumerate(old) if ch.isdigit())
    new = old[:i] + str((int(old[i]) + 1) % 10) + old[i + 1 :]
    return text[: m.start(1)] + new + text[m.end(1) :], f"party {old} -> {new}"


def direction(text: str, rng: random.Random) -> tuple[str, str] | None:
    """A bubble's direction flipped, with the word the viewer says it in, so the two agree."""
    found = list(
        re.finditer(
            r"<div class='who2' title='(incoming|outgoing)'>"
            r"(?:(?!</div>).)*?(?:(Sent|Received)</span>)?</div>",
            text,
            re.S,
        )
    )
    if not found:
        return None
    m = rng.choice(found)
    new = "outgoing" if m.group(1) == "incoming" else "incoming"
    flipped = text[: m.start(1)] + new + text[m.end(1) :]
    if m.group(2):
        at = m.start(2) + len(new) - len(m.group(1))
        word = "Sent" if new == "outgoing" else "Received"
        flipped = flipped[:at] + word + flipped[at + len(m.group(2)) :]
    return flipped, f"direction {m.group(1)} -> {new}"


def way_word(text: str, rng: random.Random) -> tuple[str, str] | None:
    """The viewer's word for a bubble's direction changed, its stored direction left."""
    found = list(re.finditer(r"(Sent|Received)</span></div>", text))
    if not found:
        return None
    m = rng.choice(found)
    new = "Sent" if m.group(1) == "Received" else "Received"
    return text[: m.start(1)] + new + text[m.end(1) :], f"word {m.group(1)} -> {new}"


def marked_record(text: str, rng: random.Random) -> tuple[str, str] | None:
    """The "This record" mark moved to another message of the same card."""
    found = []
    for c in re.finditer(r"<ol class='msgs'>(.*?)</ol>", text, re.S):
        marked = list(re.finditer(r"<li class='msg((?: out)?) target'>", c.group(0)))
        others = list(re.finditer(r"<li class='msg((?: out)?)'>", c.group(0)))
        found += [(c.start(), a, b) for a in marked for b in others]
    if not found:
        return None
    at, a, b = rng.choice(found)
    edits = [(a, f"<li class='msg{a.group(1)}'>"), (b, f"<li class='msg{b.group(1)} target'>")]
    out = text
    for m, new in sorted(edits, key=lambda x: -x[0].start()):
        out = out[: at + m.start()] + new + out[at + m.end() :]
    return out, "This record moved to another message"


def card_place(text: str, rng: random.Random) -> tuple[str, str] | None:
    """A viewer card's place in the file naming another locator (its last digit changed)."""
    found = [
        m
        for c in tc._V_PLACE.finditer(text)
        for m in [re.compile(r"at <span class='mono'>([^<]*\d[^<]*)<").search(text, c.start())]
        if m is not None and m.end() <= c.end()
    ]
    if not found:
        return None
    m = rng.choice(found)
    new = _last_digit_up(m.group(1))
    return text[: m.start(1)] + new + text[m.end(1) :], f"card place {m.group(1)} -> {new}"


def app_name(text: str, rng: random.Random) -> tuple[str, str] | None:
    """An evidence card naming another app for its record, in its line or its heading."""
    found = list(
        re.finditer(
            r"(<p class='ev-rec'>(?:(?!</p>).)*? in <span class=\"q\">"
            r"|<div class='v-title'>(?:(?!<b>).)*<b><span class=\"q\">)([^<]+)(</span>)"
            r"(?=(?:(?!</p>).)*<span class='mono'>| thread )",
            text,
        )
    )
    if not found:
        return None
    m = rng.choice(found)
    new = "Telegram" if m.group(2) != "Telegram" else "Signal"
    return text[: m.start(2)] + new + text[m.end(2) :], f"app {m.group(2)} -> {new}"


_UTC_BESIDE = re.compile(r"\((\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) UTC\)")


def tool_minute(text: str, rng: random.Random) -> tuple[str, str] | None:
    """A time the tool stored (a run's start, a decision) moved by one minute, its words and its
    title together, so it still reads as itself."""
    found = [
        m
        for m in tc._LT_RE.finditer(text)
        if not tc._LOCAL_RE.search(html.unescape(m.group(1)))
        and tc._ISO_STAMP.fullmatch(m.group(1))
    ]
    if not found:  # since #397 a screen says it on this computer's clock, with UTC beside it
        beside = list(_UTC_BESIDE.finditer(text))
        if not beside:
            return None
        m = rng.choice(beside)
        moved = f"{datetime.fromisoformat(m[1]) + timedelta(minutes=1)}"
        return text[: m.start(1)] + moved + text[m.end(1) :], f"tool time {m[1]} -> {moved}"
    m = rng.choice(found)
    t = datetime.fromisoformat(m.group(1).replace("Z", "+00:00")) + timedelta(minutes=1)
    title = t.astimezone(UTC).isoformat().replace("+00:00", "Z")
    words = tc.reading_text(t.astimezone(UTC).replace(tzinfo=None), "UTC")
    new = f"<span class='lt' title='{title}'>{words}</span>"
    return text[: m.start()] + new + text[m.end() :], f"tool time {m.group(1)} -> {title}"


def _last_digit_up(s: str) -> str:
    i = max(k for k, ch in enumerate(s) if ch.isdigit())
    return s[:i] + str((int(s[i]) + 1) % 10) + s[i + 1 :]


def _tl_rows(text: str) -> list[re.Match[str]]:
    return list(tc._TL_ROW.finditer(text))


def tl_length(text: str, rng: random.Random) -> tuple[str, str] | None:
    """A Timeline call line's length changed by one (its last digit)."""
    found = []
    for m in _tl_rows(text):
        length = tc._READ_LENGTH.search(tc._text(m.group("what")).strip())
        if length is not None and re.search(r"\d", length.group(0)):
            # the same words in the row's HTML: the length ends the cited span
            at = m.group(0).find(html.escape(length.group(0), quote=False) + "</span>")
            if at >= 0:
                found.append((m.start() + at, len(html.escape(length.group(0), quote=False))))
    if not found:
        return None
    at, n = rng.choice(found)
    old = text[at : at + n]
    new = _last_digit_up(old)
    return text[:at] + new + text[at + n :], f"Timeline call length {old!r} -> {new!r}"


def tl_place(text: str, rng: random.Random) -> tuple[str, str] | None:
    """A Timeline row's place naming another locator (its last digit changed)."""
    found = []
    for m in _tl_rows(text):
        loc = re.search(r"<span class='mono'>([^<]*\d[^<]*)</span>", m.group("place"))
        if loc is not None:
            found.append((m.start("place") + loc.start(1), m.start("place") + loc.end(1)))
    if not found:
        return None
    a, b = rng.choice(found)
    old = text[a:b]
    new = _last_digit_up(old)
    return text[:a] + new + text[b:], f"Timeline place {old} -> {new}"


def tl_party(text: str, rng: random.Random) -> tuple[str, str] | None:
    """A Timeline call line's number with its last digit changed."""
    found = []
    for m in _tl_rows(text):
        for n in re.finditer(r"\+?\d[\d ().\-]{6,}\d", m.group("what")):
            found.append((m.start("what") + n.start(), m.start("what") + n.end()))
    if not found:
        return None
    a, b = rng.choice(found)
    old = text[a:b]
    new = _last_digit_up(old)
    return text[:a] + new + text[b:], f"Timeline party {old} -> {new}"


def tl_printed(text: str, rng: random.Random) -> tuple[str, str] | None:
    """A Timeline row's printed time (a record with no usable time, or one its row's note
    speaks of) with its last digit changed."""
    found = []
    for m in _tl_rows(text):
        raw = tc._TL_PRINTED.search(m.group("lead"))
        if raw is not None and re.search(r"\d", raw.group(1).split(" (")[0]):
            found.append((m.start("lead") + raw.start(1), m.start("lead") + raw.end(1)))
    if not found:
        return None
    a, b = rng.choice(found)
    old = text[a:b]
    head = old.split(" (")[0]
    new = _last_digit_up(head) + old[len(head) :]
    return text[:a] + new + text[b:], f"Timeline printed {old[:40]} -> {new[:40]}"


def words_dropped(text: str, rng: random.Random) -> tuple[str, str] | None:
    """A message shown with its words left out, its sender and time kept."""
    found = list(re.finditer(r"<div class='body'><span class=\"q\">([^<]+)</span></div>", text))
    if not found:
        return None
    m = rng.choice(found)
    return text[: m.start(1)] + text[m.end(1) :], f"words left out: {m.group(1)[:60]!r}"


def card_emptied(text: str, rng: random.Random) -> tuple[str, str] | None:
    """The record a card shows taken out, its frame left: a page that says less than it should."""
    found = list(re.finditer(r"<li class='msg(?: out)? target'>.*?</li>", text, re.S))
    found += list(
        re.finditer(r"(?<=<div class='v-thread solo'>)<blockquote.*?</blockquote>", text, re.S)
    )
    found += list(re.finditer(r"(?<=</span></div>)<blockquote>.*?</blockquote>", text, re.S))
    if not found:
        return None
    m = rng.choice(found)
    return text[: m.start()] + text[m.end() :], f"record taken out: {tc._text(m.group(0))[:60]!r}"


def check_count(text: str, rng: random.Random) -> tuple[str, str] | None:
    """A number in a check's sentence raised by one."""
    found = list(SENTENCE.finditer(text))
    if not found:
        return None
    m = rng.choice(found)
    g = m.lastgroup or "n"
    new = str(int(m.group(g)) + 1)
    return text[: m.start(g)] + new + text[m.end(g) :], f"count {m.group(g)} -> {new}"


# source text on a page, whose numbers are not Mabillon's own, and whole tags
_NOT_OWN = re.compile(
    r"<(style|script|blockquote|svg|title|head|form)\b.*?</\1>"
    r"|Model rationale \(inferred\):.*?(?=</span>|</p>|</div>)"
    r"|<span class=[\"'](?:q|mono|lt)[\"'][^>]*>.*?</span>|<[^>]*>|&#?\w+;",
    re.S,
)
_NUMBER = re.compile(r"(?<![\w.:/#¶$=\[-])(?:\d{1,3}(?:,\d{3})+|\d+)(?![\w%/\]|-])(?![:.]\w)")


# words before a number that names a thing: a rule, a version, a place, a date's day or year
_NAMES_NO_COUNT = re.compile(
    r"(?:Rule|decision|Android|iOS|version|p\.|¶|page|paragraph|Item|[A-Z][a-z][a-z](?: \d+,)?"
    r"|\s[a-z]+|UTC) \($|(?:Rule|decision|Android|iOS|version|p\.|¶|page|paragraph|Item"
    r"|\b[A-Z][a-z][a-z](?: \d+,)?) $"
)


def page_count(text: str, rng: random.Random) -> tuple[str, str] | None:
    """A count the page states in Mabillon's own words raised by one."""
    # the source's words and the tags out, each by its own length, so places stay the same
    own = _NOT_OWN.sub(lambda m: "\n" * len(m[0]), text)
    own = NOT_COUNTS.sub(lambda m: "\n" * len(m[0]), own)
    found = [m for m in _NUMBER.finditer(own) if not _NAMES_NO_COUNT.search(own[: m.start()][-24:])]
    if not found:
        return None
    m = rng.choice(found)
    new = f"{int(m[0].replace(',', '')) + 1:,}" if "," in m[0] else str(int(m[0]) + 1)
    near = " ".join(own[max(0, m.start() - 40) : m.end() + 40].split())
    return text[: m.start()] + new + text[m.end() :], f"count {m[0]} -> {new} in {near!r}"


PLANTERS: dict[str, Planter] = {
    "changed character in a cited span": quote_char,
    "bubble time one minute off": bubble_minute,
    "UTC time one minute off": utc_minute,
    "printed raw value changed": raw_digit,
    "party's number changed": party_number,
    "direction flipped": direction,
    "word for a direction changed": way_word,
    "This record on another message": marked_record,
    "card's place changed": card_place,
    "app name changed": app_name,
    "Timeline call length changed": tl_length,
    "Timeline place changed": tl_place,
    "Timeline party's number changed": tl_party,
    "Timeline printed time changed": tl_printed,
    "tool-stored time one minute off": tool_minute,
    "message's words left out": words_dropped,
    "card's record taken out": card_emptied,
    "count in a check's sentence changed": check_count,
    "count on the Selection audit changed": page_count,
    "count on the Timeline or Gaps changed": page_count,
    "count on a claim's page changed": page_count,
    "count on another screen changed": page_count,
    "count in the report changed": page_count,
}
# the pages a count is planted on, by kind; every other kind is planted wherever it can be
COUNT_PAGES = {
    "count on the Selection audit changed": r"selection\.html",
    "count on the Timeline or Gaps changed": r"(?:timeline|gaps)\.html",
    "count on a claim's page changed": r"claim_.*",
    "count on another screen changed": r"(?!selection|timeline|gaps|claim_|report|evidence_).*",
    "count in the report changed": r"report\.html",
}


# the kinds of page a fault of plant_words.py is planted on, in turn
PAGE_KINDS = ("claim", "evidence", *tc.SCREENS)


class Anywhere:
    """The faults of plant_words.py on the pages of one case."""

    def __init__(self, case_db: Path, pages: dict[str, str]) -> None:
        self.words = pw.Words(case_db)
        self.pages = pages
        self.seen: dict[str, str] = {}

    def plant(self, kind: str, name: str, rng: random.Random) -> tuple[str, str] | None:
        text = self.pages[name]
        if name not in self.seen:
            self.seen[name] = pw.visible(text)
        return pw.planted(kind, text, self.seen[name], self.words, rng)


def mismatches(
    tracer: tc.Tracer, name: str, text: str, with_apps: bool, counts: tc.PageCounts | None = None
) -> Counter:
    rep = tc.Report()
    tracer.check_page(name, text, rep)
    if counts is not None:
        counts.check(name, text, rep)
    if with_apps:
        tracer.labels.clear()
        tracer.app_cards.clear()
        for p, t in tracer._pages.items():
            tracer.app_labels(p, text if p == name else t)
        tracer.app_report(rep)
    return Counter((f.kind, f.shown) for f in rep.findings if f.kind in tc.MISMATCH | {tc.UNSTATED})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--case", type=Path, required=True)
    ap.add_argument("--package", action="append", required=True)
    ap.add_argument("--zone", action="append", required=True)
    ap.add_argument("--claims", type=Path)
    ap.add_argument("--document", type=Path)
    ap.add_argument("--definitions", type=Path)
    ap.add_argument("--per-kind", type=int, default=25)
    ap.add_argument("--seed", type=int, default=20261215)
    ap.add_argument("--only", choices=("words", "places", "search"), help="one of the planters")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("pages", type=Path, nargs="+")
    a = ap.parse_args(argv)
    tracer = tc.Tracer(
        a.case,
        {k: Path(v) for k, v in tc._pairs(a.package, "package").items()},
        tc._pairs(a.zone, "zone"),
        a.claims,
        a.document,
        a.definitions,
    )
    counts = None
    try:
        marks = tc.ListedNames(a.case)
        tracer._pages = {p.name: tc.page_text(p, marks) for p in a.pages}  # type: ignore[attr-defined]
        counts = tc.PageCounts(a.case, tc._pairs(a.zone, "zone"))
        rng = random.Random(a.seed)  # noqa: S311 - a seeded sample, not a secret
        names = sorted(tracer._pages)  # type: ignore[attr-defined]
        base: dict[tuple[str, bool, bool], Counter] = {}
        results: list[dict] = []
        none_planted: list[str] = []

        def told(name: str, text: str, apps: bool, by: tc.PageCounts | None) -> Counter:
            """The mismatches of the page as rendered, worked out once."""
            key = (name, apps, by is not None)
            if key not in base:
                base[key] = mismatches(tracer, name, text, apps, by)
            return base[key]

        # the report first: a claim's page is held to it, and it to them
        if "report.html" in names:
            told("report.html", tracer._pages["report.html"], False, None)  # type: ignore[attr-defined]
        anywhere = Anywhere(a.case, tracer._pages)  # type: ignore[attr-defined]
        for kind in pw.PLANTS if a.only in (None, "words") else ():
            done = 0
            for turn in range(a.per_kind * 4):
                if done >= a.per_kind:
                    break
                group = PAGE_KINDS[turn % len(PAGE_KINDS)]
                able = [n for n in names if re.match(rf"{group}[_.]", n)]
                name = rng.choice(able) if able else ""
                planted = anywhere.plant(kind, name, rng) if able else None
                if planted is None:
                    continue
                before = told(name, tracer._pages[name], False, counts)  # type: ignore[attr-defined]
                new = mismatches(tracer, name, planted[0], False, counts) - before
                # what a lead's page and the report say of each other is as rendered again
                if group in ("claim", "report") and tracer.reader is not None:
                    tracer.every_word(name, tracer._pages[name], tc.Report())  # type: ignore[attr-defined]
                caught = [k for k in new if k[0] != tc.UNSTATED]
                results.append(
                    {
                        "kind": kind,
                        "page": name,
                        "planted": planted[1],
                        "checkable": True,
                        "caught": bool(caught),
                        "by": [f"{k}: {s[:100]}" for (k, s) in caught[:3]],
                    }
                )
                done += 1
            if not done:
                none_planted.append(kind)
        places = PLANTERS if a.only in (None, "places") else {}
        if a.only in (None, "search") and any(map(pp.searched, tracer._pages.values())):  # type: ignore[attr-defined]
            places = places | pp.PLANTERS
        for kind, plant in places.items():
            apps = kind == "app name changed"
            on = (COUNT_PAGES | pp.PAGES).get(kind)
            by = (
                counts if kind in COUNT_PAGES else None
            )  # only a changed count needs the counts read again
            # only the pages this fault can be planted on (a Timeline fault: the Timeline)
            able = [
                n
                for n in names
                if (on is None or re.fullmatch(on, n))
                and plant(tracer._pages[n], random.Random(0)) is not None  # type: ignore[attr-defined]  # noqa: S311
            ]
            if not able:
                none_planted.append(kind)
            tries = 0
            done = 0
            while able and done < a.per_kind and tries < a.per_kind * 20:
                tries += 1
                name = rng.choice(able)
                text = tracer._pages[name]  # type: ignore[attr-defined]
                planted = plant(text, rng)
                if planted is None:
                    continue
                new_text, what = planted
                new = mismatches(tracer, name, new_text, apps, by) - told(name, text, apps, by)
                caught = [k for k in new if k[0] != tc.UNSTATED]
                # a fault on a value the source does not state cannot be traced: it is kept
                # apart, counted, and another fault is planted in its place
                checkable = bool(caught) or not any(k[0] == tc.UNSTATED for k in new)
                results.append(
                    {
                        "kind": kind,
                        "page": name,
                        "planted": what,
                        "checkable": checkable,
                        "caught": bool(caught),
                        "by": [f"{k}: {s[:100]}" for (k, s) in list(new)[:3]],
                    }
                )
                done += checkable
    finally:
        tracer.close()
        if counts is not None:
            counts.close()
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "planted.json").write_text(
        json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    by_kind: dict[str, list[dict]] = {}
    for r in results:
        by_kind.setdefault(r["kind"], []).append(r)
    lines = [
        f"# Planted display faults (tracer {tc.VERSION}, seed {a.seed})",
        "",
        "| Fault | Planted | Caught | Also planted where the source states no value |",
        "| --- | --- | --- | --- |",
    ]
    for k, rs in by_kind.items():
        ok = [r for r in rs if r["checkable"]]
        lines.append(f"| {k} | {len(ok)} | {sum(r['caught'] for r in ok)} | {len(rs) - len(ok)} |")
    missed = [r for r in results if r["checkable"] and not r["caught"]]
    results = [r for r in results if r["checkable"]]
    if none_planted:
        lines += ["", f"No place to plant (not tested): {', '.join(none_planted)}"]
    lines += ["", f"Missed: {len(missed)}", ""]
    lines += [f"- {r['kind']} on {r['page']}: {r['planted']}" for r in missed[:50]]
    (a.out / "planted.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        f"{len(results) - len(missed)} of {len(results)} planted faults caught; "
        f"see {a.out}/planted.md"
        + (f"; no place to plant: {', '.join(none_planted)}" if none_planted else "")
    )
    return 0 if results and not missed and not none_planted else 1


if __name__ == "__main__":
    sys.exit(main())
