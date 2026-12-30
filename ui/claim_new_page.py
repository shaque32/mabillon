"""Add a claim (/claim/new): a statement the government's document makes that is not on the claims
list yet.

Step 1 is the whole document in its own order, each paragraph with the claims already taken from
it. Step 2 is one paragraph with its form beside it. Nothing is recorded here: ui/app.py
(_add_claim) adds the claim once stops() finds nothing in its way. A claim that was refused comes
back through the same stops(), so a field never gives another reason than the one that refused it.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from itertools import groupby

from core import pipeline
from core.audit.invariants import FORBIDDEN_WORDS
from core.casework import jobs
from core.claims import guard
from core.claims.propose import PROPOSE_ACTION
from core.contracts import Claim, ClaimStatus, ClaimType
from core.ingest.govdoc import WholeParagraph, page_break_note, whole_paragraphs
from core.report.fmt import e, q, said, typed, value
from core.report.restore import highlighted
from core.review.status import ClaimState, claim_name, claim_sort_key, claim_state
from ui import parts as k
from ui import standing as S
from ui.icons import icon
from ui.pages import Page, _pill, link, short_label

TITLE = "Add a claim"
PURPOSE = "Add a statement the government's document makes that is not on the claims list yet."
FIND_MAX = 100  # characters kept of what is typed in Find
NAMED = 6  # as many new claims as the line under the bar names; more are only counted
OFFERED = 4  # and as many details of a paragraph as one sentence repeats,
OFFERED_LONG = 120  # when together they are no longer than this

# The eight kinds of claim, in the words of the signed definitions (core/audit/prompts/claims.md)
# and in two groups: what the phone's records alone can settle, and what they cannot
# (core/claims/safe_type.py). The app has no way to change a claim's kind, so the form chooses none
# for the examiner.
KINDS: tuple[tuple[str, str, tuple[tuple[ClaimType, str], ...]], ...] = (
    (
        "Nothing more than the phone records show",
        "",
        (
            (ClaimType.COMMUNICATION, "Who wrote to or called whom, and what was said"),
            (ClaimType.TIMING, "When a message, call or record was made, or the time between two"),
            (ClaimType.COUNT, "How many messages, calls or contacts"),
        ),
    ),
    (
        "More than the records show",
        "If two fit, choose one of these.",
        (
            (
                ClaimType.IDENTITY,
                "Who uses or owns an account, number or phone, or the name it is saved under",
            ),
            (ClaimType.CONTENT_MEANING, "What a message meant, or what a picture shows"),
            (ClaimType.ROLE, "Who directed, ran, supplied or worked for whom"),
            (
                ClaimType.EVENT,
                "Something off the phone: a meeting, a theft, a seizure, where a phone was",
            ),
            (ClaimType.ABSENCE, "Something was not found or did not happen"),
        ),
    ),
)

HOW_TO_WRITE = (
    "<section><h2>How to write a claim the audit can check</h2><ul>"
    "<li>One thing per claim. If a sentence says two, add two claims.</li>"
    "<li>Put all it says about one message or call in the same claim: who, when, which app, the "
    "words.</li>"
    "<li>Leave out conclusions, such as probable cause. Add the messages or calls they rest on."
    "</li></ul></section>"
)


def _capital(words: str) -> str:
    return words[:1].upper() + words[1:]


# ---------------------------------------------------------------- what the page reads


@dataclass(frozen=True)
class Entry:
    """One paragraph of a document, read whole, with every claim ever taken from it."""

    n: int  # its place among all the paragraphs, from 1
    whole: WholeParagraph
    title: str  # its document's title, "" when it has none
    foot: bool  # a note at the foot of its page: the importer puts those after the body
    scans: tuple[int, ...]  # those of its pages that were read by OCR
    claims: tuple[tuple[str, Claim], ...]  # each with the name it goes by, "C05" or "¶6.2"

    @property
    def id(self) -> str:
        return self.whole.first.id

    @property
    def anchor(self) -> str:
        return f"p{self.n}"

    @property
    def name(self) -> str:
        """ "paragraph 9", or "unnumbered text 1" when the document prints no number."""
        p = self.whole.first
        return f"paragraph {p.label}" if p.label else f"unnumbered text {p.para_no}"

    @property
    def where(self) -> str:
        """ "page 2, paragraph 9"; both pages of one that runs over a page break."""
        pages = self.whole.part_pages
        on = f"page {pages[0]}" if len(pages) == 1 else f"pages {pages[0]} to {pages[-1]}"
        return f"{on}, {self.name}"


def document(conn: sqlite3.Connection) -> list[Entry]:
    """Every paragraph of the case's documents, in the documents' own order."""
    titles = dict(conn.execute("SELECT id, title FROM govdocs"))
    ocr = {part for (part,) in conn.execute("SELECT id FROM govdoc_paragraphs WHERE ocr")}
    taken: dict[str, list[tuple[str, Claim]]] = {}
    claims = pipeline.load_claims(conn, include_removed=True)
    for c in sorted(claims, key=lambda c: claim_sort_key(c.id)):
        named = (claim_name(conn, c.id, c.paragraph_id), c)
        taken.setdefault(c.paragraph_id, []).append(named)
    out: list[Entry] = []
    for w in whole_paragraphs(conn):
        before = out[-1] if out and out[-1].whole.first.govdoc_id == w.first.govdoc_id else None
        foot = before is not None and (before.foot or w.first.page < before.whole.first.page)
        scans = tuple(p for part, p in zip(w.part_ids, w.part_pages, strict=True) if part in ocr)
        # a case from before paragraphs were read whole may hold claims on a later part
        its = tuple(c for part in w.part_ids for c in taken.get(part, ()))
        out.append(Entry(len(out) + 1, w, titles.get(w.first.govdoc_id) or "", foot, scans, its))
    return out


def paragraph(entries: Iterable[Entry], paragraph_id: str) -> Entry | None:
    return next((x for x in entries if paragraph_id in x.whole.part_ids), None)


def address(paragraph_id: str = "", find: str = "", unclaimed: bool = False) -> str:
    """The page with one paragraph open, or the list; find and unclaimed narrow the list, and
    stay in a paragraph's address so that its way back leads to the same list."""
    asked = {"paragraph": paragraph_id, "q": find, "show": "unclaimed" if unclaimed else ""}
    return link("/claim/new", **{key: v for key, v in asked.items() if v})


@dataclass(frozen=True)
class _Audit:
    """What a new claim waits for: the last audit to have finished, or one that stopped before
    its last claim."""

    done: dict | None
    stopped: dict | None

    @property
    def until(self) -> str:
        if self.stopped is not None:
            return "until the audit has finished"
        return "until the next full audit" if self.done is not None else "until the first audit"


def _audit(conn: sqlite3.Connection) -> _Audit:
    stopped = pipeline.latest_attempt(conn)
    return _Audit(None if stopped is not None else pipeline.last_run(conn), stopped)


# ---------------------------------------------------------------- what stops an add


@dataclass(frozen=True)
class Stop:
    """One thing in the way of adding a claim: the form's field it is about, and the message
    ("Not added yet: ...") in plain words."""

    field: str
    says: str
    twin: tuple[str, Claim] | None = None  # the claim, by name, that already says the same
    vague: bool = False  # it names no message or call; the examiner may add it all the same


def kind_of(sent: Mapping[str, str]) -> ClaimType | None:
    try:
        return ClaimType(sent.get("type", ""))
    except ValueError:
        return None


_CURLY = str.maketrans("‘’“”", "''\"\"")


def _plain(text: str) -> str:
    """Words to compare: any case, any line ends, and the quotation marks a keyboard types."""
    return " ".join(text.translate(_CURLY).casefold().split())


def stops(
    conn: sqlite3.Connection, x: Entry, sent: Mapping[str, str], named: bool
) -> tuple[Stop, ...]:
    """Everything in the way of adding this claim from paragraph x, in the form's order. named:
    the examiner has given a name. A claim about a message or a call that does not say which one
    is asked about once, by the check that keeps such a proposal out of "Accept all"
    (core/claims/guard.py): the audit might check it against another record than the one meant.
    as_written is the examiner's answer to that."""
    out = []
    text, kind = sent.get("text", "").strip(), kind_of(sent)
    live = [(name, c) for name, c in x.claims if c.status != ClaimStatus.REMOVED]
    twin = next(((name, c) for name, c in live if _plain(c.text) == _plain(text)), None)
    if not text:
        out.append(Stop("text", "the claim has no words yet."))
    elif twin is not None:
        says = "a claim from this paragraph already says this, word for word."
        out.append(Stop("text", says, twin=twin))
    elif kind is not None and not sent.get("as_written") and guard.names_no_record(text, kind):
        out.append(
            Stop("text", "the claim does not say which message or call it means.", vague=True)
        )
    if kind is None:
        out.append(Stop("type", "choose what kind of claim it is."))
    number = sent.get("id", "").strip()
    if not number:
        out.append(Stop("id", "the claim has no number."))
    elif FORBIDDEN_WORDS.search(number):
        # Claims, the claim's own page, Set up and the report print it as it is, and each of them
        # would be withheld
        out.append(Stop("id", "the claim's number holds a word Mabillon never prints."))
    elif conn.execute("SELECT 1 FROM claims WHERE id = ?", (number,)).fetchone() is not None:
        out.append(Stop("id", f"{number} is taken."))
    if not named:
        out.append(Stop("name", "enter your name (up to 60 characters)."))
    return tuple(out)


_MERIDIEM = re.compile(r"\s*[ap]\.?\s?m\.?(?![a-z])", re.IGNORECASE)
_YEAR = re.compile(r",?\s+(?:19|20)\d\d\b(?!\s*(?:hours|hrs|h)\b)", re.IGNORECASE)


def offers(text: str) -> list[tuple[int, int]]:
    """What a paragraph itself gives to say which message or call is meant, as the guard reads it:
    quoted words, a date, a clock time, a phone number, an account, a file name. A claim that
    holds them all is asked about only where the paragraph itself would be."""

    def handle(name: str) -> bool:
        return guard._account(name) and not name[1:].isdigit()  # the "@9" of "@9:05 p.m."

    def whole(m: re.Match[str], rest: re.Pattern[str]) -> tuple[int, int]:
        """The guard stops at "10:05" and at "March 14"; a reader needs the p.m. and the year."""
        more = rest.match(text, m.end())
        return m.start(), (more or m).end()

    days = [
        whole(m, _YEAR) if any(c.isalpha() for c in m[0]) else m.span()  # digits give the year
        for m in guard._DAY.finditer(text)
    ]
    phones = []
    for m in guard._PHONE_RUN.finditer(text):
        if guard._phone(m[0]):  # it starts at a digit, inside the bracket of "(212) 555-0182"
            bracket = text[: m.start()].endswith("(")
            phones.append((m.start() - 1 if bracket else m.start(), m.end()))
    found = [
        *(m.span() for m in guard._QUOTE.finditer(text) if guard._quote(m[0])),
        # a name comes before what stands in it: "scan_2" of scan_2.PDF would pass for an account,
        # the day in scan-2026-03-14.pdf for a date, and the number in 2125550182.jpg or
        # roe2125550182@example.com for a phone's
        *(m.span() for m in guard._FILE.finditer(text)),
        *(m.span() for m in guard._ACCOUNT.finditer(text) if handle(m[0])),
        *days,
        *(whole(m, _MERIDIEM) for m in guard._CLOCK.finditer(text)),
        *phones,
    ]
    out: list[tuple[int, int]] = []
    for a, b in found:  # an account inside quoted words is marked with them
        if all(b <= c or d <= a for c, d in out):
            out.append((a, b))
    return out


# ---------------------------------------------------------------- the page


@dataclass(frozen=True)
class _View:
    """What the page draws from: the case as it stands, what the address narrows the list to, and
    what the app holds."""

    conn: sqlite3.Connection
    page: Page
    entries: list[Entry]
    audit: _Audit
    find: str = ""
    unclaimed: bool = False
    # a claim typed and not added, with the paragraph it is for ("" when none was chosen)
    draft: Mapping[str, str] = field(default_factory=dict)
    job: jobs.Job | None = None  # the audit or the proposal running now: no claim can be added


def new_claim_page(
    conn: sqlite3.Connection,
    page: Page,
    draft: Mapping[str, str] | None = None,
    *,
    paragraph_id: str = "",
    find: str = "",
    unclaimed: bool = False,
    job: jobs.Job | None = None,
) -> str | None:
    """The document to choose a paragraph from, or the paragraph paragraph_id names with its
    form; None when the case has no such paragraph."""
    entries, find = document(conn), " ".join(find.split())
    v = _View(conn, page, entries, _audit(conn), find, unclaimed, draft or {}, job)
    if not entries:
        body = k.head(TITLE, PURPOSE, back=k.back("/claims", "All claims")) + k.empty(
            "Import the government document first",
            "A claim is taken from a paragraph of the government's document, and this case has no "
            "document yet.",
            k.button(S.HREF[S.FILES], "Import the document", True),
        )
    elif not paragraph_id:
        body = _choose(v)
    elif (x := paragraph(entries, paragraph_id)) is not None:
        body = _write(v, x)
    else:
        return None
    return page.wrap(TITLE, f"<div class='pg-newclaim'>{body}</div>", _waiting(v))


def _waiting(v: _View) -> str:
    """The line under the bar once a claim is added: it has no verdict, and what gives it one.
    Read from the case, so it stays until an audit has checked the claim."""
    if v.audit.stopped is not None:
        seen = v.audit.stopped["claim_order"]
        then = "Add all that is missing first, then resume the audit: it checks the new claims too."
    else:
        seen = (v.audit.done or {}).get("manifest")
        then = (
            "Re-running the verdicts is not enough. Add all that is missing first, then run it "
            "once."
        )
    if v.job is not None or seen is None:  # with no audit yet every claim waits, as the page says
        return ""
    new = [
        (claim_sort_key(c.id), value(name))
        for x in v.entries
        for name, c in x.claims
        if c.status in (ClaimStatus.ACCEPTED, ClaimStatus.EDITED) and c.id not in seen
    ]
    if not new:
        return ""
    who = k.count(len(new), "claim")
    if len(new) <= NAMED:
        who = k.listed(name for _, name in sorted(new))
    return (
        f"<div class='banner'><strong>{who} {'has' if len(new) == 1 else 'have'} no verdict "
        f"{v.audit.until}.</strong> {then}"
        f"<p>{k.button(S.HREF[S.AUDIT], 'Go to Run the audit', True)}</p></div>"
    )


def _closed(job: jobs.Job) -> str:
    """Why nothing can be added now, said before anything is typed, with the way to the job."""
    if job.kind == "audit":
        says, go = "No claim can be added while the audit runs", ("/run", "See its progress")
        line = (
            "It checks the claims it started with. Add what is missing when it has finished, or "
            "stop it, add the claims, then resume it: nothing it finished is lost."
        )
    else:
        says = "No claim can be added while Mabillon proposes claims"
        go = (S.HREF[S.CLAIMS], "See the claims")
        line = (
            "It passes over every paragraph that already has a claim. When it has finished, check "
            "what it proposed, then add what is missing."
        )
    return k.state(says, k.button(*go, True)) + f"<p class='nc-first'>{line}</p>"


def _kept(v: _View, here: Entry | None = None) -> str:
    """A claim that was typed, where no form can hold it, so that it is seen to be kept. here: the
    paragraph on the page, None on the list."""
    if not v.draft.get("text", "").strip():
        return ""
    its = paragraph(v.entries, v.draft.get("paragraph", ""))
    if here is not None:
        words = (
            "<strong>Your claim is not added yet, and it is kept.</strong> It is in the form here "
            "once a claim can be added again."
        )
    elif its is not None:
        words = (
            f"<strong>Your claim from {e(its.where)} is not added yet, and it is kept.</strong> "
            f"<a href='{e(address(its.id))}'>Open it</a>"
        )
    else:
        words = (
            "<strong>Your claim is not added yet, and it is kept.</strong> Choose the paragraph "
            "it comes from, and it is in the form there."
        )
    return k.note(f"<p>{words}</p><p>{said(v.draft['text'])}</p>", "you")


# ---------------------------------------------------------------- step 1: choose the paragraph


def _choose(v: _View) -> str:
    # nothing proposed, written or audited yet: the first list of claims is Mabillon's to make
    fresh = (
        v.job is None
        and v.audit == _Audit(None, None)
        and not any(x.claims for x in v.entries)
        and v.conn.execute(
            "SELECT 1 FROM audit_log WHERE action = ? LIMIT 1", (PROPOSE_ACTION,)
        ).fetchone()
        is None
    )
    if v.job is not None:
        stands, beside, under = _closed(v.job), "", ""
    elif fresh:
        v = replace(v, unclaimed=False)
        stands, beside, under = _propose_first(len(v.entries)), _when(v), ""
    else:
        stands = k.state("Step 1 of 2: choose the paragraph it comes from")
        beside, under = _when(v), _proposable(v)
    ways = "<h2>Or by hand: choose the paragraph it comes from</h2>" if fresh else _ways(v)
    look = k.find(
        "/claim/new",
        "Find a paragraph",
        v.find,
        "Paragraph, page or words",
        keep=[("show", "unclaimed")] if v.unclaimed else (),
        limit=FIND_MAX,
    )
    shown, line = _narrowed(v)
    return (
        k.head(TITLE, PURPOSE, stands, back=k.back("/claims", "All claims"))
        + _kept(v)
        + f"<div class='nc-pick'>{beside}"
        "<section class='nc-doc' aria-label='The document, paragraph by paragraph'>"
        f"<div class='k-filter nc-filter'>{ways}{look}</div>{line}"
        f"{_papers(v, shown, margin=not fresh)}</section>{under}</div>"
    )


def _propose_first(paragraphs: int) -> str:
    reads = "It reads the paragraph and suggests claims from it"
    if paragraphs > 1:
        reads = f"It reads all {paragraphs} paragraphs and suggests claims from them"
    return (
        k.state(
            "Let Mabillon suggest claims first",
            k.button(S.HREF[S.CLAIMS], "Propose claims on Set up and run", True),
            you=True,
        )
        + f"<p class='nc-first'>{reads}, for you to accept. It can miss some. Once you add one by "
        "hand, it proposes no others from that paragraph.</p>"
    )


def _ways(v: _View) -> str:
    """All paragraphs, or only those no claim was ever taken from."""
    none = sum(not x.claims for x in v.entries)
    return (
        "<nav class='k-seg' aria-label='Which paragraphs'>"
        + "".join(
            f"<a href='{e(address(find=v.find, unclaimed=on))}'"
            f"{' aria-current=true' if on == v.unclaimed else ''}>{words}</a>"
            for on, words in ((False, f"All {len(v.entries)}"), (True, f"No claim yet {none}"))
        )
        + "</nav>"
    )


def _narrowed(v: _View) -> tuple[list[Entry], str]:
    """The paragraphs to show, and the line that says how a search was read and what it found."""
    base = [x for x in v.entries if not x.claims] if v.unclaimed else v.entries
    if not base:
        return base, k.empty(
            f"Every paragraph {_has(v.entries)} a claim",
            "Mabillon proposes no others from them, so what is missing is yours to write.",
            f"<a href='{e(address())}'>{_show_all(v.entries)}</a>",
        )
    if not v.find:
        return base, ""
    hits, one, many, number = _found(v, base)
    n = f"{len(hits)} paragraph{'' if len(hits) == 1 else 's'}" if hits else "No paragraph"
    without = " without a claim" if v.unclaimed else ""
    ways = f"<a href='{e(address(unclaimed=v.unclaimed))}'>{_show_all(base)}</a>"
    if number:
        words = address(find=f'"{number}"', unclaimed=v.unclaimed)
        ways += f", or <a href='{e(words)}'>look for {number} in the words</a>."
    return hits, (
        f"<p class='nc-found' role='status'>{n}{without} {many if len(hits) > 1 else one}. "
        f"{ways}</p>"
    )


def _show_all(entries: list[Entry]) -> str:
    return f"Show all {len(entries)}" if len(entries) > 1 else "Show the only one"


def _has(entries: Iterable[Entry]) -> str:
    """ "has" for paragraphs that each have a claim now; "has had" when one has only claims that
    were removed. Mabillon proposes nothing from that one either."""
    live = (any(c.status != ClaimStatus.REMOVED for _, c in x.claims) for x in entries)
    return "has" if all(live) else "has had"


_ON_PAGE = re.compile(r"(?:p|pg|page)\.?\s*(\d{1,4})", re.IGNORECASE)
_NUMBER = re.compile(r"(?:(unnumbered text)|¶|para\.?|paragraph)?\s*(\d{1,4})[.)]?", re.IGNORECASE)


def _found(v: _View, base: list[Entry]) -> tuple[list[Entry], str, str, str]:
    """What a search finds, and what is then true of one paragraph and of several: the page typed
    ("page 2"), else the number of a paragraph ("9", "unnumbered text 1"), else every word typed,
    in any order, or the words as they stand inside quotation marks. Last, the number, which may
    have been meant as a word."""
    if m := _ON_PAGE.fullmatch(v.find):
        no = int(m[1])
        hits = [x for x in base if no in x.whole.part_pages]
        return hits, f"is on page {no}", f"are on page {no}", ""
    if m := _NUMBER.fullmatch(v.find):
        no = str(int(m[2]))
        name = f"unnumbered text {no}" if m[1] else f"paragraph {no}"
        if any(x.name == name for x in v.entries):
            told = name if m[1] else f"numbered {no}"
            return [x for x in base if x.name == name], f"is {told}", f"are {told}", no
    find = _plain(v.find)
    exact = re.fullmatch(r'"(.+)"', find)
    words = [exact[1].strip()] if exact else find.split()
    hits = [x for x in base if _holds(x, words)]
    what = f"“{said(v.find[1:-1] if exact else v.find)}”"
    if len(words) > 1:
        what = f"all the words {what}"
    return hits, f"has {what}", f"have {what}", ""


def _holds(x: Entry, words: list[str]) -> bool:
    """Whether the paragraph's words, or the names of its claims, hold each of these."""
    text = _plain(" ".join([x.whole.text, *(name for name, _ in x.claims)]))
    return all(word in text for word in words)


def _papers(v: _View, shown: list[Entry], *, margin: bool) -> str:
    """The paragraphs by document and page. margin: each row says which claims were taken from
    it."""
    out = []
    for _, its in groupby(shown, key=lambda x: x.whole.first.govdoc_id):
        doc = list(its)
        far = any(len(x.whole.first.label or "") > 2 for x in doc)
        out.append(
            f"<div class='nc-paper{'' if margin else ' nc-new'}{' nc-far' if far else ''}'>"
            f"<h2>{q(doc[0].title or 'The document')}</h2>"
        )
        scans = {p for x in doc for p in x.scans}
        if scans:
            out.append(f"<div class='nc-scan'>{_by_ocr(scans)}</div>")
        for (foot, no), rows in groupby(doc, key=lambda x: (x.foot, x.whole.first.page)):
            out.append(
                f"<h3 class='nc-page'>{'At the foot of page' if foot else 'Page'} {no}</h3>"
                f"<ol class='nc-paras'>{''.join(_row(v, x, margin) for x in rows)}</ol>"
            )
        out.append("</div>")
    return "".join(out)


def _by_ocr(pages: Iterable[int]) -> str:
    """Which pages were read by OCR, and what that means for the words shown."""
    each = [str(p) for p in sorted(pages)]
    on = f"Page{'' if len(each) == 1 else 's'} {k.listed(each)}"
    return k.limit(f"{on}: read by OCR, so words here may differ from the printed page.")


_PRINTED = re.compile(r"\s*(\d{1,3}[.)])\s+")


def _row(v: _View, x: Entry, margin: bool) -> str:
    text, pages = x.whole.text, x.whole.part_pages
    number = _PRINTED.match(text) if x.whole.first.label else None
    if number:  # the printed number stands in the margin of its own words
        words = f"<p class='num'><b class='no'>{number[1]} </b>{q(text[number.end() :])}</p>"
    else:
        words = f"<p>{q(text)}</p>"
    label = "" if x.whole.first.label else f"<small>{_capital(x.name)}</small>"
    over = f"<small>Runs on to page {pages[-1]}</small>" if len(pages) > 1 else ""
    add = ""
    if v.job is None:
        add = (
            f"<a class='add' href='{e(address(x.id, v.find, v.unclaimed))}' "
            f"aria-label='Write a claim from {e(x.where)}'><span>{icon('plus')}</span></a>"
        )
    return (
        f"<li class='nc-p{' has' if x.claims else ''}' id='{x.anchor}'>"
        f"<div class='w'>{label}{words}{over}</div>"
        + (f"<span class='n'>{_taken_words(x)}</span>" if margin else "")
        + add
        + "</li>"
    )


def _taken_words(x: Entry) -> str:
    """ "Claims C01, C02", "No claim yet". A removed claim is named as removed: the paragraph has
    had its claim, and Mabillon proposes no others from it."""
    live = [value(name) for name, c in x.claims if c.status != ClaimStatus.REMOVED]
    gone = [value(name) for name, c in x.claims if c.status == ClaimStatus.REMOVED]
    words = [f"Claim{'' if len(live) == 1 else 's'} {', '.join(live)}"] if live else []
    words += [f"Removed: {', '.join(gone)}"] if gone else []
    return "<br>".join(words) or "No claim yet"


def _when(v: _View) -> str:
    """What gives a new claim its verdict, and what that takes."""
    if v.audit.stopped is not None:
        done, order = len(v.audit.stopped["manifest"]), v.audit.stopped["claim_order"] or ()
        after = f"after {done} of {k.count(len(order), 'claim')}" if done else "at its first claim"
        title = "The audit has not finished"
        words = (
            f"<p>It stopped {after}. Nothing it finished is lost. Add all that is missing first, "
            "then resume it: it checks the new claims too.</p>"
            f"<p><a href='{S.HREF[S.AUDIT]}'>Go to Run the audit</a></p>"
        )
    elif v.audit.done is None:
        title = "No audit has run yet"
        words = "<p>Add every missing claim before you start it: one audit checks them all.</p>"
    else:
        title = "No verdict until the next full audit"
        live = sum(c.status != ClaimStatus.REMOVED for x in v.entries for _, c in x.claims)
        words = (
            "<p>Re-running the verdicts is not enough. A full audit checks every claim again: "
            f"{_audit_time(live + 1, v.page.cloud)}. Add all that is missing first, then run it "
            "once. Your decisions on the records are kept.</p>"
        )
    return f"<section class='nc-when'><h2>{title}</h2>{words}</section>"


def _audit_time(claims: int, cloud: bool) -> str:
    """How long a full audit of so many claims takes, from the numbers and in the words Set up
    and run prints (core/casework/jobs.py)."""
    spc, source = jobs.seconds_per_call()
    cloud_spc = jobs.CLOUD_SECONDS_PER_CALL if cloud else None
    took = jobs.duration(jobs.estimate_seconds(claims, spc, cloud_spc))
    here = "" if cloud_spc is None and "not this computer" not in source else "not "
    return (
        f"{took} for {k.count(claims, 'claim')}, a rough estimate {here}measured on this computer"
    )


def _proposable(v: _View) -> str:
    """What is left for the AI to propose (core/claims/propose.py has_claims), and what adding a
    claim by hand does to it."""
    none = sum(not x.claims for x in v.entries)
    waits = sum(c.status == ClaimStatus.PROPOSED for x in v.entries for _, c in x.claims)
    if none:
        left = f"the {none} paragraphs that have" if none > 1 else "the one paragraph that has"
        words = (
            f"Claims from {left} none. Once you add a claim to a paragraph, Mabillon proposes no "
            "others from it: the rest is yours to write."
        )
    else:
        words = (
            f"Nothing more. Every paragraph {_has(v.entries)} a claim, so the rest is yours to "
            "write."
        )
    go = ""
    if waits:
        go = f"Check {k.count(waits, 'proposed claim')} on Set up and run"
    elif none:
        go = "Propose claims on Set up and run"
    return (
        f"<section class='nc-prop'><h2>What Mabillon can still propose</h2><p>{words}</p>"
        + (f"<p><a href='{S.HREF[S.CLAIMS]}'>{go}</a></p>" if go else "")
        + "</section>"
    )


# ---------------------------------------------------------------- step 2: write the claim


def _write(v: _View, x: Entry) -> str:
    if v.draft.get("paragraph", "") not in ("", x.id):
        v = replace(v, draft={})  # it waits in its own paragraph's form
    more = f"<div class='nc-more'>{_taken(v, x)}{HOW_TO_WRITE}</div>"
    if v.job is not None:
        return (
            k.head(TITLE, PURPOSE, _closed(v.job), back=_ways_on(v, x))
            + _kept(v, x)
            + f"<div class='nc-write'>{_source(v, x, [])}{more}</div>"
        )
    stopped = stops(v.conn, x, v.draft, v.page.expert is not None) if v.draft else ()
    marks = offers(x.whole.text) if any(s.vague for s in stopped) else []
    return (
        k.head(TITLE, PURPOSE, k.state("Step 2 of 2: write the claim"), back=_ways_on(v, x))
        + f"<div class='nc-write'>{_source(v, x, marks)}{_form(v, x, stopped, marks)}{more}</div>"
    )


def _ways_on(v: _View, x: Entry) -> str:
    """Back to the list, at this paragraph, and on to its neighbors. Both keep to the list the
    paragraph was opened from."""
    around = _narrowed(v)[0]
    before = next((y for y in reversed(around) if y.n < x.n), None)
    after = next((y for y in around if y.n > x.n), None)
    at = x if x in around else after or before
    words = "Paragraphs with no claim yet" if v.unclaimed else "All paragraphs"
    if v.find:
        words = "Paragraphs found"
    top = address(find=v.find, unclaimed=v.unclaimed)
    return k.back(f"{top}#{at.anchor}" if at else top, words) + k.pager(
        value(_capital(x.name)),
        address(before.id, v.find, v.unclaimed) if before else None,
        address(after.id, v.find, v.unclaimed) if after else None,
        "paragraph",
    )


def _source(v: _View, x: Entry, marks: list[tuple[int, int]]) -> str:
    """The paragraph, whole, with what limits it: read by OCR, or joined over a page break by a
    guess. It names its document when the case has several."""
    text, read, limit = x.whole.text, "as printed", ""
    if len(x.scans) == len(x.whole.part_pages):
        read = "read by OCR"
        limit = k.limit("Read by OCR, so the words may differ from the printed page.")
    elif x.scans:  # only some of its pages are scans
        read, limit = "read by OCR in part", _by_ocr(x.scans)
    several = len({y.whole.first.govdoc_id for y in v.entries}) > 1
    doc = q(x.title) if x.title else "a document with no title"
    note = page_break_note(v.conn, x.id)
    return (
        f"<section class='nc-src' aria-labelledby='src'><h2 id='src'>{e(_capital(x.where))}, "
        f"{read}</h2>"
        f"<div class='k-doc'>{highlighted(text, tuple(sorted(marks))) if marks else q(text)}</div>"
        + (f"<p class='k-src'>From {doc}</p>" if several else "")
        + limit
        + (k.limit(f"{e(_capital(note))}.") if note else "")
        + "</section>"
    )


def _form(v: _View, x: Entry, stopped: tuple[Stop, ...], marks: list[tuple[int, int]]) -> str:
    """The claim's form; stopped: why the claim typed before was not added, each at its field."""
    at = {s.field: s for s in stopped}
    draft, expert, free = v.draft, v.page.expert, _free(v.conn)
    why = _why(at["text"], x, kind_of(draft), marks) if "text" in at else ""
    words = (
        "<div class='k-field nc-claim'><label for='words'>The claim</label>"
        "<small id='help'>Copy one statement from the paragraph: names, dates, numbers and quotes "
        "as printed.</small>"
        "<textarea id='words' name='text' rows='3' required aria-describedby='help"
        f"{' why' if why else ''}'{'' if stopped else ' autofocus'}>{e(draft.get('text', ''))}"
        f"</textarea>{f"<div id='why'>{why}</div>" if why else ''}</div>"
    )
    name = ""
    if expert is None:
        name = k.field(
            "your-name",
            "Your name, recorded with this claim",
            "<input type='text' id='your-name' name='name' required maxlength='60' "
            f"autocomplete='name' value='{e(draft.get('name', ''))}'>",
            error="Enter your name, up to 60 characters." if "name" in at else "",
        )
    number, taken = draft.get("id", "").strip(), ""
    if "id" in at:
        what = "A claim needs a number."
        if FORBIDDEN_WORDS.search(number):
            what = f"{said(number)} holds a word Mabillon never prints."
        elif number:
            what = f"{e(number)} is taken (a removed claim keeps its number)."
        number, taken = "", k.refused(f"{what} {free} is free and filled in.")
    body = (
        f"<input type='hidden' name='paragraph' value='{e(x.id)}'>"
        # the answer to "it names no message or call" holds while another field is put right
        + ("<input type='hidden' name='as_written' value='1'>" if draft.get("as_written") else "")
        + words
        + _kinds(kind_of(draft), missing="type" in at)
        + f"<div class='nc-add'>{name}<button type='submit' class='primary'>Add this claim</button>"
        "<p><label for='num'>Saved as</label> <input type='text' id='num' name='id' required "
        f"maxlength='20' size='5' value='{e(number or free)}'> under your name"
        f"{f', {typed(expert)}' if expert else ''}</p>{taken}"
        f"<small>It has no verdict {v.audit.until}.</small></div>"
    )
    if "text" in at and at["text"].vague:
        body += (
            "<div class='nc-last'><p>If nothing in the paragraph fits, you can add it as it is. "
            "The audit may then check another record than the one you mean.</p>"
            "<button type='submit' name='as_written' value='1'>Add it as written</button></div>"
        )
    return v.page.form("/claim/add", body, "nc-form", address(x.id, v.find, v.unclaimed))


def _free(conn: sqlite3.Connection) -> str:
    """The first number no claim of the case has or had."""
    ids = {i for (i,) in conn.execute("SELECT id FROM claims")}
    n = 1
    while f"C{n:02d}" in ids:
        n += 1
    return f"C{n:02d}"


def _why(stop: Stop, x: Entry, kind: ClaimType | None, marks: list[tuple[int, int]]) -> str:
    """What is wrong with the claim's words, and how to put it right."""
    if stop.vague and kind is not None:
        needs = (
            "its exact words in quotation marks, its file name, or its date with the time, a phone "
            "number or an account"
            if kind in guard.ONE_BY_ONE_TYPES
            else "its date, its time, its file name, or three or more of its words in quotation "
            "marks"
        )
        return (
            k.refused(f"Read alone, it does not say which message or call it means. Give {needs}.")
            + f"<p class='nc-fix'>{_offered(x.whole.text, kind, marks)}</p>"
        )
    if stop.twin is None:
        return k.refused("Write the claim first.")
    name, twin = value(stop.twin[0]), stop.twin[1]
    fix = ""
    if kind is not None and kind != twin.claim_type:
        fix = (
            f"It is there as {_kind_name(twin.claim_type)}. To file it under another kind, remove "
            f"{name} on its own page first, then add it here."
        )
    elif twin.status == ClaimStatus.PROPOSED:
        fix = "Mabillon proposed it, and it waits for you to accept it."
    return k.refused(
        f"<a href='{e(link('/claim', id=twin.id))}'>{name}</a> already says this, word for word."
    ) + (f"<p class='nc-fix'>{fix}</p>" if fix else "")


def _offered(text: str, kind: ClaimType, marks: list[tuple[int, int]]) -> str:
    """What the paragraph itself gives to say which message or call a claim means."""
    each = list(dict.fromkeys(" ".join(text[a:b].split()) for a, b in marks))
    if not each:
        return "The paragraph gives none of these either."
    n: object = len(each)
    named, end = "", "."
    if len(each) <= OFFERED:
        n = ("one", "two", "three", "four")[len(each) - 1]
        if sum(map(len, each)) <= OFFERED_LONG:
            named = f": {k.listed(q(words) for words in each)}"
            end = "" if each[-1].endswith(".") else "."
    gives = f"The paragraph gives {n}, marked in it{named}{end}"
    if guard.names_no_record(text, kind):  # and all of it together would not say which one
        lacks = "time, number, account or quote" if guard._dated(text) else "date"
        return f"{gives} It writes no {lacks}: look in the paragraphs before it."
    then = "it if it belongs" if len(each) == 1 else "what belongs"
    return f"{gives} Add {then} to your claim."


def _kind_name(kind: ClaimType) -> str:
    return _capital(kind.value.replace("_", " "))


def _kinds(chosen: ClaimType | None, *, missing: bool) -> str:
    """The eight kinds, each with what it covers. A form that came back shows the one chosen on
    one line, with the eight behind it; the line names whichever is chosen now (ui/css/newclaim.py
    shows one of its eight names), since the page has no script to rewrite it."""
    rows, lines = [], []
    for group, hint, kinds in KINDS:
        rows.append(f"<p class='gh'>{group}{f' <span>{hint}</span>' if hint else ''}</p>")
        for kind, covers in kinds:
            name = f"<b>{_kind_name(kind)}</b>"
            rows.append(
                f"<label><input type='radio' name='type' value='{kind.value}' required"
                f"{' checked' if kind == chosen else ''}>"
                f"<span class='d'>{name} <span>{covers}</span></span></label>"
            )
            lines.append(f"<span class='is is-{kind.value}'>{name}<span>{covers}</span></span>")
    every = "".join(rows)
    if chosen is not None:
        every = (
            f"<details class='nc-chosen'><summary>{''.join(lines)}<i>Change</i></summary>{every}"
            "</details>"
        )
    return (
        "<fieldset class='nc-kinds'><legend>What kind is it? <small>It sets what the audit checks, "
        "and cannot be changed later.</small></legend>"
        + (k.refused("Choose one: none is chosen for you.") if missing else "")
        + f"{every}</fieldset>"
    )


def _taken(v: _View, x: Entry) -> str:
    """The claims already taken from the paragraph, each with where it stands."""
    if not x.claims:
        then = " Once you add one, Mabillon proposes no others from this paragraph."
        return (
            "<section><h2>Claims already taken from it</h2>"
            f"<p class='muted'>None yet.{then if v.job is None else ''}</p></section>"
        )
    states = [st for _, c in x.claims if (st := claim_state(v.conn, c.id)) is not None]
    return (
        f"<section><h2>Claims already taken from it <span class='ct'>{len(states)}</span></h2>"
        f"<ul class='nc-taken'>{''.join(map(_taken_row, states))}</ul>"
        f"<p class='muted'>Mabillon proposes no others from a paragraph that {_has([x])} a claim, "
        "so what is missing here is yours to write.</p></section>"
    )


def _taken_row(st: ClaimState) -> str:
    """One claim: its name, its verdict with the words the short form of it leaves out, its text."""
    if st.claim.status == ClaimStatus.REMOVED:
        stands = "<small>Removed, not audited</small>"
    elif st.claim.status == ClaimStatus.PROPOSED and st.decision is None:
        stands = "<small>Proposed, waits for you to check</small>"
    else:
        more = [*short_label(st.label)[1], *(["not current"] if st.stale else [])]
        stands = _pill(st) + (f"<small>{e(', '.join(more))}</small>" if more else "")
    return (
        f"<li><div class='top k-plain'><a href='{e(link('/claim', id=st.claim.id))}'>"
        f"{value(st.name)}</a>{stands}</div><p>{q(st.claim.text)}</p></li>"
    )
