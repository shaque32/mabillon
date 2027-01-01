"""Every visible word of a page, accounted for.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
The tracer's other checks look for things they know how to read; this one is turned round. It
walks everything a page shows (hover titles, labels and field hints included) and each piece of
text must be one of:

(a) a field of a record: the whole line the case's record gives, compared as one, with its side,
    direction, parties, app, time, length and place, in the order the conversation has;
(b) a fixed sentence of Mabillon's (page_sentences.py), each slot of which is checked;
(c) the document's words, equal to the paragraph or the claim they stand for;
(d) a model's or an examiner's words, equal to the stored label or entry.

Text that is none of these is "unread text", and the run fails. A piece the page should have and
does not is "missing text".
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Callable, Collection
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from eval.fidelity.case_accounts import Accounts
from eval.fidelity.case_exhibits import CaseExhibits
from eval.fidelity.case_facts import MONTHS, Fact, Facts, day_and_clock, utc
from eval.fidelity.case_people import People
from eval.fidelity.case_quotes import CaseQuotes
from eval.fidelity.case_timeline import CaseTimeline
from eval.fidelity.case_words import Assumption, CaseWords, Claim, Item, shown
from eval.fidelity.check_counts import Counts
from eval.fidelity.claim_state import R0, R1, ClaimStates
from eval.fidelity.near_misses import BAR, day_note, texts_in
from eval.fidelity.page_marks import VERSIONS, marks
from eval.fidelity.page_tree import (
    GAP,
    INLINE,
    Q0,
    Q1,
    T0,
    T1,
    VOID,
    Node,
    fold,
    inline_text,
    marked,
    parse,
    plain,
    said_by,
    text_of,
)
from eval.fidelity.phone_zones import PhoneZones
from eval.fidelity.search_counts import Recount

CASE_NAME = re.compile(r"(?:acct|person|dev):", re.I)
_RECORD_ID = re.compile(r"(?:msg|call|att|contact):")


@dataclass(frozen=True)
class Fault:
    kind: str  # "unread text", "wrong text", "missing text"
    where: str
    shown: str
    should: str = ""


def bare(s: str) -> str:
    """A text without the marks around cited words."""
    return fold(marked(s).replace(Q0, "").replace(Q1, ""))


_NEAR = re.compile(rf" ?([{T0}{T1}]) ?")


def _fits(want: str, parts: list[str]) -> bool:
    """Whether a text is these parts, one after another, with or without a space between."""
    at = 0
    for p in parts:
        at += want.startswith(" ", at)
        if not want.startswith(p, at):
            return False
        at += len(p)
    return at == len(want)


# ---- picking elements: "li.msg>div.body" (a child), "article.v-item p.for" (inside), "ul#x"

Step = tuple[str, frozenset[str], bool]


def steps(selector: str) -> list[Step]:
    out: list[Step] = []
    child = False
    for part in re.split(r"(\s+|>)", selector):
        if part == ">":
            child = True
        elif part.strip():
            tag, *cls = part.replace("#", ".#").split(".")
            out.append((tag, frozenset(cls), child))
            child = False
    return out


def names(n: Node) -> set[str]:
    """What a selector may call an element: its classes, and its id with a "#"."""
    return {*n.classes, f"#{n.attrs.get('id', '')}"}


def fits(n: Node | None, way: list[Step]) -> bool:
    """Whether an element is what a selector picks."""
    child = True
    for tag, cls, next_child in reversed(way):
        while n is not None and not ((not tag or n.tag == tag) and cls <= names(n)):
            if child:
                return False
            n = n.parent
        if n is None:
            return False
        n, child = n.parent, next_child
    return True


def within(n: Node | None, way: list[Step]) -> bool:
    """Whether an element is, or is inside, what a selector picks."""
    while n is not None and not fits(n, way):
        n = n.parent
    return n is not None


GO = object()  # a rule's answer: read on inside
Rule = Callable[["PageReader", Node], object]
RULES: dict[str, list[tuple[list[Step], Rule]]] = {}
# the first rule that fits a part of a page reads it, so the rules of these modules come first, in
# this order, whichever of them was imported first
FIRST = ("read_leads", "read_selection", "read_timeline", "read_decided", "page_floor", "read_case")


def rule(kinds: str, selector: str) -> Callable[[Rule], Rule]:
    def add(f: Rule) -> Rule:
        for k in kinds.split():
            for s in selector.split(", "):
                RULES.setdefault(k, []).append((steps(s), f))
        return f

    return add


def _place(entry: tuple[list[Step], Rule]) -> tuple[int, str]:
    name = entry[1].__module__.rpartition(".")[2]
    return (FIRST.index(name), "") if name in FIRST else (len(FIRST), name)


def everyone(facts: Facts, ids: Collection[str]) -> str:
    """Everyone in one of the import's lists for a record. Its words for someone it could not read
    are no account."""
    unread = "someone who could not be read from it"
    read = [*map(facts.party, sorted(set(ids) - {unread}))]
    return ", ".join([*read, *([f"and {unread}"] if unread in ids else [])])


class PageReader:
    def __init__(self, facts: Facts, words: CaseWords) -> None:
        self.facts, self.words = facts, words
        # these fill RULES and need this module first
        from eval.fidelity import (
            page_floor,
            page_sentences,
            read_case,
            read_claim,
            read_claim_words,
            read_claims,
            read_decided,
            read_front,
            read_gaps,
            read_leads,
            read_overview,
            read_people,
            read_quoted,
            read_record,
            read_report,
            read_search,
            read_selection,
            read_timeline,
        )

        for rules in RULES.values():
            rules.sort(key=_place)
        self.sentences, self.unsaid = page_sentences.SENTENCES, page_floor.unsaid
        self.oversaid = page_floor.oversaid
        self.pages = (
            read_case,
            read_claim,
            read_claim_words,
            read_claims,
            read_decided,
            read_front,
            read_gaps,
            read_leads,
            read_overview,
            read_people,
            read_quoted,
            read_record,
            read_report,
            read_search,
            read_selection,
            read_timeline,
        )
        self._names: dict[str, set[str]] = {}
        self.states = ClaimStates(facts, words)
        self.people = People(facts, words)
        self.recount = Recount(facts, self.people)
        # the searches of the claim search whose number was counted again, and those whose number
        # only the log vouches for
        self.counted: set[str] = set()
        self.by_log: set[str] = set()
        self.refused: set[str] = set()  # claims whose answer a later version's checks refuse
        self.record: object = None  # what a record's own page is about (read_record.py)
        self.zones = PhoneZones(facts, words)
        self.report_version, self.leads_version = VERSIONS
        self.sheets: dict[str, str] = {}  # the style sheet of the app's pages and of the report
        self._quotes: CaseQuotes | None = None
        self._accounts: Accounts | None = None
        self._timeline: CaseTimeline | None = None
        self.kind = self.page = ""
        self.claim: Claim | None = None
        # each claim's leads as its own page gives them, and as the report does
        self.leads: dict[str, dict[str, list[str]]] = {"claim": {}, "report": {}}
        self.report_read = False
        self.services_told = True
        self.claim_words = 0  # the lists of a claim's own words on the page being read
        self.out: list[Fault] = []
        self.done: set[int] = set()
        self.shells: dict[int, Node] = {}  # the boxes read part by part

    def read(self, kind: str, name: str, page: str, claim: str | None = None) -> list[Fault]:
        self.kind, self.page, self.out, self.done = kind, name, [], set()
        self.exact: list[str] = []  # the lines of the page held whole to what the case gives
        self.heard: Counter[int] = Counter()  # how often the page says each fixed sentence
        self.fired: Counter[str] = Counter()  # how many elements each rule read
        self.claim = self.words.claims.get(claim or "")
        self.claim_words, self.record, self.shells = 0, None, {}
        if kind == "report":
            self.leads["report"], self.report_read = {}, True
        elif kind == "claim":
            self.leads["claim"][claim or ""] = []
        self.root = parse(page)
        self.log_length = len(self.words.log)
        said = bare(text_of(self.root)) if kind == "report" else ""
        # since #364 it says of a message's service what the record's own line may add; one report
        # is worded all in the old way or all in the new
        self.services_told = "own line says which service" in said or "SMS, MMS or RCS" in said
        self.rules = [*RULES.get(kind, ()), *RULES.get("any", ())]
        self.walk(self.root)
        for n in self.shells.values():
            self.left(n)
        self.links()
        self.one_name_each()
        marks(self, page)
        self.out += [Fault("missing text", "the page", "", x) for x in self.unsaid(self)]
        self.out += [
            Fault("wrong text", "the page", x, "nothing here") for x in self.oversaid(self)
        ]
        return self.out

    def one_name_each(self) -> None:
        """Two phone files called the same can't be told apart where a page names one."""
        named = Counter(s.file for s in self.facts.sources.values() if s.kind != "govdoc")
        said = text_of(self.root) if max(named.values(), default=0) > 1 else ""
        for name, n in named.items():
            if n > 1 and name in said:
                self.out.append(
                    Fault("wrong text", "the page", name, f"one of {n} files so called")
                )

    def links(self) -> None:
        """A link that names what it opens opens that: a record by its title, a claim by its
        words."""
        for a in self.root.find("a"):
            said, ids = bare(inline_text(a)) if not a.holds_block else "", self.opens(a)
            name = a.attrs.get("title", "")
            if not _RECORD_ID.match(name):
                name = said if said in self.words.claims else ""
            items = [x.record for i in ids if (x := self.words.items.get(i)) is not None]
            if name and ids and [name] not in (ids, items):
                self.fault("wrong text", a, f"{name}, a link to {', '.join(ids)}", name)

    @property
    def accounts(self) -> Accounts:
        """The names on the case's accounts and what each file holds of them: read once."""
        if self._accounts is None:
            self._accounts = Accounts(self)
        return self._accounts

    @property
    def quotes(self) -> CaseQuotes:
        """What the document quotes, found again: worked out once, when a page needs it."""
        if self._quotes is None:
            counts = Counts(self.facts.path, self.facts.zone_names)
            self._quotes = CaseQuotes(self.facts, self.words, counts)
        return self._quotes

    @property
    def exhibits(self) -> CaseExhibits:
        """The exhibits pasted into the case, counted again."""
        return self.quotes.pasted

    @property
    def timeline(self) -> CaseTimeline:
        """Each stated time beside its records, worked out again."""
        if self._timeline is None:
            self._timeline = CaseTimeline(
                self.facts,
                self.words,
                self.quotes.counts,
                self.words.settings["tolerance_min"],
                self.zones,
            )
        return self._timeline

    def unanswered(self, c: Claim) -> list[str]:
        """The records the audit's log says the AI gave no usable answer about for this claim."""
        return [str(x) for x in self.words.logged.get(c.id, {}).get("no_answer") or ()]

    @property
    def hours(self) -> int:
        """The shortest quiet stretch the case lists."""
        return self.words.settings["gap_hours"]

    @staticmethod
    def said_plain(text: str) -> str:
        """A text without its hover titles."""
        return re.sub(r"⟦[^⟧]*⟧", "", text)

    def phones_note(self, recs: list[Fact]) -> str:
        """How to read the times of the Timeline's or the Gaps page's rows."""
        timed = [f for f in recs if f.utc is not None]
        zoned = [f for f in timed if self.facts.zone(f) is not None]
        if not timed:
            return ""
        if not zoned:
            return "Times are UTC: the phone's time zone is unknown."
        phones = [s for s in dict.fromkeys(f.source for f in recs) if self.facts.zone_names.get(s)]
        names = sorted({self.facts.zone_names[s] for s in phones})
        said = (
            names[0]
            if len(names) == 1
            else "; ".join(f"{self.timeline.phone(s)}: {self.facts.zone_names[s]}" for s in phones)
        )
        out = (
            f"Times are the phone's local time ({said}), derived from UTC and the phone's time zone"
        )
        if len(zoned) < len(timed):
            out += ", except those marked phone zone unknown, which are UTC"
        return out + "."

    # ---- findings

    def fault(self, kind: str, n: Node, shown_: str, should: str = "") -> None:
        self.out.append(
            Fault(kind, ">".join(n.path().split(">")[-3:]), plain(shown_), plain(should))
        )

    def named(self, title: str, inner: str) -> str | None:
        """What a case id shown by name stands for: the id, when the name is that id's."""
        said = bare(inner)
        if CASE_NAME.match(title) and not said.startswith("Stipulated: "):  # says who, by rule
            if self.facts.name(title) != said:
                self.out.append(
                    Fault("wrong text", "a name", said, f"{self.facts.name(title)} ({title})")
                )
            return title
        if _RECORD_ID.match(title):
            f = self.facts.recs.get(title)
            rest = re.sub(r" \(\d+\)$", "", said)  # alike and untimed: numbered
            if f is None or rest not in self.facts.links(f):
                self.out.append(
                    Fault(
                        "wrong text",
                        "a record's link",
                        said,
                        f"{title}: {f and self.facts.link(f, True)}",
                    )
                )
            timed = "@" if f is not None and rest != bare(self.facts.link(f, False)) else ""
            return f"{R0}{title}{timed}{said[len(rest) :].strip()}{R1}"
        return None

    @staticmethod
    def raw(n: Node) -> str:
        """All an element says as printed, a name as a name."""
        return bare(text_of(n))

    def said(self, n: Node) -> str:
        """All an element says, ids for names, without the cited marks."""
        return bare(text_of(n, self.named))

    def same(self, n: Node, should: str) -> None:
        """The element says exactly this; only between two blocks, or beside a title, may a
        space be there or not."""
        self.whole(n)
        got, want = bare(text_of(n, self.named, GAP)), _NEAR.sub(r"\1", bare(should))
        parts = [p.strip() for p in _NEAR.sub(r"\1", got).split(GAP)]
        if not _fits(want, [p for p in parts if p]):
            self.fault("wrong text", n, fold(got.replace(GAP, " ")), bare(should))
        elif want:
            self.exact.append(want)

    def hold(self, box: Node, parts: list[tuple[str, str | None]]) -> object:
        """The box holds these parts, in this order and no others of their kind; what else it
        holds is read on."""
        want: dict[str, list[str]] = {}
        for sel, text in parts:
            want.setdefault(sel, [])
            if text is not None:
                want[sel].append(text)
        for sel, texts in want.items():
            way = steps(sel)
            found = [n for n in box.all() if fits(n, way)]
            for n, text in zip(found, texts, strict=False):
                self.same(n, text)
            for n in found[len(texts) :]:
                self.same(n, "")
            for text in texts[len(found) :]:
                self.fault("missing text", box, "", f"{sel}: {bare(text)}")
        return GO

    # ---- the walk

    def whole(self, n: Node) -> None:
        """All an element says is read: the caller compared the whole of it."""
        self.done.add(id(n))
        self.shells.pop(id(n), None)

    def shell(self, n: Node, own: str = "") -> None:
        """A box whose parts the caller reads one by one: beside them it says only what the caller
        names, with no other word loose in it and no label a screen reader says of it."""
        self.whole(n)
        self.shells[id(n)] = n
        said = bare(" ".join([said_by(n), *(k for k in n.kids if isinstance(k, str))]))
        if said != own:
            self.fault("wrong text" if own else "unread text", n, said, own)

    def left(self, n: Node) -> None:
        """What stands in a box beside the parts its caller read."""
        for k in n.kids:
            if not isinstance(k, Node) or id(k) in self.done:
                continue
            if own := bare(" ".join([said_by(k), *(x for x in k.kids if isinstance(x, str))])):
                self.fault("unread text", k, own)
            self.left(k)

    def rest(self, n: Node) -> None:
        """What an element says beside the parts already compared whole: a rule reads the cells of
        a table or the lines of a list, and any other word there is still a word of the page."""
        if id(n) not in self.done:
            self.walk(n, ruled=False)
            self.whole(n)

    def rule_for(self, n: Node) -> Rule | None:
        return next((f for way, f in self.rules if fits(n, way)), None)

    def walk(self, n: Node, ruled: bool = True) -> None:
        """Every word of an element: by the rule for it, else as a sentence of Mabillon's. ruled:
        whether rules read what is inside, or did already."""
        run: list[str] = []

        def flush() -> None:
            text = bare("".join(run))
            run.clear()
            if text:
                self.account(n, text)

        if n.tag in ("script", "style", "meta", "link"):
            return
        run.append(said_by(n))
        for k in n.kids:
            if isinstance(k, str):
                run.append(k)
                continue
            if id(k) in self.done:
                flush()
                continue
            f = self.rule_for(k) if ruled else None
            if f is not None:
                flush()
                self.fired[f.__name__] += 1
                if f(self, k) is not GO:
                    self.rest(k)
                    continue
                if id(k) in self.done:
                    continue
                self.walk(k)
            elif k.tag in INLINE and not k.holds_block:
                if any(id(x) in self.done for x in k.all()):
                    flush()
                    self.walk(k, ruled)
                else:
                    run.append(inline_text(k, self.named))
            elif k.tag in VOID:
                flush()
                if said_by(k):
                    self.account(k, bare(said_by(k)))
            else:
                flush()
                self.walk(k, ruled)
        flush()

    def account(self, n: Node, text: str) -> None:
        for i, (kinds, way, pat, checks) in enumerate(self.sentences):
            if (kinds and self.kind not in kinds) or (way and not within(n, way)):
                continue
            m = pat.fullmatch(text)
            if m is not None and all(c(self, n, v) for c, v in checks(m)):
                self.heard[i] += 1
                return
        self.fault("unread text", n, text)

    # ---- what a page is about

    @staticmethod
    def query(a: Node) -> dict[str, list[str]]:
        """What a link asks for."""
        return parse_qs(urlsplit(a.attrs.get("href", "")).query)

    def opens(self, a: Node) -> list[str]:
        """The case ids a link opens."""
        return self.query(a).get("id", [])

    def claim_at(self, n: Node) -> Claim | None:
        """The claim an element is about."""
        box = n if self.kind != "report" or n.is_a("div", "claim") else n.up("div", "claim")
        if self.kind == "report":
            return self.words.claims.get(box.attrs.get("id", "")) if box is not None else None
        return self.claim

    def names_of(self, account: str) -> set[str]:
        """Every name the files put on an account: its own, a saved contact's, a one-to-one
        thread's title."""
        if account not in self._names:
            db, (app, ident, _, _) = self.facts.db, self.facts.accounts[account]
            same = {k for k, v in self.facts.accounts.items() if v[:2] == (app, ident)}
            out = {self.facts.accounts[k][2] for k in same} | {ident}
            out |= {
                n for (n,) in db.execute("SELECT name FROM contacts WHERE identifier=?", (ident,))
            }
            for k in same:
                out |= {
                    t
                    for (t,) in db.execute(
                        "SELECT DISTINCT t.title FROM threads t JOIN messages m ON m.thread_id=t.id"
                        " LEFT JOIN message_recipients r ON r.message_id=m.id"
                        " WHERE m.sender_account_id=? OR r.account_id=?",
                        (k, k),
                    )
                }
            self._names[account] = {bare(x) for x in out if x}
        return self._names[account]

    def file_of(self, source: str) -> str:
        return self.facts.sources[source].file if source in self.facts.sources else source

    def each(self, box: Node, found: list[Node], want: list[str]) -> None:
        """These elements say these texts, one for one."""
        for n, text in zip(found, want, strict=False):
            self.same(n, text)
        for n in found[len(want) :]:
            self.same(n, "")
        for text in want[len(found) :]:
            self.fault("missing text", box, "", bare(text))

    def listed(self, box: Node, there: list[str], want: list[str], what: str) -> None:
        """A list holds exactly these lines, each once, in this order."""
        want = [bare(x) for x in want]
        if there != want:
            for x in want:
                if x not in there:
                    self.fault("missing text", box, "", f"{what}: {x}")
            self.fault("wrong text", box, " | ".join(there), " | ".join(want))
        else:
            self.exact += want

    def cells(self, box: Node, rows: list[Node], want: list[list[str]]) -> None:
        """A table's rows, cell by cell."""
        for row, cells in zip(rows, want, strict=False):
            self.shell(row)
            self.each(row, [x for x in row.kids if isinstance(x, Node)], cells)
        for row in rows[len(want) :]:
            self.same(row, "")
        for cells in want[len(rows) :]:
            self.fault("missing text", box, "", bare(" | ".join(cells)))

    def cover(self, c: Claim, a: Assumption) -> str:
        """The "Covered" cell of an assumption."""
        got = c.verdict.coverage.get(a.id) if c.verdict is not None else None
        return "not computed" if got is None else f"yes, at {got[1] or '?'}" if got[0] else "no"

    def table_of(self, n: Node, all_: list[Fact], rows: list[Fact]) -> None:
        """A table of records in reading words: a date said once a run, the time, the sender,
        the words and the place, each row whole."""
        said, titles = self.table_words(all_, rows)
        heads = n.find("th")
        self.each(n, heads, titles)
        lines = [x for x in n.find("tr") if x.one("td")]
        self.cells(n, lines, said)
        for row, f in zip(lines, rows, strict=False):
            for i in (i for a in row.find("a") for i in self.opens(a)):
                if i != f.id:
                    self.fault("wrong text", row, i, f"a link that opens {f.id}")

    def table_words(self, all_: list[Fact], rows: list[Fact]) -> tuple[list[list[str]], list[str]]:
        only = all(f.kind == "message" for f in rows)
        files = {f.source for f in all_}
        apps = {f.app for f in all_ if f.kind == "message"}
        app = next(iter(apps)) if len(apps) == 1 else None
        split = len({f.thread for f in all_ if f.kind == "message"}) > 1
        timed = any(f.kind != "contact" for f in rows)
        named = any(f.kind == "message" for f in rows)
        zoned = [self.facts.zone(f) for f in rows if f.utc is not None]
        clock = "Phone's local time" if any(zoned) else "Time (UTC)" if zoned else "Time"
        titles = (["Date", clock] if timed else []) + (["From"] if named else [])
        titles += ["Message" if only and rows else "Record", "Place in the file"]
        out, last = [], ""
        for f in rows:
            cells = []
            if timed:
                day, hour = day_and_clock(self.facts.when(f)) if f.utc is not None else ("", "")
                if day:
                    cells += ["" if day == last else day, f"⟦{self.facts.local(f)}⟧{hour}"]
                else:
                    bare_ = f.kind == "contact" or not f.raw
                    cells.append("no date" if bare_ else "date not read")
                    cells.append("" if f.kind == "contact" else self.facts.local(f))
                last = day
            if named:
                cells.append(self.sender_cell(f, app) if f.kind == "message" else "")
            what = f.words
            if split and f.kind == "message":
                what += f" in thread {f.title}"
            if f.carrier is not None and (f.utc is not None or f.raw):
                what += " The time is that of the message it is attached to."
            cells.append(what)
            place = f.locator if len(files) == 1 else f"{self.file_of(f.source)}, at {f.locator}"
            opens = "⟦Open this message in its conversation⟧" if f.kind == "message" else ""
            cells.append(opens + place)
            out.append(cells)
        return out, titles

    def sender_cell(self, f: Fact, app: str | None) -> str:
        who, own = self.facts.sender_words(f, app)
        way = f.direction
        if own:
            who += " (this phone)"
        if self.facts.follows(f):
            return who
        return f"{who} · {way if way in ('incoming', 'outgoing') else f'direction {way}'}"

    def paragraph_names(self, paragraph: str) -> tuple[object, ...]:
        """What a line may call a paragraph after its "¶": its label or its number."""
        p = self.words.paragraphs[paragraph]
        return (p.label, p.number)

    def time_notes(self) -> set[str]:
        """The note on how to read a page's times, for all or some of the case's phones."""
        zones = sorted({z for z in self.facts.zone_names.values() if z})
        return {
            f"Times are the phone's local time ({z}), derived from UTC and the phone's time zone."
            for z in zones
        }

    def times_note(self, recs: list[Fact]) -> str:
        """How to read the times of these records."""
        timed = [f for f in recs if f.utc is not None]
        zones = {
            f.phone or f.source: self.facts.zone_names.get(f.source)
            for f in recs
            if f.kind != "contact"
        }
        if not timed:
            return ""
        zoned = [f for f in timed if self.facts.zone(f) is not None]
        if not zoned:
            return "Times are UTC: the phone's time zone is unknown."
        names = sorted({z for z in zones.values() if z})
        said = (
            names[0]
            if len(names) == 1
            else "; ".join(
                f"{self.facts.phones[d].label}, in {self.file_of(self.facts.phones[d].source)}: {z}"
                for d, z in sorted(zones.items())
                if z
            )
        )
        out = (
            f"Times are the phone's local time ({said}), derived from UTC and the phone's time zone"
        )
        if len(zoned) < len(timed):
            out += ", except those marked device zone unknown, which are UTC"
        return out + "."

    def item_of(self, n: Node) -> Item | None:
        box = n if n.is_a("article", "v-item") else n.up("article", "v-item")
        return self.words.items.get(box.attrs.get("id", "")) if box is not None else None

    def place_of(self, paragraph: str) -> str:
        """Where a paragraph is: "page 3, paragraph 46"."""
        p = self.words.paragraphs[paragraph]
        return f"page {p.page}, paragraph {p.label or p.number}"

    def assumption_of(self, li: Node | None) -> Assumption | None:
        """The assumption a line is for; two with the same words each have their own line."""
        head = li.one("div", "ttl") if li is not None else None
        if self.claim is None or li is None or head is None or li.parent is None:
            return None
        text = self.said(head)
        lines = [x for x in li.parent.kids if isinstance(x, Node) and x.one("div", "ttl")]
        same = [x for x in lines if self.said(x.find("div", "ttl")[0]) == text]
        alike = [a for a in self.claim.assumptions if bare(shown(a.text)) == text]
        i = same.index(li)
        return alike[i] if i < len(alike) else None

    def assumption_said(self, c: Claim, text: str) -> Assumption | None:
        return next((a for a in c.assumptions if bare(shown(a.text)) == text), None)

    def position(self, card: Node, k: int, of: int) -> None:
        """A card, the button that shows it and the line it is judged for name the same place."""
        if card.attrs.get("aria-label") != f"Item {k} of {of}":
            self.fault("wrong text", card, card.attrs.get("aria-label", ""), f"Item {k} of {of}")
        kids = [x for x in card.parent.kids if isinstance(x, Node)] if card.parent else []
        i = kids.index(card)
        shows = kids[i - 1].attrs.get("aria-label", "") if i else ""
        if shows != f"Show item {k} of {of}":
            self.fault("wrong text", card, shows, f"Show item {k} of {of}")

    # ---- the case's files and times

    @staticmethod
    def stamp(at: str) -> str:
        """A time Mabillon itself stored, in reading words with the stored value as its title."""
        t = utc(at)
        if t is None:
            return at
        half = "AM" if t.hour < 12 else "PM"
        return (
            f"⟦{at}⟧{MONTHS[t.month - 1]} {t.day}, {t.year},"
            f" {t.hour % 12 or 12}:{t:%M:%S} {half} UTC"
        )

    def holdings(self) -> set[str]:
        """What each file of the case is: "a13.ufdr: Pixel 3, Android 13 (ufdr, ...)"."""
        return {bare(x) for x in self.held_files(whole=True)}

    def held_files(self, whole: bool = False) -> list[str]:
        """Each phone file of the case in one line; whole: the document's file too."""
        out = []
        for s in sorted(self.facts.sources.values(), key=lambda s: s.id):
            if s.kind == "govdoc" and not whole:
                continue
            p = self.facts.phone_of.get(s.id)
            what = "" if p is None else ", ".join(x for x in (p.model or p.label, p.os) if x)
            sha = f"SHA-256 {s.sha[:12]}\u2026"
            how = (
                f"({s.kind}, {sha})"
                if s.kind == "govdoc"
                else f"({s.kind}, {s.fidelity.replace('_', ' ')},"
                f" {s.extraction.replace('_', ' ')} extraction, {sha})"
            )
            out.append(f"{s.file}: {what} {how}" if what else f"{s.file} {how}")
        return out

    def notices(self) -> set[str]:
        """What the import said of each file's format, naming the version the file states."""
        out = set()
        for d in self.words.notices:
            s = self.facts.sources.get(d["source_id"])
            if s is not None and str(d.get("stated_version")) in d["notice"]:
                out.add(bare(f"{d['notice']} File {s.file}."))
        return out

    # ---- a record's lines, as this page kind prints them

    def account_words(self, f: Fact) -> str:
        """A sender around a record: the app and the identifier, always."""
        return f"{f.sender_app} {f.ident}" if f.ident else "unknown sender"

    def recipients(self, f: Fact) -> str:
        if f.kind != "message" or f.direction != "outgoing":
            return ""
        return ", ".join(sorted({self.with_own(a) for a in f.to}))

    def with_own(self, aid: str) -> str:
        app, ident, _name, own = self.facts.accounts[aid]
        return f"{app} {ident}" + (" (this phone)" if own else "")

    def turns(self, lines: list[Fact]) -> list[tuple[Fact, str]]:
        """Each line with its recipients, left out when the one account seen answering here is
        the one it goes to."""
        others = {
            self.account_words(f) + (" (this phone)" if f.own else "")
            for f in lines
            if f.direction != "outgoing"
        }
        return [(f, "" if others == {self.recipients(f)} else self.recipients(f)) for f in lines]

    def body(self, f: Fact) -> str:
        return f"[call] {f.words}" if f.kind == "call" else f.words

    def bubble(self, f: Fact, to: str, target: Fact, is_msg: bool) -> str:
        """One message of the evidence viewer, whole: side, sender, recipients, direction,
        words and time."""
        pinned = f is target
        app = target.app if target.kind == "message" and is_msg else ""
        if pinned and is_msg:
            who, own = self.facts.sender_words(f, f.app)
            if f.name and f.ident:
                who += f" (account name {f.name}{', this phone' if own else ''})"
                own = False
        else:
            who, own = self.account_words(f), f.own
            if app and who.startswith(app + " "):
                who = who[len(app) + 1 :]
        way = {"outgoing": "Sent", "incoming": "Received"}.get(
            f.direction, f"direction {f.direction}"
        )
        return fold(
            f"⟦{f.direction}⟧{'This record' if pinned else ''}{who}{f' to {to}' if to else ''}"
            f"{'this phone' if own else ''}{way} {self.body(f)} {self.facts.stamp(f)}"
        )

    def assumption_text(self, aid: str) -> str:
        return shown(self.words.assumptions[aid].text)

    def day_note(self, it: Item) -> str:
        """What stands beside a record from another day than an approximate date writes."""
        window = self.words.assumptions[it.assumption].params.get("window")
        return self.day_note_of(window, self.facts.recs[it.record])

    @staticmethod
    def day_note_of(window: dict | None, f: Fact) -> str:
        return day_note(window, f.utc) or ""

    def beside(self, it: Item) -> str:
        """What stands beside a cited record: that it holds two texts, that it is a group call,
        what it writes twice with none stored, that it is not shown as sent or may have more
        receivers, and that it is from another day than an approximate date writes."""
        f = self.facts.recs[it.record]
        two = self.two_texts(f)
        twice = (two, self.group_call(f), self.no_side(f), self.lengths(f))
        lines = (*twice, self.unsent(f), self.more_to(f), self.day_note(it))
        return " ".join(x for x in lines if x)

    def no_side(self, f: Fact) -> str:
        """Everyone a record names that is stored with no side, as the import lists them."""
        ids = self.facts.no_side.get(f.id)
        if not ids:
            return ""
        return (
            "This record writes who is on it, or which way it went, more than once, and which side"
            " each is on could not be read from it, so it is stored with no direction and no one on"
            f" either side. Those read on it, in no order: {everyone(self.facts, ids)}."
        )

    def lengths(self, f: Fact) -> str:
        """Both lengths of a call that stores none for that."""
        said = self.facts.lengths.get(f.id)
        if not said:
            return ""
        return f"This call writes two different lengths, and none is stored: {', '.join(said)}."

    def unsent(self, f: Fact) -> str:
        """That the file does not show a message as sent, with what its columns say."""
        said = self.facts.not_sent.get(f.id)
        if said is None:
            return ""
        end = " No sender and no direction is stored for it."
        if not said:
            return "The file does not say whether this message was sent or is a draft." + end
        each = [
            f"its {column} "
            + ("is empty" if v == "" else f'is "{v}"' if v else "is not one Mabillon reads as sent")
            for column, v in said
        ]
        return f"The file does not show this message as sent: {' and '.join(each)}.{end}"

    def more_to(self, f: Fact) -> str:
        """That a message may have gone to more people than it names."""
        if f.id not in self.facts.more_to:
            return ""
        return (
            "LEAPP may leave out some of the people an MMS went to, so this one may have gone to"
            " more people than it names."
        )

    def group_call(self, f: Fact) -> str:
        """Everyone a call names, where the import lists it as naming several on a side."""
        sides = self.facts.several.get(f.id)
        if not sides:
            return ""
        return (
            "This call names, or may name, more than one caller or callee, and only the first of"
            " each is shown as its caller and callee. The callers and callees read on it, in no"
            f" order: {everyone(self.facts, {a for side in sides.values() for a in side})}."
        )

    @staticmethod
    def two_texts(f: Fact, quoted: bool = True) -> str:
        """What stands beside a message whose record holds two texts; "" beside any other. quoted:
        the page quotes words from it."""
        if f.kind != "message" or len(texts_in(f.words)) < 2:
            return ""
        words = ", and the words quoted may be in only one of them" if quoted else ""
        return (
            f"This record holds two different texts, apart by a line with {BAR}{words}. Which one"
            " was sent is not known: open the record in the tool that made the export."
        )

    def label_note(self, it: Item) -> str:
        """Which model labeled an item, and its words."""
        run = self.words.runs.get(it.run or "")
        if run is None:
            return "Labeled without a model."
        where = "cloud" if str(run[3]).startswith("api:") else "local"
        return f"Labeled by {run[2]} ({where}). Model rationale (inferred): {it.rationale}"

    def withheld(self, it: Item) -> str | None:
        """The notice that stands for a model's words that use one Mabillon never prints."""
        word = self.states.withheld(it)
        if word is None:
            return None
        sha = hashlib.sha256(it.rationale.encode()).hexdigest()
        return (
            "Rationale withheld; needs expert review. The model's rationale uses the word"
            f" {word}, which Mabillon does not print, so it is not shown. Read the record"
            " and the quote yourself. The stance, the quote and its check are as stored, and no"
            f" verdict rule reads a rationale. Rationale SHA-256 {sha}. "
            + (
                f"Acknowledged by {told[0]} (audit log entry {told[1]})."
                if (told := self.words.history.read.get(it.id))
                else "Not yet acknowledged by the expert. Acknowledge the withheld rationale"
                " Recorded in the audit log with this item, the word and the rationale's SHA-256."
                " Needed before you confirm or override the claim's verdict."
            )
        )

    def verb(self, it: Item) -> str:
        """What accepting an item does: a contradiction on a core part is confirmed, while the
        verdict is open."""
        c = self.words.claim_of[it.assumption]
        finalizes = it.asks and self.states.open(c) and self.states.confirms(it)
        return "Confirm contradiction" if finalizes else "Accept"

    def exported_fold(self, it: Item, f: Fact) -> str:
        more = self.carrier_note(f)
        return (
            f"As exported: {self.facts.exported(f)}{more} From {self.facts.place(f)}"
            f" {f.source} {f.locator} · {f.id}"
        )

    def carrier_note(self, f: Fact) -> str:
        if f.carrier is None:
            return ""
        m = self.facts.recs[f.carrier]
        lead = (
            "The time is that of the message it is attached to. That message, as exported:"
            if f.utc is not None or f.raw
            else "The message it is attached to, as exported:"
        )
        return f" {lead} {self.facts.exported(m)} · {m.id}"

    def messages(self, box: Node, lines: list[Fact], target: Fact, is_msg: bool) -> None:
        """The messages drawn around a record: those next to it, in order, each whole."""
        found = box.find("li", "msg")
        want = [self.bubble(f, to, target, is_msg) for f, to in self.turns(lines)]
        for li, f in zip(found, lines, strict=False):
            self.sides(li, f, target)
        for li, text in zip(found, want, strict=False):
            self.same(li, text)
        for li in found[len(want) :]:
            self.same(li, "")
        for text in want[len(found) :]:
            self.fault("missing text", box, "", text)

    def sides(self, n: Node, f: Fact, target: Fact | None) -> None:
        """A bubble stands on its message's side and is marked as the record only if it is."""
        if ("out" in n.classes) != (f.direction == "outgoing"):
            self.fault(
                "wrong text", n, f"drawn {'right' if 'out' in n.classes else 'left'}", f.direction
            )
        if target is not None and ("target" in n.classes) != (f is target):
            self.fault("wrong text", n, "marked as the record", f.id)
