"""Is the citation tracer blind? Plant one display fault at a time and see that it is caught (F8).

Each fault is planted in a copy of one rendered page, in a place the tracer reads: a cited span
from the source or the document gets one character changed, a message bubble's time moves one
minute (both of its forms, so they still agree with each other), a shown UTC time or printed raw
value moves by one, a bubble's party gets another number, a bubble's direction flips, an
evidence card names another app, and a Timeline row's call length, place, number or printed
time changes, and a time the tool stored (a run's start, a decision) moves one minute. A
fault counts as caught when the tracer reports a mismatch on
that page that it did not report on the page as rendered. Like the tracer, this imports nothing
from core/ or ui/.

Usage:
    python -I eval/fidelity/plant_faults.py <tracer arguments, as trace_citations.py> \
        --per-kind 25 --seed 20261215 --out OUT_DIR PAGE.html [PAGE.html ...]
Writes OUT_DIR/planted.json (each fault, where, caught or not) and OUT_DIR/planted.md.
Exit 0 when every planted fault was caught.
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
from eval.fidelity import trace_citations as tc  # noqa: E402  (the tracer; never core/)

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
            r"<div class='who2' title='[a-z]+'><span class=\"q\">([^<]*\d{7,}[^<]*)</span>", text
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
    """A bubble's direction flipped."""
    found = list(re.finditer(r"<div class='who2' title='(incoming|outgoing)'>", text))
    if not found:
        return None
    m = rng.choice(found)
    new = "outgoing" if m.group(1) == "incoming" else "incoming"
    return text[: m.start(1)] + new + text[m.end(1) :], f"direction {m.group(1)} -> {new}"


def app_name(text: str, rng: random.Random) -> tuple[str, str] | None:
    """An evidence card naming another app for its record."""
    found = list(
        re.finditer(r"(<p class='ev-rec'>.*? in <span class=\"q\">)([^<]+)(</span>)", text)
    )
    if not found:
        return None
    m = rng.choice(found)
    new = "Telegram" if m.group(2) != "Telegram" else "Signal"
    return text[: m.start(2)] + new + text[m.end(2) :], f"app {m.group(2)} -> {new}"


def tool_minute(text: str, rng: random.Random) -> tuple[str, str] | None:
    """A time the tool stored (a run's start, a decision) moved by one minute, its words and its
    title together, so it still reads as itself."""
    found = [
        m
        for m in tc._LT_RE.finditer(text)
        if not tc._LOCAL_RE.search(html.unescape(m.group(1)))
        and tc._ISO_STAMP.fullmatch(m.group(1))
    ]
    if not found:
        return None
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


PLANTERS: dict[str, Planter] = {
    "changed character in a cited span": quote_char,
    "bubble time one minute off": bubble_minute,
    "UTC time one minute off": utc_minute,
    "printed raw value changed": raw_digit,
    "party's number changed": party_number,
    "direction flipped": direction,
    "app name changed": app_name,
    "Timeline call length changed": tl_length,
    "Timeline place changed": tl_place,
    "Timeline party's number changed": tl_party,
    "Timeline printed time changed": tl_printed,
    "tool-stored time one minute off": tool_minute,
}


def mismatches(tracer: tc.Tracer, name: str, text: str, with_apps: bool) -> Counter:
    rep = tc.Report()
    tracer.check_page(name, text, rep)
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
    try:
        tracer._pages = {p.name: p.read_text(encoding="utf-8") for p in a.pages}  # type: ignore[attr-defined]
        rng = random.Random(a.seed)  # noqa: S311 - a seeded sample, not a secret
        names = sorted(tracer._pages)  # type: ignore[attr-defined]
        base: dict[tuple[str, bool], Counter] = {}
        results = []
        for kind, plant in PLANTERS.items():
            apps = kind == "app name changed"
            # only the pages this fault can be planted on (a Timeline fault: the Timeline)
            able = [
                n
                for n in names
                if plant(tracer._pages[n], random.Random(0)) is not None  # type: ignore[attr-defined]  # noqa: S311
            ]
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
                if (name, apps) not in base:
                    base[(name, apps)] = mismatches(tracer, name, text, apps)
                after = mismatches(tracer, name, new_text, apps)
                new = after - base[(name, apps)]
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
    lines += ["", f"Missed: {len(missed)}", ""]
    lines += [f"- {r['kind']} on {r['page']}: {r['planted']}" for r in missed[:50]]
    (a.out / "planted.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        f"{len(results) - len(missed)} of {len(results)} planted faults caught; "
        f"see {a.out}/planted.md"
    )
    return 0 if not missed else 1


if __name__ == "__main__":
    sys.exit(main())
