"""What the claim search proposed for a claim and what an examiner decided on it, as the claim's
page and the report show it: every part of the claim with its finding, its records, the searches it
rests on, what it waits for and who decided it.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose. The
words, the finding and the AI's reason are held to the answer in the audit log; the records to the
case; the words it quotes to the claim, the document and the records; each search's number to the
log and, where its filters say plainly what they keep, to a count made again (search_counts.py);
who decided, and why, to the log. A text of the search this module has no rule for stays unread.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from urllib.parse import unquote

from eval.fidelity.case_facts import Fact, Phone
from eval.fidelity.case_log import person
from eval.fidelity.case_words import Claim
from eval.fidelity.page_marks import ANSWER_CHECKS
from eval.fidelity.page_tree import Node
from eval.fidelity.phone_zones import WRITTEN
from eval.fidelity.read_decided import acts_on
from eval.fidelity.read_words import PageReader, bare, rule
from eval.fidelity.search_counts import digits, in_words, low
from eval.fidelity.search_log import Decision, Given, Part, Search

SAYS = {
    "shown": "The records show this",
    "differs": "The records say something else",
    "open": "The records do not settle this",
}
NO_ANSWER = {
    "refused": "The model gave no answer that passes code's checks, so there is nothing to read.",
    "no room": "This claim and the case's phones, people and apps leave the model no room to read"
    " a search, so it was not searched to an end.",
    "unfinished": "The search of this claim has no answer: it is still running, or it stopped"
    " before it ended.",
}
HOLDS = {
    "full_extraction": "a full extraction of the apps it parsed. Other apps on the phone are not"
    " in it",
    "curated_report": "a report whose maker chose what it holds, so records may be missing from it",
}
NEW_DECISION = (
    "This part needs a new decision. One was made before something it rests on, or waits for,"
    " changed in the case. That one no longer counts."
)
STOPPED = (
    "This answer no longer counts. The claim or a record it cites changed since, or code's checks"
    " now refuse it. The next audit searches again."
)
NOTHING = (
    "No record the search found settles this. If it is an opinion, a conclusion or an argument, no"
    " phone record could show it."
)
QUOTED = re.compile(r"[\"“]([^\"“”]+)[\"”]")
_DATED = re.compile(
    r"\d\s?[ap]\.?m\b|\b\d{1,2}:\d\d\b|\b(?:january|february|march|april|may|june|july|august"
    r"|september|october|november|december) \d|\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b",
    re.I,
)
# a claim that writes its own zone, "6:01 p.m. Eastern" too, needs no phone's
_ZONE_WRITTEN = re.compile(
    rf"{WRITTEN.pattern}|(?i:[ap]\.?m\.? (?:eastern|central|mountain|pacific)\b"
    r"|\b(?:eastern|central|mountain|pacific) time\b)"
)
PARTS_HEAD = "The parts of the claim this verdict rests on"
PARTS_HEADS = "Part of the claim|Finding|What it rests on|Decided by".split("|")


def search_of(r: PageReader, c: Claim) -> Search | None:
    """The claim's search, where the audit on screen ran one."""
    s = r.words.search.claims.get(c.id)
    return s if s is not None and (s.asked or s.parts or s.outcome != "unfinished") else None


# ---------------------------------------------------------------- what the answer itself says


def stands(words: str, text: str) -> bool:
    """Whether a text holds some words, each stretch between two gaps ("...") in its order."""
    text, at = low(text), 0
    for piece in re.split(r"\[?(?:\. ?){3,}\]?", low(words)):
        at = text.find(piece.strip(), at)
        if at < 0:
            return False
    return True


# what the search's own lists print where a record gives no value, which a reason may repeat
_OF_THE_LIST = {"not in the record"}


def held_words(r: PageReader, c: Claim, text: str) -> str | None:
    """The first words a sentence of the model's quotes that stand in neither the claim, nor its
    paragraph, nor a record of the case."""
    for w in QUOTED.findall(text):
        p = r.words.paragraphs.get(c.paragraph)
        if stands(w, f"{c.text} {p.whole if p else ''}"):
            continue
        if low(w) in _OF_THE_LIST:
            continue
        if not any(
            stands(w, f.words) or stands(w, unquote(f.words)) or low(w) == low(f.name)
            for f in r.facts.recs.values()
        ):
            return str(w)
    return None


def answer_faults(r: PageReader, n: Node, c: Claim, p: Part) -> None:
    """What the stored answer itself must keep: each quote stands in its record, letter for
    letter, and each number is what the case holds."""
    for i, quote in p.records:
        f = r.facts.recs.get(i)
        if f is None:
            r.fault("wrong text", n, i, "a record of the case")
        elif quote and quote not in f.words and bare(quote) not in bare(f.words):
            r.fault("wrong text", n, quote, f"words of {i}: {f.words}")
    for text in (p.why, (p.confirm or {}).get("because") or ""):
        if (w := held_words(r, c, text)) is not None:
            r.fault("wrong text", n, w, "words of the claim, the document or a record")
    for s in p.searches:
        counted(r, n, s, s.get("found"))


def counted(r: PageReader, n: Node, s: dict, said: object) -> None:
    """A search's number is the one the case gives, counted again; where this tracer does not
    count that search, the result says that the log alone vouches for it."""
    if s.get("ok") is False or s.get("search") == "around":
        return
    mine = r.recount.of(str(s.get("search")), s.get("filters") or {})
    line = in_words(s)
    if mine is None:
        r.by_log.add(line)
    else:
        r.counted.add(line)
        if mine != said:
            r.fault("wrong text", n, line, f"{mine} found")


def changed(r: PageReader, c: Claim, p: Part) -> bool:
    """Whether a record the part cites is no longer what it quotes."""
    return any(
        (f := r.facts.recs.get(i)) is None or (q and bare(q) not in bare(f.words))
        for i, q in p.records
    )


# ---------------------------------------------------------------- the card on the claim's page


def finding(p: Part, d: Decision | None) -> str:
    """The finding: the AI's reading, or an examiner's once they accepted it."""
    if p.finding == "open":
        return "The AI did not settle this from these files"
    c, once = p.confirm or {}, ""
    if p.finding == "confirm":
        once = (
            f", once you confirm that {c['account']} is {c['person']}"
            if c.get("account")
            else f", once you confirm that {c.get('phone')} was on {c.get('zone')} time"
        )
    if d is not None and d.did == "accept":
        now = SAYS["differs" if p.finding == "differs" else "shown"]
        return f"{now}{once}. Accepted by {person(d.by)}"
    return f"The AI reads this as {'different' if p.finding == 'differs' else 'shown'}{once}"


def because(d: Decision | None) -> str:
    return f" Reason: {d.reason}" if d is not None and d.reason else ""


def quotes(text: str) -> str:
    """A sentence of the model's, with the quote marks a page sets around the words it quotes."""
    return QUOTED.sub(lambda m: f"“{m[1]}”", text)


def lead(r: PageReader, s: Search) -> str:
    if not s.parts:
        return NO_ANSWER.get(s.outcome, NO_ANSWER["unfinished"])
    n = sum(bool(a.get("ok")) for a in s.asked)
    by = f" by {r.words.search.model}" if r.words.search.model else ""
    return (
        f"Proposed{by} after {plural_es(n)} of the phone records. Read the records, then decide"
        " each part. Check who did it, every number and every “not”: Mabillon's own checks do not"
        " catch every misreading. Nothing counts until you decide it, and the claim needs every"
        " part shown and accepted."
    )


def plural_es(n: int) -> str:
    return f"{n} search{'' if n == 1 else 'es'}"


def files(r: PageReader) -> list[str]:
    """Each phone's file and how much of the phone it can hold."""
    out = []
    for sid in sorted({p.source for p in r.facts.phones.values()}):
        f = r.facts.sources[sid]
        said = HOLDS.get(f.fidelity, "how much of the phone it holds is not known")
        whole = (r.words.coverage.get(sid) or {}).get("apps_read_in_full")
        if whole is not None:
            said += f". Apps read in full: {', '.join(sorted(whole)) or 'none'}"
        out.append(f"{f.file}: {said}.")
    return out


@rule("claim", "section#claim-search")
def _card(r: PageReader, n: Node) -> object:
    c = r.claim
    s = search_of(r, c) if c is not None else None
    if c is None or s is None:
        r.fault("wrong text", n, "a claim search", "a claim the audit searched")
        return None
    top = [k for k in n.kids if isinstance(k, Node)]
    r.shell(n)
    want = ["What the AI found for this claim", "inferred: the model's proposal", lead(r, s)]
    stopped = bool(s.parts) and (
        c.id in r.words.history.edited or s.refused or any(changed(r, c, p) for p in s.parts)
    )
    said = [k for k in top if k.tag in ("h2", "p")]
    if s.parts and not stopped and any(r.said(k) == STOPPED for k in said):
        stopped = checks_moved(s)
        if stopped:
            cited = set(c.verdict.cited.get("parts") or ()) if c.verdict is not None else set()
            rests = any(cited & (p.ids | p.was) for p in s.parts)
            on = f": {c.verdict.verdict}, and the verdict rests on it" if rests else ""
            r.refused.add(f"{c.id}{on}")
    want += [STOPPED] if stopped else []
    r.each(n, said, want)
    lists = [k for k in top if k.is_a("ol", "cs-parts")]
    rows = [k for x in lists for k in x.kids if isinstance(k, Node)]
    for x in lists:
        r.shell(x)
    for li, p in zip(rows, s.parts, strict=False):
        _part(r, li, c, s, p, stopped)
    for li in rows[len(s.parts) :]:
        r.same(li, "")
    for p in s.parts[len(rows) :]:
        r.fault("missing text", n, "", f"the part “{p.words}”")
    asks = [k for k in top if k.attrs.get("id") == "same-event"]
    _same_event(r, n, asks, s, stopped)
    folds = [k for k in top if k.tag == "details"]
    if len(folds) != 1:
        r.fault("missing text", n, "", "What was searched")
    for x in folds[:1]:
        _searched(r, x, s)
    known = {id(x) for x in (*said, *lists, *asks[:1], *folds[:1])}
    for k in top:
        if id(k) not in known:
            r.walk(k, ruled=False)  # a box this rule does not know: its words are unread
            r.whole(k)
    return None


def checks_moved(s: Search) -> bool:
    """Whether code's checks are others than those that took the answer. Only then can code refuse
    an answer whose claim and records stand as they were. Nothing stored says why it does, so the
    result lists the claim; the page is held to the stored answer and may offer no decision."""
    return any(v != s.checks.get(k) for k, v in ANSWER_CHECKS.items())


def _searched(r: PageReader, n: Node, s: Search) -> None:
    """Every search the AI asked for with what it found, and the files it was asked of."""
    asked = [in_words(a) for a in s.asked]
    done = sum(bool(a.get("ok")) for a in s.asked)
    for a in s.asked:
        counted(r, n, a, a.get("total"))
    r.same(
        n,
        " ".join(
            [
                f"What was searched ({plural_es(done)})",
                *(asked or ["nothing"]),
                "The files searched. A record that is not in them may still have existed:",
                *files(r),
            ]
        ),
    )


def _part(r: PageReader, li: Node, c: Claim, s: Search, p: Part, stopped: bool) -> None:
    """One part, line by line in order: its words, the finding, why, the records, what it rests
    on, what it waits for, the decision and the forms that give one."""
    if li.attrs.get("id") != f"claim-part-{p.n}":
        r.fault("wrong text", li, li.attrs.get("id", ""), f"claim-part-{p.n}")
    # a decision on the part as it was is none on the part as it is
    gone = c.id in r.words.history.edited or changed(r, c, p)
    d = None if gone else p.stands
    if not stopped:
        answer_faults(r, li, c, p)
    accepted = d is not None and d.did == "accept"
    why = quotes(p.why)
    want: list[str | list[Fact]] = [p.words]
    if accepted:
        want += [f"{finding(p, d)}.{because(d)}", f"The AI's reason: {why}"]
    else:
        want.append(f"{finding(p, d)}. {why}")
    if p.confirm is not None:
        want.append(f"What points to it: {quotes(p.confirm.get('because') or '')}")
    recs = [r.facts.recs[i] for i, _ in p.records if i in r.facts.recs]
    if recs:
        want.append(recs)
    kids = [k for k in li.kids if isinstance(k, Node)]
    kept = [k for k in kids if " names no recipient. It stands in the chat " in r.said(k)]
    want += [_kept(r, k, recs, p) for k in kept]
    if p.searches:
        used = "; ".join(in_words(x) for x in p.searches)
        want.append(f"Rests on what code found for {used}.")
    if p.finding == "open" and not p.records and not p.searches:
        want.append(NOTHING)
    waits = [k for k in kids if k.tag == "p" and r.said(k).startswith("Waits for ")]
    own = r.facts.recs.get(d.record) if d is not None and d.did == "own" else None
    want += _waits(r, li, c, p, [*recs, *([own] if own else [])], waits)
    if p.outdated and not gone and not stopped:
        want.append(NEW_DECISION)
    if d is not None and not accepted:
        did = "Rejected" if d.did == "reject" else f"“{SAYS.get(d.says, d.says)}”, decided"
        want.append(f"{did} by {person(d.by)}.{because(d)}")
    if not stopped:
        want += _forms(s, p, d)
    r.shell(li)
    for k, x in zip(kids, want, strict=False):
        if isinstance(x, list):
            _records(r, k, x)
        else:
            r.same(k, x)
    for k in kids[len(want) :]:
        r.same(k, "")
    for x in want[len(kids) :]:
        r.fault("missing text", li, "", x if isinstance(x, str) else "a table of its records")
    for k in kids:
        acts_on(r, k, "part", p.ids or {part_named(r, k)} - p.was)
        acts_on(r, k, "claim", {c.id})
    if waits:
        _opens(r, waits)


def part_named(r: PageReader, k: Node) -> str:
    """The part a form names, where no entry of the log says its id yet: it is one of this claim."""
    ids = [x.attrs.get("value", "") for x in k.find("input") if x.attrs.get("name") == "part"]
    ok = r.claim is not None and all(
        re.fullmatch(rf"part:{re.escape(r.claim.id)}\|[0-9a-f]{{64}}", i) for i in ids
    )
    return ids[0] if ids and ok and len(set(ids)) == 1 else "a part of this claim"


def _records(r: PageReader, n: Node, recs: list[Fact]) -> None:
    """The part's records as the case stores them, each row with its own file and tier."""
    if not n.is_a("table", "recs"):
        r.same(n, "a table of its records")
        return
    rows, titles = r.table_words(recs, recs)
    split = len({f.thread for f in recs if f.kind == "message"}) > 1
    for cells, f in zip(rows, recs, strict=True):
        if not split and f.kind == "message":
            cells[-2] += f" in thread {f.title}"
        cells[-1] = f"{r.file_of(f.source)}, at {f.locator}"
        cells.insert(-1, "observed")
    excel = all(r.facts.sources[f.source].kind == "cellebrite_excel" for f in recs)
    r.shell(n)
    heads = n.find("th")
    r.each(n, heads, [*titles[:-1], "Tier", "Row in the file" if excel else titles[-1]])
    r.cells(n, [x for x in n.find("tr") if x.one("td")], rows)
    for x in (*n.find("thead"), *n.find("tr")):
        if x.one("th"):
            r.shell(x)


def _kept(r: PageReader, k: Node, recs: list[Fact], p: Part) -> str:
    """A sent message whose row names nobody it went to, and the account its chat is stored
    under: one the file has, whose own id is in the chat's."""
    said = r.said(k)
    f = next((f for f in recs if said.startswith(f"{f.id} names no recipient")), None)
    under = re.search(r"stored under this account: (.*?)\. That shows", said)
    account = under[1] if under else ""
    known = {
        r.facts.account(a)
        for a, (app, ident, _, _) in r.facts.accounts.items()
        if f is not None and f.thread and ident and app == f.app and low(ident) in low(f.thread)
    }
    if (
        f is None
        or p.finding == "open"
        or f.direction != "outgoing"
        or f.to
        or not any(low(x) in low(account) or low(account) in low(x) for x in known)
    ):
        return "(no such chat is stored under this account)"
    return (
        f"{f.id} names no recipient. It stands in the chat stored under this account: {account}."
        " That shows it was sent to that account, not that anyone received or read it."
    )


# ---------------------------------------------------------------- what a part waits for


def _waits(
    r: PageReader, li: Node, c: Claim, p: Part, recs: list[Fact], there: list[Node]
) -> list[str]:
    """What an examiner still has to settle elsewhere before the part can count. Whose account it
    is and which zone a phone was in are read again from the case; a name nobody tied, and a phone
    whose zone nobody settled, are held to the part's own words and the case's links and zones."""
    out = []
    q = p.confirm or {}
    if q.get("account"):
        if not linked(r, recs, str(q["account"]), str(q["person"])):
            out.append(
                "Waits for you to confirm whose account it is. Accepting the part does not do"
                " that. Link the account to the person on Identities."
            )
    elif q.get("phone"):
        phone = phone_named(r, str(q["phone"]))
        given = r.zones.given.get(phone.id) if phone is not None else None
        if not given:
            name = phone.label if phone is not None else q["phone"]
            out.append(f"Waits for the phone's time zone. Give {name} its zone on Set up and run.")
    said = [r.said(k) for k in there]
    names = _between(said, "Waits for a confirmed link. It names ", ", and nobody has tied")
    looked = [r.recount.rows(str(s.get("search")), s.get("filters") or {}) for s in p.searches]
    all_ = [*recs, *(f for rows in looked for f in rows or ())]  # what it cites and its searches
    known = None not in looked
    must = [w for w in people_in(r, p.words) if not tied(r, all_, w)] if known else []
    if names is not None or must:
        who = [w for w in names.split(", ")] if names else []
        own = QUOTED.sub("", p.words)
        for w in who:
            if low(w) not in low(own) or (w in people_in(r, p.words) and tied(r, all_, w)):
                r.fault("wrong text", li, w, "a name in the part that nobody tied to its records")
        for w in must:
            if not any(low(w) in low(x) or low(x) in low(w) for x in who):
                r.fault("missing text", li, "", f"that nobody tied {w} to these records")
        out.append(
            f"Waits for a confirmed link. It names {names or ', '.join(must)}, and nobody has tied"
            " that name to an account or phone on these records. Do it on Identities; a person the"
            " case lacks is added on Set up and run."
        )
    on = _between(
        said, "Waits for a time zone. It names a time or a day, and the zone of ", " is not settled"
    )
    needs = zones_open(r, c, p, all_)
    if on is not None or needs:
        listed = on.split(", ") if on else []
        labels = {x.label for x in r.facts.phones.values() if unsettled(r, x.source, (None, None))}
        if any(x not in labels for x in listed) or any(x not in listed for x in needs):
            r.fault("wrong text", li, on or "", f"the phones no zone is settled for: {needs}")
        out.append(
            f"Waits for a time zone. It names a time or a day, and the zone of"
            f" {on or ', '.join(needs)} is not settled. Settle it."
        )
    return out


def _between(said: list[str], start: str, end: str) -> str | None:
    for x in said:
        if x.startswith(start) and end in x:
            return x[len(start) : x.rindex(end)]
    return None


def people_in(r: PageReader, words: str) -> list[str]:
    """The people of the case a part's own words name in full, outside what it quotes."""
    # "@northstar" is an account's handle and names nobody
    own = re.sub(r"(?<![\w@])@\w+", " ", low(QUOTED.sub(" ", words)))
    own = f" {re.sub(r'[^a-z0-9]+', ' ', own)} "
    names = [n for n in r.facts.people.values() if n]
    return [n for n in names if f" {re.sub(r'[^a-z0-9]+', ' ', low(n)).strip()} " in own]


def sides(r: PageReader, recs: list[Fact]) -> set[str]:
    """The accounts on some records: who sent and got them, who is in their chats, and a saved
    number's."""
    out = {a for f in recs for a in (f.sender, *f.to) if a}
    out |= {a for f in recs if f.kind == "message" for a in r.recount.in_chat[f.thread or ""]}
    key = r.recount.key  # a number is one, however it is written
    saved = {key(f.ident) for f in recs if f.kind == "contact"}
    return out | {a for a, x in r.facts.accounts.items() if key(x[1]) in saved}


def tied(r: PageReader, recs: list[Fact], name: str) -> bool:
    """Whether an examiner tied somebody to an account or a phone on these records."""
    who = {i for i, n in r.facts.people.items() if low(n) == low(name)}
    if any(who & r.recount.users(a) for a in sides(r, recs)):
        return True
    return any(who & r.people.owners.get(f.phone or "", set()) for f in recs)


def phone_named(r: PageReader, name: str) -> Phone | None:
    """The phone a search or a part calls so: by its id, its file's id or a name of it."""
    names = {
        p.id: {low(x) for x in (p.id, p.source, p.label, p.model, *p.names) if x}
        for p in r.facts.phones.values()
    }
    named = [i for i, x in names.items() if low(name) in x]
    return r.facts.phones[named[0]] if len(named) == 1 else None


def linked(r: PageReader, recs: list[Fact], account: str, name: str) -> bool:
    """Whether an examiner confirmed that the account a part names is that person's: it is on the
    part's records, by its own number or handle or else by a name it is shown under."""
    who = {i for i, n in r.facts.people.items() if low(n) == low(name)}
    said, number = f" {low(account)} ", digits(account)[-10:]
    on = sorted(a for a in sides(r, recs) if a in r.facts.accounts)

    def written(a: str) -> bool:
        ident = r.facts.accounts[a][1]
        return (len(number) >= 7 and digits(ident)[-10:] == number) or f" {low(ident)} " in said

    def named(a: str) -> bool:
        return any(f" {low(n)} " in said for n in r.names_of(a))

    meant = [a for a in on if written(a)] or [a for a in on if named(a)]
    return bool(meant) and all(who & r.recount.users(a) for a in meant)


def unsettled(r: PageReader, source: str, at: tuple[datetime | None, datetime | None]) -> bool:
    """Whether nobody settled the zone of a phone between two times; with none, at any."""
    phone = r.facts.phone_of.get(source)
    if phone is None:
        return False
    if r.zones.denied(source):
        return True
    if phone.id not in r.zones.stated:
        return not r.zones.given.get(phone.id)
    return r.zones.file_alone(source, at)


def zones_open(r: PageReader, c: Claim, p: Part, recs: list[Fact]) -> list[str]:
    """The phones a part surely waits for, as nobody settled their clock: that of a record it
    rests on where it names a time or a day, and each one a search with a first or a last day of
    its looked on."""
    if _ZONE_WRITTEN.search(c.text):
        return []
    open_: set[str] = set()
    if _DATED.search(QUOTED.sub(" ", p.words)):
        open_ |= {
            f.phone or ""
            for f in recs
            if f.utc is not None and unsettled(r, f.source, (f.utc, f.utc))
        }
    for s in p.searches:
        asked = {k: str(v) for k, v in (s.get("filters") or {}).items() if v}
        ends = [(k, asked[k]) if k in asked else None for k in ("after", "before")]
        named = phone_named(r, asked["phone"]) if "phone" in asked else None
        if not any(ends) or ("phone" in asked and named is None):
            continue
        for i, phone in r.facts.phones.items():
            zone = r.facts.zones.get(phone.source) or UTC
            at = [r.recount.moment(*e).replace(tzinfo=zone) if e else None for e in ends]
            if named in (None, phone) and unsettled(r, phone.source, (at[0], at[1])):
                open_.add(i)
    phones = sorted(open_)
    return [r.facts.phones[i].label for i in phones if i in r.facts.phones]


def _opens(r: PageReader, waits: list[Node]) -> None:
    """Each line's links go where it says."""
    where = {"Identities": "/identities", "Set up and run": "/setup", "Settle it": "/"}
    for k in waits:
        for a in k.find("a"):
            to, way = a.attrs.get("href", ""), where.get(r.said(a), "(no such page)")
            if to.split("?")[0].split("#")[0] not in (way, "/setup" if way == "/" else way):
                r.fault("wrong text", a, to, way)


# ---------------------------------------------------------------- the forms


def _forms(s: Search, p: Part, d: Decision | None) -> list[str]:
    """The decisions that can be made on a part: none to accept where nothing was settled."""
    n, open_ = p.n, p.finding == "open"
    quick = "" if open_ else f"⟦Reason for part {n} (optional)⟧⟦Reason (optional)⟧"
    if not open_ and (d is None or d.did != "accept"):
        quick += f"⟦Accept: part {n}⟧⟦accept⟧Accept"
    if not open_ and (d is None or d.did != "reject"):
        quick += f"⟦Reject: part {n}⟧⟦reject⟧Reject"
    says = "".join(f"⟦{k}⟧{v}" for k, v in SAYS.items() if k != p.finding)
    on = "".join(f"⟦{i}⟧{kind_word(i)} {i.rsplit(':', 1)[-1]}" for i in s.cited)
    own = f"Decide it yourself What the records say {says}"
    if on:
        own += f" Record it rests on none{on}"
    own += (
        f" ⟦Your reason for part {n}⟧⟦Your reason, in at least three words⟧"
        f" ⟦Record my own finding: part {n}⟧⟦overrule⟧Record my own finding"
    )
    if d is None:
        return [x for x in (quick, own) if x]
    return [
        f"Change this decision ⟦Take it back: part {n}⟧⟦reopen⟧Take it back"
        f"{f' {quick}' if quick else ''} {own}"
    ]


def kind_word(record: str) -> str:
    return {"msg": "message", "call": "call", "contact": "contact", "att": "attachment"}.get(
        record.split(":", 1)[0], "record"
    )


def _same_event(r: PageReader, n: Node, there: list[Node], s: Search, stopped: bool) -> None:
    """The one question about records that nothing links: whether it stands is for the rules; what
    it says, and who answered it, is held to the log."""
    ids = [sorted(p.ids) for p in s.parts]
    mine = [a for a in s.same if all(any(i in a.parts for i in x) for x in ids)]
    last = mine[-1] if mine and len(mine[-1].parts) == len(ids) else None
    if last is not None and not stopped and not there:
        r.fault("missing text", n, "", "Are these records about the same event?")
    for box in there[1:]:
        r.same(box, "")
    if not there:
        return
    if stopped or len({i for p in s.parts for i, _ in p.records}) < 2:
        r.fault("wrong text", there[0], "Are these records about the same event?", "one record")
    form = "⟦Reason (optional)⟧⟦yes⟧Yes, the same event⟦no⟧No"
    told = ""
    if last is not None:
        why = f" Reason: {last.reason}" if last.reason else ""
        told = f"{'Yes' if last.yes else 'No'}, by {person(last.by)}.{why} Change the answer "
    r.same(
        there[0],
        "Are these records about the same event? The parts rest on separate records, and no record"
        f" says that they belong together. {told}{form}",
    )
    acts_on(r, there[0], "claim", {s.claim})


# ---------------------------------------------------------------- the report


def given_parts(r: PageReader, c: Claim) -> list[Given]:
    """The parts a claim's verdict rests on, as the rules were given them, in the claim's order."""
    cited = set(c.verdict.cited.get("parts") or ()) if c.verdict is not None else set()
    given = [g for g in r.words.search.given.get(c.id, ()) if g.id in cited]
    return given if len(given) == len(cited) else []


def step(p: Part) -> str:
    """Who decided a part and what they said."""
    d = p.stands
    if d is None:
        return "No expert has decided it"
    what = {"accept": "Expert accepted", "reject": "Expert rejected"}.get(
        d.did, f"Expert's own finding, {d.says}"
    )
    return f"{what}: {d.by}{f': {d.reason}' if d.reason else ''}"


def rests(p: Part) -> str:
    on = [f"record {i}" for i, _ in p.records]
    return "; ".join([*on, *(in_words(x) for x in p.searches)]) or "no record"


def parts_rows(r: PageReader, c: Claim) -> list[list[str]]:
    """The report's table of the parts a verdict rests on."""
    v = c.verdict
    assert v is not None  # noqa: S101 - the caller has one
    out = []
    for g in given_parts(r, c):
        p, d = g.part, g.part.stands
        on = [
            f"{q} {r.facts.exported(f)} {i}, observed"
            for i, q in p.records
            if (f := r.facts.recs.get(i)) is not None
        ]
        on += [in_words(x) for x in p.searches]
        own = r.facts.recs.get(d.record) if d is not None and d.did == "own" else None
        if own is not None:
            on.append(f"named by the expert: {r.facts.exported(own)} {d.record}")
        found = p.found or p.finding  # what was found on the part, whatever the verdict became
        out.append(
            [
                p.words,
                f"{'shown' if found == 'confirm' else found}"
                f" {'confirmed' if d is not None else 'counsel_reviewed'}",
                " ".join(on) or "no record",
                step(p),
            ]
        )
    return out


__all__ = ["PARTS_HEAD", "PARTS_HEADS", "given_parts", "parts_rows", "rests", "step"]
