"""Examiner activity (/activity): what one person opened and decided in the case, and in how much
time.

One sentence with the finding and one row a day; the rest stands in rows and folds at the end. A
claim's name opens how that claim was reviewed (?claim=). One person at a time: you, or somebody
else who worked on the case (?who=). Everything is counted from the audit log (ui/visits.py).
Every single step, with its number, its ids and its time in UTC, is in the Audit log and the CSV.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from functools import cached_property

from core import pipeline
from core.audit import near_miss
from core.audit.assumptions import CODE_MADE_NOTE, UNREAD_EVENT_NOTE
from core.audit.invariants import FORBIDDEN_WORDS
from core.audit.readable import OWNER_PERSON
from core.contracts import Assumption, EvidenceItem, Stance, display_tier
from core.report.fmt import e, q, typed, value
from core.report.names import Names
from core.review import activity
from core.review.status import claim_name, claim_sort_key
from ui import log_words, visits
from ui import parts as k
from ui import records as screen_records
from ui.pages import Page, link

TITLE = "Examiner activity"
PATH = "/activity"
TABS = (("/log", "Audit log"), (PATH, TITLE))
NOT_PROOF = "Time on a page is not proof of reading."
NAMED = 12  # the most unopened claims named under the finding; of more, the first ten
DAYS = 14  # the days in view; older ones are in a fold under them
LINES = 60  # the same for the decisions on one claim
STRETCHES = 4  # the uncounted stretches "How time is counted" names one by one
MONTHS = (
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
)  # fmt: skip


def activity_page(
    conn: sqlite3.Connection,
    page: Page,
    claim: str = "",
    who: str = "",
    claims_open: bool = False,
) -> str:
    """claim: show how this claim was reviewed. who: whose activity, as the audit log names them
    ("expert:Dana Reyes"); yours when left out. claims_open: "Claim by claim" is drawn open, for
    the way back from one claim."""
    trail = visits.steps(conn)
    people = visits.people(trail)
    me = f"expert:{page.expert}" if page.expert else ""  # nobody yet, and nobody in the log
    v = _View(conn, page, trail, people, _claims(conn), me, who if who in people else me)
    missing = ""
    if who and who not in people:  # never your own review in place of somebody else's
        missing = "Nobody by that name has worked on this case."
    elif claim:
        if claim in v.claims or any(s.claim_id == claim for s in trail):
            return _one_claim(v, claim)
        missing = "No such claim in this case."
    return _whole_case(v, missing, claims_open)


# ---------------------------------------------------------------- the case, and who is shown


@dataclass(frozen=True)
class _Claim:
    id: str
    name: str  # "C07", or "¶4.1" for a claim named by its paragraph
    text: str
    live: bool  # False once it was removed from the case


@dataclass(frozen=True)
class _View:
    """What the page is drawn from: the case's trail, and whose part of it is shown."""

    conn: sqlite3.Connection
    page: Page
    trail: list[activity.Step]
    people: dict[str, int]
    claims: dict[str, _Claim]  # in the document's order
    me: str  # as the log names you
    person: str

    @property
    def mine(self) -> bool:
        return self.person == self.me

    @property
    def unnamed(self) -> bool:
        """No name was entered on this screen, so nothing in the log is yours to show."""
        return self.mine and not self.page.expert

    @cached_property
    def live(self) -> list[_Claim]:
        return [c for c in self.claims.values() if c.live]

    def href(self, **params: str) -> str:
        """An address on this page that stays with the person shown."""
        return link(PATH, **({} if self.mine else {"who": self.person}), **params)

    def name(self, claim_id: str) -> str:
        """A claim's name as HTML. One that left the case with its document has only the id the
        log kept, which is no name: that stands in its "For the record"."""
        c = self.claims.get(claim_id)
        return value(c.name) if c else "Removed claim"


def _claims(conn: sqlite3.Connection) -> dict[str, _Claim]:
    rows = conn.execute(
        "SELECT c.id, c.paragraph_id, c.text, c.status, p.govdoc_id, p.page, p.para_no"
        " FROM claims c LEFT JOIN govdoc_paragraphs p ON p.id = c.paragraph_id"
    ).fetchall()
    rows.sort(key=lambda r: (r[4] or "", r[5] or 0, r[6] or 0, claim_sort_key(r[0])))
    return {
        cid: _Claim(cid, claim_name(conn, cid, para), text, status != "removed")
        for cid, para, text, status, *_ in rows
    }


def _who(actor: str) -> str:
    """A person as HTML, by name alone."""
    return typed(screen_records.by(actor))


def _wrap(v: _View, title: str, unnamed: str, body: Iterable[str]) -> str:
    """The page. The browser's title cannot cite: a name that holds a word Mabillon never prints
    of its own stays out of it."""
    said = unnamed if FORBIDDEN_WORDS.search(title) else title
    return v.page.wrap(said, f"<div class='pl pg-activity'>{''.join(body)}</div>")


def _name_form(v: _View, back: str) -> str:
    return v.page.form(
        "/expert",
        "<div class='row'><input type='text' name='name' required maxlength='60' "
        "placeholder='Your name' aria-label='Your name'> "
        "<button type='submit' class='primary'>Start reviewing</button></div>",
        "nameform act-name",
        back,
    )


# ---------------------------------------------------------------- dates, times and table cells


def _day(at: date, year: bool = True) -> str:
    """ "December 28, 2026", or without its year."""
    return f"{MONTHS[at.month - 1]} {at.day}" + (f", {at.year}" if year else "")


def _short_day(at: date, year: bool = True) -> str:
    """ "Dec 28, 2026", or without its year."""
    return f"{screen_records.MONTHS[at.month - 1]} {at.day}" + (f", {at.year}" if year else "")


def _time(at: datetime, seconds: bool = False) -> str:
    """ "9:35 AM", or "9:35:04 AM", never broken at the end of a line."""
    minute = f"{at:%M:%S}" if seconds else f"{at:%M}"
    return f"{at.hour % 12 or 12}:{minute}\u00a0{'AM' if at.hour < 12 else 'PM'}"


def _years(times: Iterable[date | None]) -> bool:
    """Whether these dates need their year: they are not all in the same one."""
    return len({t.year for t in times if t is not None}) > 1


def _took(seconds: float) -> str:
    """A length of time in words; "" when there is none to speak of."""
    return activity.duration(seconds) if round(seconds) else ""


def _number(n: int) -> str:
    return f"<td class='r'>{n:,}</td>" if n else "<td class='r no'>None</td>"


def _uncounted(x: visits.Day | visits.OnClaim) -> str:
    """The time cell where pages were opened and no time of theirs is counted: why."""
    if x.away:
        return "<td class='r'>Not counted</td>"
    return "<td class='r'>No end time</td>" if x.untimed else ""


Heads = Sequence[tuple[str, str]]  # each column's class and name


def _table(heads: Heads, rows: Iterable[str], cls: str = "pl-list") -> str:
    top = "".join(f"<th{f" class='{c}'" if c else ''}>{name}</th>" for c, name in heads)
    named = f" class='{cls}'" if cls else ""
    return f"<table{named}><thead><tr>{top}</tr></thead><tbody>{''.join(rows)}</tbody></table>"


def _card(heads: Heads, rows: Sequence[str], most: int, noun: str) -> str:
    """The page's one card: a table, and a fold under it with the rows past `most`."""
    more = ""
    if len(rows) > most:
        left = k.count(len(rows) - most, noun)
        more = f"<details><summary>{left}</summary>{_table(heads, rows[most:])}</details>"
    return f"<div class='pl-card'>{_table(heads, rows[:most])}{more}</div>"


# ---------------------------------------------------------------- the whole case


def _whole_case(v: _View, missing: str, claims_open: bool) -> str:
    # with no name entered there is nobody whose steps to add up
    w = visits.work([] if v.unnamed else v.trail, v.person)
    out = [f"<h1>{TITLE}</h1>", k.tabs("Sister pages", TABS, PATH)]
    if missing:
        out.append(f"<div class='act-missing'>{k.note(f'<p>{missing}</p>')}</div>")
    by_claim = ""
    if v.unnamed:
        out += [k.plain("Enter your name to see your own activity."), _name_form(v, PATH)]
    else:
        out += [k.plain(_finding(v, w), _under(v, w)), _by_day(w)]
        by_claim = _by_claim(v, w)
    out.append(
        k.closing(
            k.fold("Claim by claim", by_claim, open=claims_open, id="claims") if by_claim else "",
            _in_report(v),
            "<p><span>Every step, as a spreadsheet</span>"
            f"{k.button('/activity.csv', 'Download CSV')}</p>",
            _others(v),
            k.ending("How time is counted", _how_counted(v, w), id="counted"),
        )
    )
    by = "no name entered" if v.person == activity.UNNAMED else screen_records.by(v.person)
    whose = "" if v.mine else f": {by}"
    return _wrap(v, f"{TITLE}{whose}", TITLE, out)


def _finding(v: _View, w: visits.Work) -> str:
    """The one sentence: the claims opened, the decisions made, and the time it took."""
    n = len(v.live)
    opened = sum(c.id in w.opened for c in v.live)
    took = _took(w.seconds)
    within = f", in {took}" if took else ""
    if v.person == activity.UNNAMED:  # nobody decides without a name: this is what was opened
        was = "was" if (opened or w.views) == 1 else "were"
        what = f"{opened:,} of {k.count(n, 'claim')}" if opened else k.count(w.views, "page")
        return f"{what} {was} opened with no name entered{within}."
    who = "You" if v.mine else _who(v.person)
    if not w.opened and not w.decisions:
        rest = f" {who} spent {took} on other pages." if took else ""
        if not n:
            return f"This case has no claims yet.{rest}"
        return f"{who} {'have' if v.mine else 'has'} not opened a claim yet.{rest}"
    if opened == n and n:
        which = {1: "the one claim", 2: "both claims"}.get(n, f"all {n:,} claims")
    elif n or not w.opened:
        which = f"{opened or 'none'} of {k.count(n, 'claim')}" if n else "no claims"
    else:  # they went with their document
        which = f"{k.count(len(w.opened), 'claim')} no longer in the case"
    made = k.count(w.decisions, "decision") if w.decisions else "no decisions"
    return f"{who} opened {which} and made {made}{within}."


def _under(v: _View, w: visits.Work) -> str:
    """Under the finding: the claims you have not opened, each a link to it, and what a time on
    a page is not."""
    left = [c for c in v.live if c.id not in w.opened]
    if not v.mine or (w.opened and not left):
        return NOT_PROOF
    if not left or not (w.opened or w.decisions):
        first = "<a href='/claims'>Claims</a>" if left else "<a href='/setup'>the files</a>"
        return f"What you open and decide is added up here. Start with {first}."
    left.sort(key=lambda c: claim_sort_key(c.id))
    named = left if len(left) <= NAMED else left[: NAMED - 2]
    said = ", ".join(f"<a href='{e(link('/claim', id=c.id))}'>{value(c.name)}</a>" for c in named)
    if len(named) < len(left):
        rest = f"{v.href(claims='1')}#claims"
        said += f" and <a href='{e(rest)}'>{len(left) - len(named):,} more</a>"
    return f"Not opened yet: {said}. {NOT_PROOF}"


def _by_day(w: visits.Work) -> str:
    if not w.days:
        return ""
    # the days add up to the time in the finding, in the unit it is said in
    split = visits.shares(w.seconds, [d.seconds for d in w.days])
    rows = []
    for d, (n, unit) in zip(w.days, split, strict=True):
        if d.timed:
            took = "Under 1 min" if unit == 60 and not n else activity.duration(n * unit)
            cell = f"<td class='r'>{took}</td>"
        else:
            cell = _uncounted(d) or _number(0)
        rows.append(
            f"<tr><td>{_short_day(d.date)}</td>{_number(len(d.claims))}{cell}"
            f"{_number(d.decisions)}</tr>"
        )
    heads = (("", "Day"), ("r", "Claims"), ("r", "Time"), ("r", "Decisions"))
    return _card(heads, rows, DAYS, "earlier day")


def _by_claim(v: _View, w: visits.Work) -> str:
    """One row a claim, in the document's order, its name a link to how it was reviewed. Yours
    lists every claim; another person's lists the ones they worked on and counts the rest."""
    live = [c.id for c in v.live if v.mine or c.id in w.claims]
    gone = [cid for cid in w.claims if cid not in v.claims or not v.claims[cid].live]
    if not live and not gone:
        return ""
    year = _years(d.date for d in w.days)
    empty = "<td class='r'></td>"
    rows = []
    for cid in (*live, *sorted(gone, key=claim_sort_key)):
        on = w.claims.get(cid) or visits.OnClaim(cid)
        when = "Only its records" if on.records else "Not opened"
        if on.visits:
            when = f"{_short_day(on.visits[0], year)}, {_time(on.visits[0])}"
        took = f"<td class='r'>{activity.duration(on.seconds)}</td>" if on.timed else ""
        made = _number(len(on.decisions)) if on.decisions or on.visits else empty
        name = v.name(cid)
        since = ", removed" if cid in gone and cid in v.claims else ""
        rows.append(
            f"<tr><td><a href='{e(v.href(claim=cid))}'>{name}</a>{since}</td>"
            f"<td class='no act-first'>{when}</td>{took or _uncounted(on) or empty}{made}</tr>"
        )
    heads = (("", "Claim"), ("", "First opened"), ("r", "Time"), ("r", "Decisions"))
    left = len(v.live) - len(live)
    rest = "claim was" if left == 1 else f"{left:,} claims were"
    return _table(heads, rows, "pl-list act-claims") + (
        f"<p>The other {rest} not opened.</p>" if left else ""
    )


# ---------------------------------------------------------------- the rows at the end


def _in_report(v: _View) -> str:
    """Whether the report prints this activity (it does not until an examiner includes it), and
    the switch."""
    on = activity.in_report(v.conn)
    said = "This activity is not in the report. Once included, anyone who reads the report sees it."
    if on:
        said = "This activity is in the report. Anyone who reads the report sees it."
    if not v.page.expert:  # the choice goes on the record with a name
        return f"<p><span>{said}</span></p>"
    do, more = ("Leave it out", " of the report") if on else ("Include it", " in the report")
    return v.page.form(
        "/activity/report",
        f"<span>{said}</span><input type='hidden' name='include' value='{'0' if on else '1'}'>"
        f"<button type='submit'>{do}<span class='vh'>{more}</span></button>",
        "act-report",
        v.href(),
    )


def _others(v: _View) -> str:
    """Who else opened pages of the case, each a link to their activity; on theirs, the way
    back."""
    if not v.mine:
        return f"<p><span>Back to <a href='{PATH}'>your own activity</a></span></p>"
    out = ""
    others = [a for a, n in v.people.items() if n and a not in (v.me, activity.UNNAMED)]
    if others:
        names = [f"<a href='{e(link(PATH, who=a))}'>{_who(a)}</a>" for a in others]
        too = "" if v.unnamed else " too"
        out = f"<p><span>{k.listed(names)} opened this case{too}</span></p>"
    n = v.people.get(activity.UNNAMED, 0)  # logged before a name was entered
    if n:
        pages = f"<a href='{e(link(PATH, who=activity.UNNAMED))}'>{k.count(n, 'page')}</a>"
        out += (
            f"<p><span>{pages} {'was' if n == 1 else 'were'} opened with no name entered</span></p>"
        )
    return out


def _how_counted(v: _View, w: visits.Work) -> str:
    """What a page's time counts and leaves out, where it is kept, and what the numbers add up."""
    idle = int(activity.IDLE.total_seconds() // 60)
    year = _years(x.at for x in w.away)
    away = [
        f"{activity.duration(x.seconds)} on {_page_of(v, x)}"
        + (f", {_day(x.at, year)}" if x.at else "")
        for x in w.away[:STRETCHES]
    ]
    if len(w.away) > STRETCHES:
        rest = w.away[STRETCHES:]
        total = activity.duration(sum(x.seconds for x in rest))
        away.append(f"{len(rest):,} more, {total} in all")
    here = f" ({w.untimed:,} here)" if w.untimed else ""
    return (
        "<p>From opening one page to opening the next. A stretch over "
        f"{idle} minutes may include time away, so it is not counted"
        f"{': ' + '; '.join(away) if away else ''}. Nor is a page with no end time{here}: "
        "Mabillon was closed on it, or the next page was opened in another window. Work in other "
        "tools is not counted.</p>"
        "<p>Mabillon records this in the case's audit log on this computer. It is not sent "
        "anywhere, and it cannot be switched off. "
        f"{_clock([w.first, *(t for on in w.claims.values() for t in on.visits), w.last])}"
        f"{_report_counts(v, w)}</p>{''.join(f'<p>{x}</p>' for x in _facts(v, w))}"
    )


def _page_of(v: _View, x: visits.Stretch) -> str:
    if x.claim_id is not None:
        return v.name(x.claim_id) if x.claim_id in v.claims else "a removed claim"
    return f"the page {e(activity.PAGES.get(x.page, x.page))}"


def _report_counts(v: _View, w: visits.Work) -> str:
    """Why the report's own activity table shows higher numbers, only where it does."""
    if not w.views:
        return ""
    several = sum(1 for n in v.people.values() if n) > 1
    loads = activity.by_claim([s for s in v.trail if s.actor == v.person])
    again = sum(a.opened for a in loads.values()) > sum(len(on.visits) for on in w.claims.values())
    why = []
    if several:
        why.append("adds everyone's pages together")
    if again:
        each = "after each decision" if w.decisions else "each time its page loads"
        why.append(f"counts a claim as opened again {each}")
    return f" The report {' and '.join(why)}, so its numbers are higher." if why else ""


def _facts(v: _View, w: visits.Work) -> list[str]:
    """What the numbers above add up, then what a decision is and where every step is: a
    paragraph each."""
    counted, decided = [], []
    if w.first and w.last:
        said = f"{k.count(w.views, 'page view')} in {k.count(w.sessions, 'screen session')}"
        counted.append(f"This counts {said}, {_from_to(w.first, w.last)}.")
    if _took(w.elsewhere) and w.opened:
        counted.append(f"{_took(w.elsewhere)} of the time went to pages that are not a claim.")
    if sum(len(d.claims) for d in w.days) > len(w.opened):
        counted.append("A claim opened on two days counts on both.")
    gone = len(w.opened - {c.id for c in v.live})
    if gone and v.live:  # with no claim left in the case, the finding says it
        counted.append(f"The days also count {k.count(gone, 'claim')} no longer in the case.")
    if w.decisions:
        decided.append(
            "A decision is a record accepted, dismissed or reopened, a verdict confirmed or set, "
            "a proposed check answered, or an account linked to a person or not."
        )
        loose = w.decisions - sum(len(on.decisions) for on in w.claims.values())
        if loose:
            many = "is" if loose == 1 else "are"
            decided.append(f"{loose:,} of them {many} not about one claim.")
    behind = sum(1 for a, n in v.people.items() if not n and a not in (v.me, v.person))
    if behind:
        decided.append(
            f"{k.count(behind, 'other')} worked on this case without opening a page. What they "
            "did on a claim is listed with it."
        )
    decided.append(
        "Every step, setting up the case included, is in the <a href='/log?views=1'>Audit log</a>."
    )
    return [" ".join(x) for x in (counted, decided) if x]


def _from_to(first: datetime, last: datetime) -> str:
    """ "from December 24, 2026, 7:09 PM to December 29, 2026, 10:55 AM", or one day said once."""
    if first.date() != last.date():
        return f"from {_day(first)}, {_time(first)} to {_day(last)}, {_time(last)}"
    if _time(first) == _time(last):
        return f"on {_day(first)}, at {_time(first)}"
    return f"on {_day(first)}, from {_time(first)} to {_time(last)}"


# The full names of the zones an examiner's computer is most likely set to, by the short name and
# the hours from UTC, which settle it together (CST is also China's).
ZONES = {
    ("EST", -5): "Eastern Standard Time",
    ("EDT", -4): "Eastern Daylight Time",
    ("CST", -6): "Central Standard Time",
    ("CDT", -5): "Central Daylight Time",
    ("MST", -7): "Mountain Standard Time",
    ("MDT", -6): "Mountain Daylight Time",
    ("PST", -8): "Pacific Standard Time",
    ("PDT", -7): "Pacific Daylight Time",
    ("AKST", -9): "Alaska Standard Time",
    ("AKDT", -8): "Alaska Daylight Time",
    ("HST", -10): "Hawaii Standard Time",
    ("UTC", 0): "UTC",
}


def _zone(at: datetime) -> str:
    """The zone of a time on this computer's clock: its full name (Windows gives that itself),
    else its short name with the hours from UTC."""
    offset = at.utcoffset()
    name = at.tzname() or ""
    minutes = int(offset.total_seconds() // 60) if offset is not None else 0
    known = ZONES.get((name, minutes / 60))
    if known or " " in name:
        return known or name
    ahead = f"UTC{'-' if minutes < 0 else '+'}{abs(minutes) // 60:02}:{abs(minutes) % 60:02}"
    return f"{name} ({ahead})" if name.isalpha() else ahead


def _clock(times: Iterable[datetime | None]) -> str:
    """ "Times here are this computer's clock, Eastern Standard Time.", with both names when the
    clocks changed between these times."""
    zones = list(dict.fromkeys(_zone(t) for t in times if t is not None))
    named = " or ".join(zones) or _zone(datetime.now().astimezone())
    return f"Times here are this computer's clock, {e(named)}."


# ---------------------------------------------------------------- one claim


def _one_claim(v: _View, cid: str) -> str:
    """How one claim was reviewed: when it was opened, which records were decided for which part
    of it, and the time that is not counted. What other people did on it, and what the log holds
    besides, are folds."""
    on = visits.work(v.trail, v.person).claims.get(cid) or visits.OnClaim(cid)
    c = v.claims.get(cid)
    decided = _Decided(v, on, c.text if c else "")
    back = f"{v.href(claims='1')}#claims"
    out = [f"<p class='pl-back'><a href='{e(back)}'>{TITLE}</a></p>", f"<h1>{v.name(cid)}</h1>"]
    if v.unnamed:
        ask = "Enter your name to see how you reviewed this claim."
        out += [k.plain(ask), _name_form(v, v.href(claim=cid))]
    else:
        note = _left_out(on)
        if c is None or not c.live:
            note = f"This claim is no longer in the case. {note}".strip()
        out += [k.plain(_opened(v, on, decided), note), decided.card()]
    others = _by_others(v, cid)
    kept = "" if v.unnamed else decided.kept()
    # the zone of every time on the page, whoever's step it is: once, in the last fold
    times = [visits.local(s.at_utc) for s in v.trail if s.claim_id == cid]
    zone = f"<p>{_clock(times)}</p>" if times else ""
    if kept:
        kept += zone
    elif others:
        others += zone
    claim_page = link("/claim", id=cid)
    out.append(
        k.closing(
            f"<p><span>Go to <a href='{e(claim_page)}'>claim {v.name(cid)}</a></span></p>"
            if c
            else "",
            "<p><span>The reasons given are in the <a href='/log'>Audit log</a></span></p>"
            if on.decisions and not v.unnamed
            else "",
            k.ending("What others did on this claim", others) if others else "",
            k.ending("For the record", kept) if kept else "",
        )
    )
    title = f"How {c.name if c else 'this claim'} was reviewed"
    return _wrap(v, title, "How this claim was reviewed", out)


def _opened(v: _View, on: visits.OnClaim, decided: _Decided) -> str:
    """When the claim was opened, then what was decided and in how much time."""
    who = "" if v.mine or v.person == activity.UNNAMED else _who(v.person)
    n = len(on.visits)
    if n:
        first, last = on.visits[0], on.visits[-1]
        said = f"{who} opened it" if who else "Opened"
        said += f" {_times(n)}" + (" with no name entered" if v.person == activity.UNNAMED else "")
        if n == 1:
            said += f", on {_day(first)}, at {_time(first)}."
        elif first.date() == last.date():
            said += f" on {_day(first)}, first at {_time(first)}, last at {_time(last)}."
        else:
            said += f", first on {_day(first)}, at {_time(first)}, "
            said += f"last on {_day(last)}, at {_time(last)}."
    else:
        said = f"{who} has" if who else "You have" if v.mine else "Nobody without a name has"
        said += " not opened this claim." if who or v.mine else " opened this claim."
        if on.records:
            some = len(on.records)
            of = "One of its records was" if some == 1 else f"{some:,} of its records were"
            said += f" {of} opened on a page of its own."
        elif not on.decisions:
            return said
    took = _took(on.seconds)
    if not took:
        return f"{said} {decided.words()}."
    if not on.decisions:
        return f"{said} No decisions, in {took}."
    # a decision can be recorded without the claim open, and then not in this time
    within = f" in {took}" if decided.while_open() else f", and {took} on its pages"
    return f"{said} {decided.words()}{within}."


def _left_out(on: visits.OnClaim) -> str:
    """The time on the claim that is not counted, and why."""
    out = []
    if on.away:
        total = activity.duration(sum(x.seconds for x in on.away))
        out.append(
            f"{f'Another {total}' if on.timed else total} are not counted, because they may "
            "include time away."
        )
    if on.untimed == 1:
        out.append("One page has no end time, so it is not counted.")
    elif on.untimed:
        out.append(f"{on.untimed:,} pages have no end time, so they are not counted.")
    return " ".join(out)


def _times(n: int) -> str:
    return {1: "once", 2: "twice"}.get(n, f"{n:,} times")


# ---------------------------------------------------------------- the decisions on it

VERBS = {"accepted": "accepted", "dismissed": "dismissed", "open": "reopened"}
# How a record bears on its part of the claim (its label), after a verb: as the column's name when
# every line did the same, and at the start of a line
AS = {
    Stance.SUPPORTS: ("as support for", "as support"),
    Stance.CONTRADICTS: ("as contradicting", "as contradicting"),
    Stance.COMPLICATES: ("as complicating", "as complicating"),
}
NOUNS = {"msg": "message", "call": "call", "contact": "contact"}
QUOTED = 140  # the most of a message a line quotes: the claim's own page has all of it
# a time in the document's words that reads on after "was sent": "On March 6, 2026", "March 28"
_PREPOSITIONS = frozenset(
    "about after around at before between by during from in on since until within".split()
)
_DATE = re.compile(
    r"(?:(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day, )?"
    rf"(?:{'|'.join(MONTHS)}) \d{{1,2}}(?:, \d{{4}})?"
)


class _Names(Names):
    """The case's names, and words for a person it has no entry for: a claim can name somebody
    nobody has added, or who was removed since. The id stays in the hover title."""

    def name(self, token: str) -> str:
        shown = super().name(token)
        kind, _, rest = token.partition(":")
        if shown != token or kind.lower() not in ("person", "dev"):
            return shown
        if kind.lower() == "dev":  # a phone with no label goes by its file's short name
            return rest
        user = OWNER_PERSON.match(token)
        return f"the user of {self.name(user[1])}" if user else f"{rest} (no entry in this case)"


@dataclass(frozen=True)
class _Line:
    """One decision, as a line of the claim's card."""

    step: activity.Step
    at: datetime | None
    verb: str  # "accepted"; "" for a decision that is not about a record
    did: str  # "Accepted as support"
    head: str  # the same as a column's name, "Accepted as support for"; "" when it has none
    item: EvidenceItem | None = None  # the record decided, and the part of the claim it is for:
    part: Assumption | None = None  # None for a decision on the verdict or on a proposed check


class _Decided:
    """One person's decisions on one claim, with the records and the parts of the claim they are
    about."""

    def __init__(self, v: _View, on: visits.OnClaim, claim_text: str) -> None:
        self.v = v
        self.on = on
        self.names = _Names(v.conn).for_claim(claim_text)
        self.sources = screen_records.Sources(v.conn)
        items = _items(v.conn, on.decisions)
        parts = list(dict.fromkeys(x.assumption_id for x in items.values()))
        held = {a.id: a for a in pipeline.load_assumptions(v.conn, parts)}
        self.lines = [
            _line(s, x, held.get(x.assumption_id) if x else None)
            for s in on.decisions
            for x in [items.get(s.evidence_id or "")]
        ]

    def words(self) -> str:
        """ "8 records accepted", "6 records accepted and 2 dismissed", or how many decisions."""
        n = len(self.lines)
        records = {ln.item.record_id for ln in self.lines if ln.item is not None}
        if not n:
            return "No decisions"
        if any(ln.item is None for ln in self.lines):
            return k.count(n, "decision")
        if len(records) < n:  # one record can be decided for several parts of the claim
            return f"{k.count(n, 'decision')} on {k.count(len(records), 'record')}"
        counts: dict[str, int] = {}
        for ln in self.lines:
            counts[ln.verb] = counts.get(ln.verb, 0) + 1
        (verb, m), *rest = counts.items()
        return k.listed([f"{k.count(m, 'record')} {verb}", *(f"{x:,} {did}" for did, x in rest)])

    def while_open(self) -> bool:
        """Every decision falls on a day one of the claim's pages was open."""
        return all(ln.at is not None and ln.at.date() in self.on.days for ln in self.lines)

    # -- in view

    def card(self) -> str:
        """The decisions, a line each: when, what the record was decided for, and its row."""
        if not self.lines:
            return ""
        heads = {ln.head for ln in self.lines}
        one = heads.pop() if len(heads) == 1 else ""  # every line did the same: said once
        records = [ln.item for ln in self.lines if ln.item is not None]
        rowed = all(self._row(x) for x in records)
        above = _Above(self._phones, self._follows)
        rows = []
        for i, (ln, when) in enumerate(zip(self.lines, self._whens(), strict=True)):
            if i == LINES:
                above.clear()  # the fold's first line says its part again
            rows.append(
                f"<tr><td class='no act-when'>{when}</td><td>{self._what(ln, above, one)}</td>"
                f"{self._place(ln.item, rowed) if records else ''}</tr>"
            )
        cols = [("", "Time"), ("", one or "Decision")]
        if records:
            cols.append(("r", "Row") if rowed else ("", "Place"))
        return _card(cols, rows, LINES, "more decision")

    def _whens(self) -> list[str]:
        """Each line's time. The sentence above names the days the claim was opened, so a time
        alone is enough only when that is one day and every decision fell on it."""
        opened = {t.date() for t in self.on.visits}
        days = opened | {ln.at.date() for ln in self.lines if ln.at}
        dated, year = len(days) > 1 or not opened, _years(days) or not opened
        return [
            (f"{_short_day(ln.at, year)}, " if dated else "") + _time(ln.at) if ln.at else ""
            for ln in self.lines
        ]

    def _row(self, x: EvidenceItem) -> tuple[str, int] | None:
        """The sheet and the row an Excel report has the record on; None for any other file."""
        sheet = self.sources.sheet(x.ref.source_id, x.ref.locator)
        return None if sheet is None else (sheet, int(x.ref.locator.rpartition("!")[2]))

    def _place(self, x: EvidenceItem | None, rowed: bool) -> str:
        """The cell that says where the record is: its row when every line has one, else the place
        as the importer names it. "For the record" says which file."""
        if rowed:
            row = self._row(x) if x else None
            return f"<td class='r no'>{row[1] if row else ''}</td>"
        where = self.sources.row(x.ref.source_id, x.ref.locator, at=False) if x else ""
        return f"<td class='act-place'>{where}</td>"

    def _what(self, ln: _Line, above: _Above, one: str) -> str:
        if ln.item is None or ln.part is None:
            above.clear()
            return ln.did
        again = above.again(ln.did, ln.item, ln.part)
        if again:
            return again
        whole, after = _part(self.names, ln.part)
        quoted = ln.part.params.quoted_text
        said = after if quoted and quoted == above.quoted else whole
        above.start(ln.did, ln.item, ln.part)
        return said if one else f"{ln.did}: {said}"

    @cached_property
    def _phones(self) -> dict[str, str]:
        """The files that hold one phone each, with the phone's name."""
        held: dict[str, list[str]] = {}
        for source, label in self.v.conn.execute("SELECT source_id, label FROM devices"):
            held.setdefault(source, []).append(label)
        return {source: labels[0] for source, labels in held.items() if len(labels) == 1}

    def _follows(self, x: EvidenceItem, y: EvidenceItem) -> bool:
        """y is the message after x: the next row of the same sheet, in the same conversation."""
        was, now = self._row(x), self._row(y)
        if was is None or now != (was[0], was[1] + 1) or x.ref.source_id != y.ref.source_id:
            return False
        found = self.v.conn.execute(
            "SELECT COUNT(*), COUNT(DISTINCT thread_id) FROM messages WHERE id IN (?, ?)",
            (x.record_id, y.record_id),
        ).fetchone()
        return tuple(found) == (2, 1)

    # -- for the record

    def kept(self) -> str:
        """What the card leaves out: how many records the claim's page listed, each decided
        record's file and tier, records opened on a page of their own, every visit, and the
        person's other steps on the claim."""
        on = self.on
        out = []
        if on.visits:
            out.append(self._listed())
        rows = [self._kept_row(ln, ln.item) for ln in self.lines if ln.item is not None]
        if rows:
            names = ("Log entry", "Time", "Decision", "Record", "Tier now")
            table = _table([("", x) for x in names], rows, "")
            out.append(k.wide(table, "Decisions on records, with their log entries"))
        if len(on.visits) > 2:  # the first and the last are in the sentence
            days: dict[date, list[str]] = {}
            for t in on.visits:
                days.setdefault(t.date(), []).append(_time(t))
            year = _years(days)
            each = "; ".join(f"{_day(d, year)}, {k.listed(times)}" for d, times in days.items())
            out.append(f"<p>Opened {each}.</p>")
        year = _years(on.records.values())
        own = [
            self.sources.place(x.ref.source_id, x.ref.locator)
            + (f", {_day(at, year)}, {_time(at)}" if (at := on.records[x.id]) else "")
            for x in pipeline.load_evidence(self.v.conn, list(on.records))
        ]
        if own:
            out.append(f"<p>Opened on a page of its own: {'; '.join(own)}.</p>")
        who = "You" if self.v.mine else _who(self.v.person)
        for day, steps in _days_of(on.other):
            out.append(f"<p>{day}: {who} {k.listed(_did(self.v.conn, steps))}.</p>")
        c = self.v.claims.get(on.claim_id)
        if c is None or c.name != on.claim_id:
            out.append(f"<p>In the Audit log and the CSV this claim is {q(on.claim_id)}.</p>")
        return "".join(out)

    def _listed(self) -> str:
        """The page links to a record once for each part of the claim it bears on: count records."""
        on = self.on
        if not on.listed:
            return "<p>The claim listed no records.</p>"
        held = dict(
            self.v.conn.execute(
                "SELECT e.id, e.record_id FROM evidence_items e JOIN assumptions a"
                " ON a.id = e.assumption_id WHERE a.claim_id = ?",
                (on.claim_id,),
            ).fetchall()
        )
        n = len({held.get(x, x) for x in on.listed})
        said = f"The claim listed {'at least ' if on.listed_capped else ''}{k.count(n, 'record')}."
        said += " Mabillon cannot tell "
        said += "whether it was looked at." if n == 1 else "which of them were looked at."
        if any(ln.item and ln.step.payload.get("status") == "accepted" for ln in self.lines):
            said += " Accepted records are confirmed by an expert: that is not a verdict."
        return f"<p>{said}</p>"

    def _kept_row(self, ln: _Line, x: EvidenceItem) -> str:
        when = f"{_short_day(ln.at)}, {_time(ln.at, seconds=True)}" if ln.at else ""
        return (
            f"<tr><td>{ln.step.seq}</td><td>{when}</td><td>{ln.did}</td>"
            f"<td>{self.sources.place(x.ref.source_id, x.ref.locator)}</td>"
            f"<td>{e(display_tier(x).value.replace('_', ' '))}</td></tr>"
        )


def _items(conn: sqlite3.Connection, steps: Iterable[activity.Step]) -> dict[str, EvidenceItem]:
    """The records these steps are about, by evidence id."""
    ids = list(dict.fromkeys(s.evidence_id for s in steps if s.evidence_id))
    return {x.id: x for x in pipeline.load_evidence(conn, ids)}


def _line(s: activity.Step, x: EvidenceItem | None, part: Assumption | None) -> _Line:
    at = visits.local(s.at_utc)
    if s.action != "evidence.decide" or x is None or part is None:
        return _Line(s, at, "", _capital(_kind(s)), "")
    verb = _verb(s)
    said = _capital(verb)
    if x.stance not in AS:
        return _Line(s, at, verb, f"{said}, though labeled irrelevant", "", x, part)
    head, start = AS[x.stance]
    return _Line(s, at, verb, f"{said} {start}", f"{said} {head}", x, part)


def _verb(s: activity.Step) -> str:
    return VERBS.get(str(s.payload.get("status")), "decided")


def _capital(words: str) -> str:
    return words[:1].upper() + words[1:]


class _Above:
    """The lines above the one being written that are about the same part of the claim, so that it
    can say "The same" and how it differs."""

    def __init__(
        self, phones: dict[str, str], follows: Callable[[EvidenceItem, EvidenceItem], bool]
    ) -> None:
        self.phones = phones
        self.follows = follows
        self.clear()

    def clear(self) -> None:
        self.key: tuple[str, str] | None = None  # what was done, for which part of the claim
        self.quoted: str | None = None
        self.items: list[EvidenceItem] = []
        self.said = ""

    def start(self, did: str, x: EvidenceItem, part: Assumption) -> None:
        self.key = (did, part.id)
        self.quoted = part.params.quoted_text
        self.items = [x]
        self.said = ""

    def again(self, did: str, x: EvidenceItem, part: Assumption) -> str:
        """ "The same, on the other phone": this line's record for the part above it; "" when it
        is for another part, or was decided another way."""
        if self.key != (did, part.id):
            return ""
        self.said = self._differs(x)
        self.items.append(x)
        return self.said

    def _differs(self, x: EvidenceItem) -> str:
        if any(y.record_id == x.record_id for y in self.items):
            return "The same record again"
        source, before = x.ref.source_id, self.items[-1].ref.source_id
        there = [y for y in self.items if y.ref.source_id == source]
        if there:
            noun = NOUNS.get(x.record_id.split(":", 1)[0], "record")
            which = "the next" if self.follows(there[-1], x) else "another"
            said = f"The same, for {which} {noun}"
            if source == before or said != self.said:
                return said
        labels = list(self.phones.values())
        label = self.phones.get(source, "")
        if len(labels) == 2 and labels[0] != labels[1] and label and before in self.phones:
            return "The same, on the other phone"
        if labels.count(label) == 1:
            return f"The same, on {q(label)}"
        return "The same, in another file"


def _part(names: Names, a: Assumption) -> tuple[str, str]:
    """The part of the claim a record was decided for, in a few words; and in fewer, for a line
    that follows one about the same message. A part with no short form keeps its stored words."""
    said = a.params.quoted_text or ""
    text = a.text.removesuffix(CODE_MADE_NOTE).removesuffix(UNREAD_EVENT_NOTE)
    quote = f"\u201c{q(said)}\u201d"
    if len(said) > QUOTED:
        quote = f"\u201c{q(said[:QUOTED].rsplit(' ', 1)[0])}\u2026\u201d"
    sender = f'The message "{said}" was sent by '
    when = a.params.window
    if a.template_id == "sender" and text.startswith(sender):
        whole = f"{quote} was sent by {names.html(text[len(sender) :])}"
        return whole, whole
    if (
        a.template_id == "record_time"
        and when is not None
        and text.startswith(f'The message "{said}" (')
        and text.endswith(f') was sent "{when.raw}" ({when.tz})')
    ):
        sent = f"was sent {_sent(when.raw, when.tz)}"
        return f"{quote} {sent}", f"It {sent}"
    if text == f'The words "{said}" mean what the claim says they mean':
        whole = f"{quote} means what the claim says it means"
        return whole, whole
    whole = names.html(text)
    return whole, whole


def _sent(raw: str, tz: str) -> str:
    """The document's words for a time, after "was sent": "on March 6, 2026"."""
    first, _, rest = raw.partition(" ")
    if rest and first.lower() in _PREPOSITIONS:
        return f"{first.lower()} {q(rest)}"
    return f"on {q(raw)}" if _DATE.fullmatch(raw) else f"\u201c{q(raw)}\u201d ({e(tz)})"


# ---------------------------------------------------------------- steps on a claim, in words

# What a person did, for the steps that need no more than their name. One that is not here is said
# as the Audit log says it.
KINDS = {
    "claim.add": "added the claim",
    "claim.move": "moved the claim in the list",
    "claim.type": "set the claim's type back",
    "verdict.carry": "kept the verdict of the earlier run",
    "testability.accept": "accepted a proposed check",
    "testability.reject": "rejected a proposed check",
    "testability.confirm": "confirmed a failed check",
    "rationale.acknowledge": "acknowledged a withheld rationale",
    "flag.withdraw": "withdrew a flag",
}


def _kind(s: activity.Step) -> str:
    """What a step did on its claim, as HTML that follows a name: "confirmed the verdict"."""
    p = s.payload
    if s.is_view:
        return "opened a record" if p.get("page") == visits.RECORD else "opened the claim"
    if s.action == "evidence.decide":
        return f"{_verb(s)} a record"
    if s.action == "verdict.confirm":
        return f"confirmed the verdict {e(p.get('verdict'))}"
    if s.action == "verdict.override":
        return f"set the verdict to {e(p.get('verdict'))}"
    if s.action == "claim.status":
        was, now = p.get("was"), p.get("status")
        if isinstance(p.get("text"), str):
            return "reworded the claim"
        if now == "removed":
            return "removed the claim"
        return "put the claim back" if was == "removed" else "accepted the proposed claim"
    if s.action == "flag.add":
        return f"flagged {log_words.FLAGGED.get(str(p.get('kind')), 'a label or verdict')}"
    if s.action in visits.NEAR_MISS:
        yes = s.action == near_miss.CONFIRM_ACTION
        if log_words.is_claim_date(p):
            return "confirmed the claim's date is wrong" if yes else "left the claim's date open"
        return "confirmed a near miss" if yes else "left a near miss open"
    if s.action in KINDS:
        return KINDS[s.action]
    said = log_words.sentence(s.action, p, brief=True).removesuffix(".")
    return said[:1].lower() + said[1:] if said else f"took the step {q(s.action)}"


def _did(conn: sqlite3.Connection, steps: Sequence[activity.Step]) -> list[str]:
    """What one person did on a claim, each kind of step once: "opened the claim", "accepted 8
    records", "confirmed the verdict unproven"."""
    kinds: dict[str, list[activity.Step]] = {}
    for s in steps:
        kinds.setdefault(_kind(s), []).append(s)
    out = []
    for kind, each in kinds.items():
        n = len(each)
        if kind.endswith(" a record"):
            held = _items(conn, each)
            ids = [s.evidence_id or "" for s in each]
            records = len({held[x].record_id if x in held else x for x in ids})
            said = f"{kind.removesuffix(' a record')} {k.count(records, 'record')}"
            again = not each[0].is_view and records < n
            out.append(f"{said} in {k.count(n, 'decision')}" if again else said)
        else:  # a decision reloads the claim: how often it was opened is on that person's page
            out.append(kind if n == 1 or each[0].is_view else f"{kind} {_times(n)}")
    return out


def _days_of(steps: Iterable[activity.Step]) -> list[tuple[str, list[activity.Step]]]:
    """Steps by the day they fall on, each day with its times: "December 24, 7:08 PM", or
    "December 28, 9:05 AM to 9:11 AM"."""
    days: dict[date, list[activity.Step]] = {}
    times: dict[date, list[str]] = {}
    for s in steps:
        at = visits.local(s.at_utc)
        if at is not None:
            days.setdefault(at.date(), []).append(s)
            times.setdefault(at.date(), []).append(_time(at))
    year = _years(days)
    return [
        (f"{_day(day, year)}, {' to '.join(dict.fromkeys((times[day][0], times[day][-1])))}", each)
        for day, each in days.items()
    ]


def _by_others(v: _View, cid: str) -> str:
    """What everybody but the person shown did on the claim, a line a day."""
    steps = [s for s in v.trail if s.claim_id == cid and (v.unnamed or s.actor != v.person)]
    out = []
    for day, each in _days_of(steps):
        people: dict[str, list[activity.Step]] = {}
        for s in each:
            people.setdefault(s.actor, []).append(s)
        said = " ".join(
            f"{'Somebody with no name entered' if actor == activity.UNNAMED else _who(actor)} "
            f"{k.listed(_did(v.conn, theirs))}."
            for actor, theirs in people.items()
        )
        out.append(f"<p>{day}: {said}</p>")
    return "".join(out)
