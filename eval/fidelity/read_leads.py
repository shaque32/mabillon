"""Mabillon's "Other explanations": each lead, the records it names and what it says of each.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
Whether a lead is a good one is the examiner's to weigh. What is checked here is what it states:
the record, its words, time and place, the account or phone it speaks of, the stated time or
dates it quotes, and which side of them the record falls.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from eval.fidelity.case_facts import Fact, entry_for
from eval.fidelity.case_words import Claim
from eval.fidelity.page_tree import Node
from eval.fidelity.read_words import PageReader, bare, rule

_TAIL = re.compile(
    r" ?(?:(?P<when>\d{4}-\d\d-\d\d .*?) · )?(?:(?P<source>[^\s·]+)(?: (?P<place>[^·]+?))? ·"
    r" )?(?P<id>[^·]+?)"
    r" · observed record(?P<derived>, local time derived)?(?P<see> · See it in its conversation)?"
)
_KINDS = ("account name", "user name", "saved contact", "thread title")
_OWNERS = (  # of a record that writes one side only
    "It names only the other side, and is read as the phone owner's by the confirmed stipulation."
)
_NOTES = {
    "clock": re.compile(
        r"(?:(?P<copy>\S+)'s copy: )?Read on (?P<clock>the clock the report printed"
        r" \((?P<off>UTC[+-]\d\d:\d\d)\)|UTC), this record is at (?P<at>\d{4}-\d\d-\d\d \d\d:\d\d),"
        r" inside the stated time (?P<window>.+?); on the phone's own clock \((?P<zone>[^)]+)\) it"
        r" is (?P<own>\d{4}-\d\d-\d\d .+?\(printed .+?\)+)\."
    ),
    "dates": re.compile(
        r"For the stated dates (?P<window>.+?), this record is (?P<a>inside|outside) them read in"
        r" the stated zone (?P<zone>\S+), (?P<b>inside|outside) them in UTC\."
    ),
    "elsewhere": re.compile(
        r"(?P<what>A call|A .+? message(?: stored as \w+)?) between (?:the same people"
        r"|(?P<several>accounts of the same people, one with several users,)) inside"
        r" (?P<window>.+?), outside (?P<apps>[^.]+)\."
    ),
    "edge": re.compile(
        r"The (?P<edge>last before|first after) (?P<window>.+?) on (?P<source>\S+): its nearest"
        r" (?P<app>.+?) record in any conversation\."
    ),
    "same words": re.compile(r"Uses “(?P<word>[^”]+)” in the same conversation\."),
    "named": re.compile(
        r"The account's user gives the name “(?P<name>[^”]+)”(?:, which does not match (?P<who>.+?)"
        r" as written|; compare it with the person the claim names)\."
    ),
    "no part": re.compile(
        r"(?P<source>\S+) (?P<kind>account name|user name|saved contact|thread title) for"
        r" (?P<account>.+?) shares no part of (?P<who>.+?)(?: \(the entry (?P<entry>.+?) matches"
        r" this (?P<app>.+?) id; the contact list does not say which app it is for\))?\."
    ),
    "hands": re.compile(
        r"(?:The message itself speaks of using another person's phone, account or login"
        r" \(“(?P<own>[^”]+)”\)|Speaks of using another person's phone, account or login"
        r" \(“(?P<near>[^”]+)”\), on the same phone near the message)\."
    ),
    "file": re.compile(
        r"(?P<file>.+?) (?P<notes>(?:(?:; it )?(?:does not say whether it holds the full extraction"
        r"|is an examiner-curated report: records the examiner left out are not in it|comes from a"
        r" logical extraction, which holds what the phone's apps still showed when it was"
        r" extracted))+)\."
    ),
}


def printed(r: PageReader, f: Fact) -> str:
    """A record's time as a lead gives it: the phone's clock and the source's own value."""
    return f"{r.facts.when(f)} (printed {f.raw}{f.seconds_note})"


def windows(c: Claim) -> dict[str, dict]:
    """The stated times of a claim's assumptions, by the words they were read from."""
    return {
        bare(w["raw"]): w for a in c.assumptions if (w := a.params.get("window")) and w.get("raw")
    }


def _wall(value: str, zone: ZoneInfo) -> datetime:
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return (t.astimezone(zone) if t.tzinfo else t).replace(tzinfo=None)


def _inside(w: dict, t: datetime, in_utc: bool) -> bool:
    zone = ZoneInfo(w["tz"])
    lo, hi = (_wall(w[k], zone) for k in ("start_utc", "end_utc"))
    return lo <= t.astimezone(UTC if in_utc else zone).replace(tzinfo=None) <= hi


@rule("claim report", "div.alt li")
def _lead(r: PageReader, n: Node) -> object:
    """One record of a lead, whole."""
    r.whole(n)
    said = r.said(n)
    c = r.claim_at(n)
    tails = _tails(said)
    m = next((x for x in tails if _known(r, x["id"])), next(iter(tails), None))
    if c is None or m is None:
        r.fault("unread text", n, said)
        return None
    head, told = said[: m.start()], "record"
    rid = next((t for t in r.facts.threads if bare(t) == m["id"]), m["id"])
    f = r.facts.recs.get(rid)
    if f is not None:
        lasted = f", {f.seconds} s" if f.seconds is not None else ""
        words = f"A call on {f.app}{lasted}" if f.kind == "call" else f.words
        if f.kind == "contact":
            words = f.name
        when = printed(r, f) if f.utc is not None else None
        place = (f.source, f.locator)
    elif rid in r.facts.accounts:
        words, when, place = r.facts.accounts[rid][2], None, r.facts.account_place[rid]
        told = "account name"
    elif rid in r.facts.threads:
        words, when, place = r.facts.threads[rid][1], None, r.facts.thread_place[rid]
        told = "thread title"
    elif rid in r.facts.sources:
        s = r.facts.sources[rid]
        words, when, place, told = s.file, None, None, "file"
    else:
        r.fault("wrong text", n, rid, "a record of the case")
        return None
    linked = f is not None and f.kind == "message" and r.kind != "report"  # a report has no links
    tail = " · ".join(
        [
            *([when] if when else []),
            f"{place[0]} {place[1]}" if place else rid,
            *([rid] if place else []),
            "observed record" + (", local time derived" if when else ""),
            *(["See it in its conversation"] if linked else []),
        ]
    )
    opened = [i for a in n.find("a") for i in r.opens(a)]
    if opened != ([rid] if linked else []):
        r.fault("wrong text", n, ", ".join(opened), f"a link that opens {rid}")
    words = bare(words)
    if not head.startswith(words) or bare(said[m.start() :]) != bare(tail):
        r.fault("wrong text", n, said, f"{words} … {bare(tail)}")
        return None
    rest = head[len(words) :].strip()
    if (_OWNERS in rest) != bool(f is not None and _BETWEEN.search(rest) and _one_side(f)):
        r.fault("wrong text", n, rest, "whether the record writes both its sides")
        return None
    while rest:
        if rest.startswith(_OWNERS) and f is not None and _owners(r, c, f):
            rest = rest[len(_OWNERS) :].strip()
            continue
        hit = next(((k, x) for k, p in _NOTES.items() if (x := p.match(rest))), None)
        if hit is None or not _note_holds(r, c, rid, told, hit[0], hit[1]):
            r.fault("wrong text" if hit else "unread text", n, rest, "what the case gives")
            return None
        rest = rest[hit[1].end() :].strip()
    return None


_BETWEEN = re.compile(r" between (?:the same people|accounts of the same)|^For the stated dates ")


def _one_side(f: Fact) -> bool:
    """A record that writes one of its sides and leaves the other blank."""
    return (f.sender is None) != (not f.to)


def _owners(r: PageReader, c: Claim, f: Fact) -> bool:
    """The side a record leaves blank is the claim's phone owner: one person is confirmed as the
    owner of the phone that holds it, the claim is about them, and the side written is not
    theirs."""
    phones = (
        [f.phone] if f.phone else [d for d, p in r.facts.phones.items() if p.source == f.source]
    )
    owner = r.people.owners.get(phones[0], set()) if len(phones) == 1 else set()
    written = [x for x in (f.sender, *f.to) if x]
    return (
        len(owner) == 1
        and owner <= _person_ids(c)
        and not any(owner & r.people.users(x) for x in written)
    )


def _several(r: PageReader, c: Claim, f: Fact) -> bool:
    """An account with more than one confirmed user is all that puts one of the claim's people on
    the record."""
    each = [r.people.users(x) for x in (f.sender, *f.to) if x]
    alone = {p for who in each if len(who) == 1 for p in who}
    return any(len(who) > 1 and who & _person_ids(c) - alone for who in each)


def _person_ids(c: Claim) -> set[str]:
    return {
        p for a in c.assumptions for k in ("person_ids", "sent_by") for p in a.params.get(k) or ()
    }


def _tails(said: str) -> list[re.Match[str]]:
    """The record line at the end of a lead: the latest start that reads to the end."""
    starts = [m.start() for m in re.finditer(r"(?<=[.)]) |(?<=\.)(?=\d{4}-)", said)]
    return [m for i in reversed(starts) if (m := _TAIL.fullmatch(said, i))]


def _known(r: PageReader, i: str) -> bool:
    """Whether the case holds a record, account, thread or file of this id."""
    f = r.facts
    return any(i in x for x in (f.recs, f.accounts, f.sources)) or any(
        bare(t) == i for t in f.threads
    )


def _account_like(r: PageReader, said: str) -> list[str]:
    """The accounts a page may call this."""
    return [a for a in r.facts.accounts if bare(r.facts.labelled(a)) == said]


def digits(s: str) -> str:
    d = re.sub(r"\D", "", s)
    return d[-10:] if len(d) >= 10 else d


def alike(a: str, b: str) -> bool:
    """Two identifiers one login or number may be written as."""
    x, y = a.casefold(), b.casefold()
    return x == y or (len(digits(x)) == 10 and digits(x) == digits(y)) or x in y or y in x


def _skype_id(r: PageReader, account: str) -> str | None:
    """A Skype account's id. Skype writes one id with its own "8:" before it, and without."""
    app, ident = r.facts.accounts[account][:2]
    return ident.casefold().removeprefix("8:") if app.casefold() == "skype" else None


def _people(r: PageReader, c: Claim) -> set[str]:
    """The people a claim's assumptions name, as the page names them."""
    return {bare(r.facts.name(p) or p) for p in _person_ids(c)}


def _note_holds(r: PageReader, c: Claim, rid: str, told: str, kind: str, m: re.Match[str]) -> bool:
    f = r.facts.recs.get(rid)
    w = windows(c).get(bare(m["window"])) if "window" in m.re.groupindex else None
    if kind == "clock":
        if f is None or f.utc is None or w is None:
            return False
        if m["copy"] and m["copy"] != f.source:
            same = [
                x for x in r.facts.recs.values() if x.source == m["copy"] and x.words == f.words
            ]
            return any(_clock_holds(r, x, w, m) for x in same)
        return _clock_holds(r, f, w, m)
    if kind == "dates":
        if f is None or f.utc is None or w is None or m["zone"] != w["tz"]:
            return False
        return (m["a"] == "inside", m["b"] == "inside") == (
            _inside(w, f.utc, False),
            _inside(w, f.utc, True),
        )
    if kind == "elsewhere":
        if f is None or f.utc is None or w is None or not _inside(w, f.utc, False):
            return False
        what = "A call" if f.kind == "call" else f"A {f.app} message"
        if f.side is not None and f.kind == "message" and " stored as " in m["what"]:
            what += f" stored as {f.side[1]}"
        named = [
            list(dict.fromkeys(x for x in a.params.get("channels") or () if x != "call"))
            for a in c.assumptions
        ]
        if bool(m["several"]) != _several(r, c, f):
            return False
        return m["what"] == bare(what) and any(
            m["apps"] == bare(", ".join(apps))
            and (f.kind == "call" or f.app.casefold() not in {x.casefold() for x in apps})
            for apps in named
        )
    if kind == "edge":
        if f is None or f.utc is None or w is None or (f.source, f.app) != (m["source"], m["app"]):
            return False
        lo, hi = (
            datetime.fromisoformat(w[k].replace("Z", "+00:00")) for k in ("start_utc", "end_utc")
        )
        early = m["edge"] == "last before"
        side = [
            x.utc
            for x in r.facts.recs.values()
            if x.kind in ("message", "call") and (x.source, x.app) == (f.source, f.app)
            if x.utc is not None and (x.utc < lo if early else x.utc > hi)
        ]
        return bool(side) and f.utc == (max(side) if early else min(side))
    if kind == "same words":
        quotes = [bare(q) for a in c.assumptions if (q := a.params.get("quoted_text"))]
        word = m["word"]
        quoted = {i for q in quotes for i in r.quotes.counts.holding(q)}
        return (
            f is not None
            and rid not in quoted
            and f.thread in {r.facts.recs[i].thread for i in quoted if i in r.facts.recs}
            and re.search(rf"\b{re.escape(word)}\b", bare(f.words)) is not None
            and any(re.search(rf"\b{re.escape(word)}\b", q, re.I) for q in quotes)
        )
    if kind == "named":
        ok = f is not None and m["name"].casefold() in bare(f.words).casefold()
        return ok and (not m["who"] or _who(r, c, m["who"]))
    if kind == "no part":
        return _no_part(r, c, rid, told, m)
    if kind == "hands":
        return f is not None and (m["own"] or m["near"]) in bare(f.words)
    s = r.facts.sources.get(rid)
    if s is None or bare(m["file"]) != bare(s.file):
        return False
    want = []
    if s.fidelity != "full_extraction":
        want.append(
            "is an examiner-curated report: records the examiner left out are not in it"
            if s.fidelity == "curated_report"
            else "does not say whether it holds the full extraction"
        )
    if s.extraction == "logical":
        want.append(
            "comes from a logical extraction, which holds what the phone's apps still showed when"
            " it was extracted"
        )
    return m["notes"] == "; it ".join(want)


def _who(r: PageReader, c: Claim, said: str) -> bool:
    return set(said.split(" or ")) <= _people(r, c)


def _clock_holds(r: PageReader, f: Fact, w: dict, m: re.Match[str]) -> bool:
    if f.utc is None or m["zone"] != r.facts.zone_names.get(f.source):
        return False
    off = r.facts.offsets.get(f.id) if m["off"] else 0
    if off is None:
        return False
    if m["off"]:
        h, mi = divmod(abs(off), 60)
        if m["off"] != f"UTC{'-' if off < 0 else '+'}{h:02d}:{mi:02d}":
            return False
    t = (f.utc + timedelta(minutes=off)).replace(tzinfo=None)
    zone = ZoneInfo(w["tz"])
    lo, hi = (_wall(w[k], zone) for k in ("start_utc", "end_utc"))
    return m["at"] == f"{t:%Y-%m-%d %H:%M}" and lo <= t <= hi and m["own"] == bare(printed(r, f))


def _name_words(name: str) -> set[str]:
    """The parts of a name: its words, a bare number aside ("DFIR Part 2" and "SUBJECT-2")."""
    said = unicodedata.normalize("NFKC", name).casefold()
    return {w for w in re.findall(r"[^\W_]+", said) if not w.isdecimal()}


def _no_part(r: PageReader, c: Claim, rid: str, told: str, m: re.Match[str]) -> bool:
    """A name the phone gives an account: the entry is that account's, and no word of the name
    is a word of the person the claim names."""
    ids = _account_like(r, m["account"])
    f = r.facts.recs.get(rid)
    kind = "saved contact" if f is not None and f.kind == "contact" else told
    if not ids or m["kind"] != kind or not _who(r, c, m["who"]):
        return False
    source = f.source if f is not None else rid.split(":")[1]
    if m["source"] != source:
        return False
    if f is not None:
        name = f.name
    elif rid in r.facts.accounts:
        name = r.facts.accounts[rid][2]
    else:
        name = r.facts.threads[rid][1]
    if _name_words(name or "") & _name_words(m["who"].replace(" or ", " ")):
        return False
    if kind == "saved contact":
        assert f is not None  # noqa: S101 - the kind says so
        by = {entry_for(f.ident, *r.facts.accounts[i][:2]): r.facts.accounts[i][0] for i in ids}
        if "id" in by:  # the list does not say which app's id it is
            return m["entry"] == bare(f.ident) and m["app"] == by["id"]
        return "number" in by and m["entry"] is None and m["app"] is None
    if kind == "account name":
        return rid in ids or _skype_id(r, rid) in {_skype_id(r, i) for i in ids} - {None}
    ident = r.facts.accounts[ids[0]][1]
    held = r.facts.threads[rid][1] + " " + rid
    members = {a for x in r.facts.in_thread(rid) for a in (x.sender, *x.to) if a}
    return bool(members & set(ids)) or ident in held


# ---------------------------------------------------------------- what a lead says as a whole

TITLES = {
    "other_user": "derived · Who wrote it or who is behind the account",
    "clock": "derived · When it happened",
    "day_boundary": "derived · When it happened",
    "other_app": "derived · What the record holds",
    "app_quiet": "derived · What the record holds",
    "curated": "derived · What the record holds",
    "same_words": "derived · What the words mean",
}


@rule("claim report", "div.alt>span.fam")
def _family(r: PageReader, n: Node) -> object:
    assert n.parent is not None  # noqa: S101
    return r.same(n, TITLES.get(n.parent.attrs.get("data-kind", ""), ""))


def accounts_of(r: PageReader, c: Claim) -> set[str]:
    """Every account the claim's assumptions, checks and labeled records are about, with the
    other ways the same login or number is written."""
    ids: set[str] = set()
    for a in c.assumptions:
        for k in ("account_ids", "sent_by"):
            for x in a.params.get(k) or ():
                ids.update(re.split(r"/(?=acct:)", x))
        ids.update(
            i
            for h in a.params.get("handles") or ()
            for i, (_, ident, name, _own) in r.facts.accounts.items()
            if h.casefold() in (ident.casefold(), name.casefold())
        )
        ids.update(x for x in re.findall(r"acct:[^\s\"',;)/]+", a.text))
    recs = {i for k in c.checks for i in k.records} | {x.record for x in c.items}
    for i in recs:
        f = r.facts.recs.get(i)
        if f is not None:
            f = r.facts.recs[f.carrier] if f.carrier else f
            ids.update(x for x in (f.sender, *f.to) if x)
    return ids


SEARCHED = re.compile(
    r"messages sent by (?P<senders>.+) for a user naming themselves"
    r"|names saved for (?P<saved>.+)|(?P<held>which phones hold each account as their own)"
    r"|messages on (?P<spans>.+) for words about using another person's phone, account or login"
)
_SPAN = re.compile(r"(?P<source>\S+) from (?P<a>[\d-]+ [\d:]+) to (?P<b>[\d-]+ [\d:]+) UTC")


@rule("claim report", "div.alt>p.searched")
def _searched(r: PageReader, n: Node) -> object:
    """Which accounts and which days a lead searched: the claim's own accounts, and the two
    days either side of a record the claim is about."""
    r.whole(n)
    said, c = r.said(n), r.claim_at(n)
    if not said.startswith("Searched messages sent by ") or c is None:
        return r.account(n, said)
    known = accounts_of(r, c)
    near = [r.facts.accounts[a][1] for a in known if a in r.facts.accounts]
    for part in re.split(r"; (?=messages |names saved|which phones)", said[9:].rstrip(".")):
        m = SEARCHED.fullmatch(part)
        ok = m is not None
        if m is not None and (listed := m["senders"] or m["saved"]):
            for one in _split_accounts(r, listed):
                ids = _account_like(r, one)
                if not ids or not any(alike(r.facts.accounts[ids[0]][1], x) for x in near):
                    ok = False
        elif m is not None and m["spans"]:
            for one in m["spans"].split("; "):
                s = _SPAN.fullmatch(one)
                ok = ok and s is not None and _span_holds(r, c, s)
        if not ok:
            r.fault("wrong text", n, part, "what this claim's records name")
    return None


_SUMMARY = re.compile(
    r"(?:For the statements? naming (?P<who>.+?): (?P<n>\d+) record\(s\) point to someone else"
    r" using"
    r" (?:the account or phone|one of the accounts or phones)\."
    r"|Each is listed once, (?P<all>\d+) record\(s\) in all\."
    r"|(?P<no>\d+) record\(s\) give (?:the|an) account's user a name, or point to another"
    r" person using"
    r" (?:the account or phone|one of the accounts or phones); compare them with the person"
    r" the claim"
    r" names\."
    r"|Read in UTC instead of (?P<zone>\S+), the stated dates (?P<dates>.+?) hold (?P<u>\d+)"
    r" record\(s\) between these parties instead of (?P<s>\d+)\."
    r"|(?P<app>\S.*?) has no record in any conversation in (?P<quiet>.+?) on (?P<phones>.+?), while"
    r" the phone's other apps and calls go on\."
    r"|A silence across a whole app can come from the app or the extraction, not only from one"
    r" conversation\."
    r"|Inside (?P<window>.+?) (?:the same people"
    r"|(?P<shared>accounts of the same people, one with several users,)) were in contact outside"
    r" (?P<apps>.+?): (?P<k>\d+)"
    r" record\(s\) on other (?:services, )?apps or calls\.)\s*"
)


def summary_holds(r: PageReader, n: Node, v: str) -> bool:
    """What a lead says of all its records: the people, the zone, the dates and the apps are
    the claim's; its counts are check_totals.py's."""
    c = r.claim_at(n)
    at = 0
    while c is not None and at < len(v):
        m = _SUMMARY.match(v, at)
        if m is None:
            return False
        dated = m["dates"] or m["window"] or m["quiet"]
        w = _dated(c, dated or "")
        if m["who"] and not _who(r, c, m["who"]):
            return False
        if dated and w is None:
            return False
        if m["app"] and w is not None:
            named = {x for a in c.assumptions for x in a.params.get("channels") or ()}
            named |= {r.facts.accounts[a][0] for a in accounts_of(r, c) if a in r.facts.accounts}
            if m["app"] not in named or not _quiet(r, m["app"], m["phones"], w):
                return False
        if m["zone"] and (w is None or w["tz"] != m["zone"]):
            return False
        channels = {
            bare(", ".join(dict.fromkeys(x for x in a.params.get("channels") or () if x != "call")))
            for a in c.assumptions
        }
        if m["apps"] and m["apps"] not in channels:
            return False
        if m["apps"] and bool(m["shared"]) != _some_several(r, n, c):
            return False
        at = m.end()
    return at > 0


def _some_several(r: PageReader, n: Node, c: Claim) -> bool:
    """Whether one of the records a lead lists is on an account several people use."""
    box = n.up("div", "alt")
    ids = [_tails(r.said(x))[0]["id"] for x in (box.find("li") if box else []) if _tails(r.said(x))]
    return any(_several(r, c, f) for i in ids if (f := r.facts.recs.get(i)) is not None)


def _dated(c: Claim, words: str) -> dict | None:
    """The stated time these words name: a claim that says "that night" of two dates has two, each
    printed with its start and end."""
    m = re.fullmatch(r"(?P<raw>.+) \((?P<lo>[\d: -]{16}) to (?P<hi>[\d: -]{16}) UTC\)", words)
    if m is None:
        return windows(c).get(bare(words))
    for a in c.assumptions:
        w = a.params.get("window") or {}
        ends = [w.get(k, "")[:16].replace("T", " ") for k in ("start_utc", "end_utc")]
        if bare(w.get("raw") or "") == bare(m["raw"]) and ends == [m["lo"], m["hi"]]:
            return w
    return None


def _quiet(r: PageReader, app: str, phones: str, w: dict) -> bool:
    """No record of the app on these phones in the window, and this many of the others."""
    lo, hi = (datetime.fromisoformat(w[k].replace("Z", "+00:00")) for k in ("start_utc", "end_utc"))
    for one in phones.split("; "):
        m = re.fullmatch(r"(\S+) \((\d+) other record\(s\)\)", one)
        if m is None:
            return False
        inside = [
            x.app
            for x in r.facts.recs.values()
            if x.kind in ("message", "call") and x.source == m[1]
            if x.utc is not None and lo <= x.utc <= hi
        ]
        if app in inside or len(inside) != int(m[2]):
            return False
    return True


def _split_accounts(r: PageReader, listed: str) -> list[str]:
    """ "a, b" as accounts; an account's own name may hold a comma."""
    out, rest = [], listed
    names = sorted({bare(r.facts.labelled(a)) for a in r.facts.accounts}, key=len, reverse=True)
    while rest:
        hit = next((x for x in names if rest == x or rest.startswith(x + ", ")), None)
        if hit is None:
            return [*out, rest]
        out.append(hit)
        rest = rest[len(hit) + 2 :]
    return out


def _span_holds(r: PageReader, c: Claim, s: re.Match[str]) -> bool:
    recs = {i for k in c.checks for i in k.records} | {x.record for x in c.items}
    pad = timedelta(days=2)
    return any(
        f is not None
        and f.utc is not None
        and f.source == s["source"]
        and (f"{f.utc - pad:%Y-%m-%d %H:%M}", f"{f.utc + pad:%Y-%m-%d %H:%M}") == (s["a"], s["b"])
        for f in (r.facts.recs.get(i) for i in recs)
    )
