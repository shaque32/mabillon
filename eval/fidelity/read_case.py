"""The Case page and the Identities page, read whole.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

import json
import re

from eval.fidelity.page_tree import Node
from eval.fidelity.phone_zones import ANSWERS, ON_CASE_PAGE, QUESTION
from eval.fidelity.read_claims import GROUPS, groups
from eval.fidelity.read_words import GO, PageReader, bare, rule

KINDS = {
    "ufdr": "Cellebrite UFDR",
    "leapp": "iLEAPP or ALEAPP output",
    "govdoc": "Government document",
}
COVERAGE = {
    "full_extraction": "Full extraction",
    "curated_report": "Curated report",
    "unknown": "Not known (cannot show absence)",
}
SEEN = {
    "full_extraction": "a full extraction",
    "curated_report": "an examiner-curated report",
    "unknown": "of unknown coverage",
}


def words(s: str) -> str:
    return "Not known" if s == "unknown" else s.replace("_", " ").capitalize()


# ---------------------------------------------------------------- the menu on every screen page

SCREEN = "home claims claim evidence identities selection timeline gaps"
BAR = ["Claims", "Report", "Set up and run"]
MENU = [
    *["Case", "Claims", "Report", "Request letter", "Identities", "Exhibits", "Selection"],
    *["Timeline", "Gaps", "Set up and run", "Audit log", "Activity", "All cases"],
]


@rule(SCREEN, "nav.tabs")
def _menu(r: PageReader, n: Node) -> object:
    """Every page of the case, once, and the name of the one that is open."""
    r.listed(n, [r.said(a) for a in n.find("a")], BAR + MENU, "the menu")
    here = {"home": "Case", "claim": "Claims", "evidence": "Claims"}.get(r.kind)
    r.listed(
        n, [r.said(x) for x in n.find("span", "cur")], [here or r.kind.capitalize()], "the menu"
    )
    return GO


# ---------------------------------------------------------------- the case page


@rule("home", "h1")
def _title(r: PageReader, n: Node) -> object:
    return r.same(n, r.facts.case)


@rule("home", "div.casestatus")
def _status(r: PageReader, n: Node) -> object:
    by = groups(r)
    k = len(r.states.waiting)
    head = f"{k} claim{'s' if k != 1 else ''} need{'' if k != 1 else 's'} you"
    counts = "".join(f"{GROUPS[g]} {len(by[g])}" for g in ("con", "unp", "sup"))
    return r.same(n, f"{head if k else 'Nothing waits on you'} {counts}")


@rule("home", "ul.setuplist")
def _setup(r: PageReader, n: Node) -> object:
    """Each phone: its label, its file, who the expert stipulated used it and what the document
    calls it."""
    want = []
    for p in r.facts.phones.values():
        said = f"{p.label} From {p.source}"
        for s in r.words.stipulations:
            if s["subject_id"] == p.id and s["status"] == "confirmed":
                said += f"⟦{p.id}⟧Stipulated: {s['statement'].replace(f' ({p.id})', '')}"
        if p.names:
            said += f" · the document calls it {', '.join(p.names)}"
        want.append(said)
    docs = [f"{title} ({kind})" for title, kind in r.words.titles.values()]
    want.append(f"Government documents{', '.join(docs)}")
    r.each(n, n.find("li"), want)
    return None


def _entries(r: PageReader, n: Node) -> int:
    """How long the audit log was when the page was drawn: the page's own number when it is one
    the log had on an opening of this page, else the length now."""
    m = re.search(r"(\d+) entries", r.said(n))
    return int(m[1]) if m and int(m[1]) in r.words.entries else max(r.words.entries)


@rule("home", "section.zone-question")
def _zone_question(r: PageReader, n: Node) -> object:
    """The question about each phone's time zone, once for a phone whose file states one, with the
    answer given."""
    z = r.zones
    if n is not r.root.find("section", "zone-question")[0]:
        r.fault("wrong text", n, "the question again", "the question once")
    r.each(n, n.find("h2"), ["Each phone's time zone"])
    choices = " ".join(f"⟦{k}⟧{v}" for k, v in ANSWERS.items())  # what each saves, and says
    want = []
    for i, zone in z.stated.items():
        said = f"{r.facts.phones[i].label} {i} "
        if i in z.now:
            answer, by, at = z.now[i]
            said += (
                f"{ANSWERS[answer]}, answered by {by.removeprefix('expert:')} on {r.stamp(at)}."
                f" {ON_CASE_PAGE.get(answer, '')} You can change it. A change applies when you run"
                " the audit again. "
            )
        want.append(f"{said}{QUESTION.format(zone)} {choices} Save")
    boxes = n.find("div", "zone-phone")
    r.each(n, boxes, want)
    for i, box in zip(z.stated, boxes, strict=False):
        named = [x.attrs.get("value") for x in box.find("input") if x.attrs.get("name") == "device"]
        if named != [i]:
            r.fault("wrong text", box, ", ".join(map(str, named)), f"a form for {i}")
    return GO


@rule("home", "p.rec-line")
def _record(r: PageReader, n: Node) -> object:
    run = r.words.run
    assert run is not None  # noqa: S101 - a page of an audited case
    return r.same(
        n,
        f"Audit run {r.stamp(run[1])} ({run[6] or 'full audit'}) · rule version {run[4]} ·"
        f" audit log verified,"
        f" {_entries(r, n)} entries · {r.words.flags} flags",
    )


@rule("home", "dl.record")
def _details(r: PageReader, n: Node) -> object:
    run = r.words.run
    assert run is not None  # noqa: S101
    config = json.loads(run[5])
    commit = f", commit {str(config['build']['commit'])[:12]}"
    quote = config.get("quote_check", "")
    want = [
        ("Latest run", f"{run[0]} ({run[6] or 'full audit'}) · its claims, one by one"),
        ("Started (UTC)", run[1]),
        (
            "Versions",
            f"Mabillon {config['build']['release']}{commit}, rule version {run[4]}, quote"
            f" check {quote},"
            f" contracts {run[3]}",
        ),
        ("Audit log", f"{_entries(r, n)} entries, hash chain verified"),
        ("Flags", str(r.words.flags)),
    ]
    r.each(n, n.find("dt"), [k for k, _ in want])
    r.each(n, n.find("dd"), [v for _, v in want])
    return None


@rule("home", "table")
def _sources(r: PageReader, n: Node) -> object:
    """The chain of custody: every file with its hash."""
    want = []
    for s in sorted(r.facts.sources.values(), key=lambda s: s.id):
        want.append(
            [
                f"{s.file} {s.id}",
                KINDS.get(s.kind, s.kind),
                COVERAGE.get(s.fidelity, s.fidelity),
                words(s.extraction),
                s.sha,
                f"{s.tool} {s.version}".strip(),
                r.stamp(r.words.imported[s.id]),
            ]
        )
    r.cells(n, [x for x in n.find("tr") if x.one("td")], want)
    heads = "File Kind Coverage Extraction SHA-256 Tool Imported\u00a0(UTC)".split(" ")
    r.each(n, n.find("th"), heads)
    return None


@rule("home", "div.card>div.in")
def _withheld(r: PageReader, n: Node) -> object:
    """The model words Mabillon does not print, by item."""
    held = [
        (c.id, x.id)
        for c in (r.words.claims[i] for i in r.words.order)
        for a in c.assumptions
        for x in c.items
        if x.assumption == a.id and r.states.withheld(x)
    ]
    if not held or "withheld" not in r.said(n):
        return GO
    k = len(held)
    want = [f"{c} {i}: not yet acknowledged" for c, i in held]
    r.hold(
        n,
        [
            (
                "div.in>p",
                f"{k} model rationale{'' if k == 1 else 's'} withheld: each uses a word Mabillon"
                " does not print, so the item shows a notice instead and needs expert review. 0"
                f" acknowledged by the expert, {k} not yet.",
            )
        ],
    )
    found = n.find("li")
    r.each(n, found, want)
    return GO


# ---------------------------------------------------------------- the identities page


def _naming(r: PageReader, name: str) -> list[str]:
    """The claims whose words hold a name."""
    pat = re.compile(rf"(?<!\w){re.escape(bare(name))}(?!\w)", re.I)
    return [i for i in r.words.order if pat.search(bare(r.words.claims[i].text))]


def _using(r: PageReader, name: str) -> list[str]:
    """The claims that use a name for a person, as the page counts them: the name stands alone in
    capitals, or the model read it as a person of the claim."""
    alone = (
        re.compile(rf"\b{re.escape(bare(name))}\b(?!\s+[A-Z]{{3}})")
        if re.fullmatch(r"[A-Z'’ -]+", name)
        else None
    )
    return [
        i
        for i in _naming(r, name)
        if (alone and alone.search(bare(r.words.claims[i].text)))
        or any(
            f" {bare(name)} ".casefold() in f" {bare(x)} ".casefold()
            for x in r.words.read_people.get(i, ())
        )
    ]


def _person(r: PageReader, n: Node) -> str:
    box = n if n.is_a("section", "person") else n.up("section", "person")
    return box.attrs.get("id", "") if box is not None else ""


@rule("identities", "div.counts")
def _counts(r: PageReader, n: Node) -> object:
    of = [x["status"] for x in r.words.links]
    said = "".join(
        f"{w} {of.count(k)}"
        for k, w in (
            ("proposed", "Proposed"),
            ("unresolved", "Unresolved"),
            ("confirmed", "Confirmed by the expert"),
            ("rejected", "Rejected"),
        )
    )
    return r.same(n, f"Account links {said}")


# capitals that stand alone in a claim, and those that are nobody's name: agencies, companies'
# endings, zones, file formats and phone terms
_CAPITALS = re.compile(r"\b[A-Z][A-Z'’\-]{2,}(?:(?<=-)\d+)?(?:\s+[A-Z][A-Z'’\-]{2,})*\b")
_NOBODY = frozenset(
    "SMS MMS RCS UTC GMT EST EDT CST PST GPS DEA FBI ATF HSI NYPD USA LLC INC IMEI IMSI ICCID ESN"
    " MEID SIM USB IP PDF CSV URL WIFI NOTE UFED UFDR AXIOM APP IOS VOIP CDR".split()
)


def _name_key(name: str) -> str:
    """A name as its words: letters only, but a "-2" at a word's end stays."""
    found = re.findall(r"[^\W\d_]+(?:-\d+(?![\w-]))?", bare(name).casefold())
    return " ".join(w for w in found if len(w) >= 2)


def nobody_yet(r: PageReader) -> list[str]:
    """Every name the claims use that is no person of the case, the most used first."""
    uses: dict[str, set[str]] = {}
    said: dict[str, str] = {}
    people = {_name_key(p) for p in r.facts.people.values()}
    people |= {p.split()[-1] for p in people if p}

    def use(name: str, claim: str) -> None:
        left = [w for w in name.split() if w.strip("'’-").upper() not in _NOBODY]
        if k := _name_key(" ".join(left)):
            uses.setdefault(k, set()).add(claim)
            said.setdefault(k, " ".join(left).strip(" '’-"))

    for i, c in r.words.claims.items():
        for m in _CAPITALS.finditer(c.text):
            use(m[0], i)
    for i, names in r.words.read_people.items():
        for name in names:
            at = r.words.claims.get(i)
            if at and re.search(rf"(?<!\w){re.escape(bare(name))}(?!\w)", bare(at.text), re.I):
                use(name, i)
    free = [k for k in uses if k not in people]
    return [bare(said[k]) for k in sorted(free, key=lambda k: (-len(uses[k]), said[k].casefold()))]


@rule("identities", "ul.unplaced")
def _all_unplaced(r: PageReader, n: Node) -> object:
    """Each such name has its line, once, in order."""
    there = [r.said(x) for x in n.find("div", "text")]
    r.listed(n, there, nobody_yet(r), "the names no person has yet")
    return GO


@rule("identities", "ul.unplaced>li")
def _unplaced(r: PageReader, n: Node) -> object:
    """A name the claims use for nobody yet, with every claim that uses it."""
    name = next((r.said(x) for x in n.find("div", "text")), "")
    options = "".join(
        f"⟦{i}⟧{p}" for i, p in sorted(r.facts.people.items(), key=lambda x: (x[0], x[1]))
    )
    ids = _using(r, name)
    if not ids or name in {bare(p) for p in r.facts.people.values()}:
        r.fault("wrong text", n, name, "a name the claims use for nobody yet")
    return r.same(
        n,
        f"{name} Add as a person ⟦Person⟧ Choose… {options} Add as another name"
        f" Used in {', '.join(ids)} · no person yet",
    )


@rule("identities", "section.person")
def _one(r: PageReader, n: Node) -> object:
    """A person: the name, how the case has them, the claims that name them and every account
    linked to them."""
    pid = _person(r, n)
    name = r.facts.people.get(pid)
    boxes = r.root.find("section", "person")
    if n is boxes[0]:
        there, want = sorted(_person(r, x) for x in boxes), sorted(r.facts.people)
        if there != want:
            r.fault("wrong text", n, ", ".join(there), f"each person once: {', '.join(want)}")
    if name is None:
        r.fault("wrong text", n, pid, "a person of the case")
        return GO
    owned = [
        r.facts.phones[s["subject_id"]].label
        for s in r.words.stipulations
        if s["person_id"] == pid and s["status"] == "confirmed"
    ]
    kind = (
        f"Phone owner, by stipulation ({', '.join(owned)})"
        if owned
        else f"Named in the document, added by {r.words.added_by.get(pid, '')}"
    )
    ids = _naming(r, name)
    r.hold(
        n,
        [
            ("h2.pname", name),
            ("p.pkind", kind),
            (
                "p.pclaims",
                f"Claims that use this name: {', '.join(ids)}."
                if ids
                else "No claim uses this name as the audit reads it (whole name or surname).",
            ),
        ],
    )
    links = [x for x in r.words.links if x["person_id"] == pid]
    links.sort(key=lambda x: (x["status"] == "rejected", x["id"]))
    r.each(n, n.find("article", "idlink"), [_link(r, name, x) for x in links])
    if owned and not links and "No account beyond this phone's own" not in r.said(n):
        r.fault("missing text", n, "", "that no other account carries the name")
    if not owned and not links:
        r.fault("unread text", n, r.said(n), "a person with no account")
    return GO


def _link(r: PageReader, name: str, x: dict) -> str:
    if x["status"] != "confirmed":
        return "(a link this tracer has no words for)"
    by = str(x["decided_by"]).removeprefix("expert:")
    source = r.facts.account_place[x["account_id"]][0]
    return (
        f"{r.facts.account(x['account_id'])} ⟦linked to⟧→ {name} confirmed Confirmed by the expert"
        f" Account used by person · Seen on {source}. {x['basis']} Confirmed by the expert by"
        f" {by}, {r.stamp(x['decided_at_utc'])}. Why (one sentence; needed to confirm or reject)"
        " ⟦confirmed⟧Confirm⟦rejected⟧Reject⟦unresolved⟧Leave unresolved"
    )


@rule("identities", "option")
def _option(r: PageReader, n: Node) -> object:
    """An account or a person to link: the name beside the id is that id's."""
    r.whole(n)
    if r.said(n) == "Choose…":
        return None
    value = n.attrs.get("value", "")
    if value in r.facts.people:
        return r.same(n, f"⟦{value}⟧{r.facts.people[value]}")
    if value in r.facts.accounts:
        base = r.facts.account(value)
        said = r.said(n).partition("\ufdd3")[2].strip().removeprefix(bare(base)).strip()
        if said and said.removeprefix("· ") not in r.names_of(value):
            return r.fault("wrong text", n, said, f"a name {base} carries in its file")
        return r.same(n, f"⟦{value}⟧{base}{f' {said}' if said else ''}")
    return r.fault("wrong text", n, r.said(n), "an account or a person of the case")


@rule("identities", "details.absent>p")
def _searched(r: PageReader, n: Node) -> object:
    if not r.said(n).startswith("Searched "):
        return GO
    files = "; ".join(
        f"{s.id}, {SEEN.get(s.fidelity, s.fidelity)}"
        for s in sorted(r.facts.sources.values(), key=lambda s: s.id)
        if s.kind != "govdoc"
    )
    return r.same(
        n,
        "Searched saved contacts, account names, one-to-one thread titles, printed senders, user"
        f" names and messages where the user names themselves, on {files}.",
    )
