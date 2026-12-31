"""People and accounts (/identities): which accounts each person in the government's document used.

The page asks one question at a time, with what it is judged by at the left and the answer at the
right: "Did ALEXANDER SOKOLOV use Telegram 5551234?" for each account code proposed or the expert
picked, "Who is ALEXANDER SOKOLOV?" for each name the claims use that nobody here has. Under it
stand the people with their accounts, and the accounts tied to nobody.

A link is confirmed by the expert's own answer and by nothing else: no choice is filled in, Enter
records nothing, and picking an account by hand only opens its question. Nothing here is decided
by a model. The records for and against a link are core/identity/links.py's, worded by
ui/identity_records.py; ui/identity_facts.py reads the rest of the case, once for the page.

Names and record text are the source's: they go through q() or value(), what a person typed
through said() or typed(), so the forbidden-word check can tell them from the tool's own words.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from core.audit.checks._common import covered_by_name
from core.contracts import Fidelity
from core.identity import aliases, set_aside
from core.identity import links as L
from core.report.fmt import e, q, said, typed, value
from core.review.actions import person_clash
from ui import identity_records as R
from ui import parts as k
from ui import records
from ui import standing as S
from ui.icons import icon
from ui.identity_facts import MANY, Changes, Facts, Link, names_on, same_text
from ui.identity_records import HERE, limit
from ui.identity_talk import conversations
from ui.pages import Page, _pill, _select, link, name_form

# the forms whose typed words are kept when they are refused, and shown again (ui/app.py)
KEPT = frozenset({"/person/add", "/person/aliases", "/identity/decide", "/identity/link"})
# a pick list starts here, so nobody is tied or named by a default the expert did not choose
CHOOSE = "<option value='' selected disabled>Choose…</option>"
# On every field of an answer. After Back, a browser fills the fields of the page it draws with
# what was in them before: the next account's question, with the last one's yes and its reason.
FRESH = " autocomplete='off'"

FILES = 3  # phone files that have a column of their own
ACCOUNTS = 12  # accounts of one person in view; the others fold
CARRIED = 8  # accounts that carry a name in view, before the name is added
NAMES = 6  # names on one account in view
CLAIMS = 24  # claims listed on a person
OTHERS = 200  # accounts tied to nobody drawn in the fold; the list above it has every one


@dataclass(frozen=True)
class Ask:
    """The one question open on the page: whether a person used an account (link: the case ties
    the two already; None: the expert picked them), or who a name in the document is."""

    person: L.Person | None = None
    group: L.AccountGroup | None = None
    link: Link | None = None
    name: str = ""


def identities_page(
    conn: sqlite3.Connection,
    page: Page,
    query: Mapping[str, str] | None = None,
    draft: Mapping[str, str] | None = None,
) -> str:
    """query: the question the address asks for (link, account and person, or name). draft: a form
    that was refused (KEPT), with what was typed in it, and why it was refused under "error"."""
    f = Facts(conn)
    draft = draft or {}
    pending = [(p, x) for p in f.people for x in f.links(p) if not x.answered]
    # with no phone report there is no account to ask about, so no name is asked about yet
    names = [u for u in f.names if u.matches == 0] if f.files else []
    ask, gone = _opened(f, _wanted(query or {}, draft), pending, names)
    body = [
        _head(f, page, ask, pending, names),
        name_form(page, HERE) if ask is None else "",
        limit(gone) if gone else "",
        _first(f),
        _shared(f),
        _unlisted(f, page),
        _question(f, page, ask, len(pending), draft) if ask is not None else _waiting(f),
    ]
    if f.files or f.people:
        body += [_people(f, page, ask, draft), _searched(f), _missing(f, page), _others(f, page)]
    banner = (
        "<div class='banner'><strong>The claims read \"Not current\" now.</strong> </div>"
        if ask is not None and f.changes.waiting
        else ""
    )
    return page.wrap(
        "People and accounts",
        f"<div class='pg-identities'>{''.join(body)}</div>",
        banner,
        wide=True,
    )


def _open_to(page: Page) -> bool:
    """Whether an answer can be recorded now: the examiner has a name, and no audit is running."""
    return bool(page.expert) and not page.busy


# core's refusals name a record by its id. The words round a name stay as they are: they are how
# core/report/record_names.py tells a person called "Leader" from the tool's own words.
_BY_ID = (
    (re.compile(r"\(person:[^()]*\)"), "(under People)"),
    (re.compile(r"no person person:.*"), "that person is no longer on this page"),
    (re.compile(r"no account acct:.*"), "that account is no longer in this case"),
    (re.compile(r"no identity link link:.*"), "that account is no longer proposed for the person"),
)


def plainly(why: str) -> str:
    """Why one of this page's forms was refused, with no record id in it (ui/app.py)."""
    for found, words in _BY_ID:
        why = found.sub(words, why)
    return why


def _refusal(draft: Mapping[str, str]) -> str:
    """Why the form was refused, as a sentence of its own under its field."""
    why = draft.get("error", "").strip()
    if not why:
        return ""
    end = "" if why.endswith((".", "?")) else "."
    return k.refused(typed(f"{why[:1].upper()}{why[1:]}{end}"))


# ---------------------------------------------------------------- what is open


def _wanted(query: Mapping[str, str], draft: Mapping[str, str]) -> Mapping[str, str]:
    """What the address asks for, or the question whose answer was just refused."""
    refused = {
        "/identity/decide": {"link": draft.get("id", "")},
        "/identity/link": {
            "account": draft.get("account", ""),
            "person": draft.get("person", ""),
        },
        "/person/add": {"name": draft.get("name", "")},
    }
    return refused.get(draft.get("path", ""), query)


def _opened(
    f: Facts,
    asked: Mapping[str, str],
    pending: list[tuple[L.Person, Link]],
    names: list[L.UnplacedName],
) -> tuple[Ask | None, str]:
    """The question to open, and a line when the one asked for is no longer there. With none
    asked for: the first account not answered yet, then the first name not placed yet."""
    gone = ""
    if asked.get("link"):
        found = f.link(asked["link"])
        person = f.person(found.person_id) if found else None
        group = f.group(found.account_id) if found else None
        if found is not None and person is not None and group is not None:
            return Ask(person, group, found), ""
        gone = (
            "The question this address led to is no longer on this page: its person was removed,"
            " or the files no longer put the name on the account."
        )
    elif asked.get("account") and asked.get("person"):
        person, group = f.person(asked["person"]), f.group(asked["account"])
        if person is not None and group is not None:
            return Ask(person, group, f.linked(person, group)), ""
        gone = "That account or that person is no longer in this case."
    elif name := " ".join(asked.get("name", "").split())[: aliases.MAX_LEN]:
        return Ask(name=name), ""
    if pending:
        person, first = pending[0]
        return Ask(person, f.group(first.account_id), first), gone
    return (Ask(name=names[0].name), gone) if names else (None, gone)


def _head(
    f: Facts,
    page: Page,
    ask: Ask | None,
    pending: list[tuple[L.Person, Link]],
    names: list[L.UnplacedName],
) -> str:
    waits = []
    if pending:
        one = len({p.id for p, _ in pending}) == 1
        whose = f" for {R.who(f, pending[0][0])}" if one else ""
        waits.append(f"{k.count(len(pending), 'account')} to decide{whose}")
    if names:
        waits.append(f"{k.count(len(names), 'name')} to place")
    if waits:
        state = k.state(", and ".join(waits), you=not page.busy)
    else:
        state = _settled(f, ask) if f.files and f.people else ""
    return k.head(
        "People and accounts",
        "Say which accounts each person in the government's document used.",
        state,
    )


def _settled(f: Facts, ask: Ask | None) -> str:
    """Nothing waits for an answer: what comes next. The button stands down while a question is
    open, because its answer comes first, and while the audit cannot run yet."""
    answered = any(x.answered for p in f.people for x in f.links(p))
    words = "Every question here is answered" if answered else "Nothing to decide here"
    ready = ask is None and f.case.claims and not f.unnamed_phones
    go = k.button(S.HREF[S.AUDIT], "Go to Run the audit", primary=True) if ready else ""
    if f.run is None:
        return k.state(words, go)
    if f.changes.waiting:
        return k.state(words, go)
    if not answered:
        more = "No account beyond each phone's own carries the name of a person here."
    elif f.run.get("partial"):
        more = "The audit that is not finished uses every answer on this page."
    else:
        more = f"The audit of {e(k.day(f.audited_at))} used every answer on this page."
    return k.state(words, more=more)


# ---------------------------------------------------------------- notices


def _notice(tone: str, *lines: str) -> str:
    """A notice whose paragraphs are no wider than they read well."""
    return k.note("".join(f"<p class='ids-line'>{x}</p>" for x in lines), tone)


def _first(f: Facts) -> str:
    """What has to be there before this page can ask anything."""
    if not f.files:
        return k.empty(
            "Two things come first",
            "This page ties the people the government's document names to the accounts on the"
            " phones. It needs the phone reports, and the claims you accept from the document.",
            k.button(S.HREF[S.FILES], "Go to Set up and run", primary=True),
        )
    out = ""
    if not f.case.claims:
        out = _notice(
            "",
            "<b>No claims yet.</b> The names the claims use are listed here once there are claims.",
            f"<a href='{e(S.HREF[S.CLAIMS])}'>Go to the claims</a>",
        )
    if n := len(f.unnamed_phones):
        which = k.listed(f"the {value(f.short[d])}" for d in f.unnamed_phones)
        have = f"{which[:1].upper()}{which[1:]} has" if n == 1 else f"{n} phones have"
        listed = f": {which}" if 1 < n <= 4 else ""
        out += _notice(
            "you",
            f"<b>First say who used each phone.</b> {have} no user yet{listed}. Do not add a"
            " phone's user here: entered twice, the audit cannot tell the two apart.",
            f"<a class='button' href='{e(S.HREF[S.PHONES])}'>Say who used each phone</a>",
        )
    return out


def _shared(f: Facts) -> str:
    """Names that fit more than one person here: the audit gives such a name to nobody."""
    out = []
    for u in f.names:
        if u.matches < 2:
            continue
        fits = set(L.resolves(f.case.persons, u.name))
        whom = k.listed(R.who(f, p) for p in f.people if p.id in fits)
        claims = f.in_order(c for c in f.case.claims if c.id in u.claim_ids)
        n = len(claims)
        means = "this claim means" if n == 1 else f"these {n} claims mean"
        listed = ", ".join(R.claim_link(f, c) for c in claims)
        out.append(
            _notice(
                "",
                f"<b>{q(u.name)} fits {whom}.</b> The audit cannot tell which one {means}, so it"
                f" does not check who it was: {listed}.",
                f"<a href='{e(S.HREF[S.PHONES])}'>Check who used each phone</a>",
            )
        )
    return "".join(out)


def _unlisted(f: Facts, page: Page) -> str:
    """Accounts that carry a name and came with a file added after code last looked."""
    n = f.not_listed
    if not n:
        return ""
    are = "account not listed yet carries" if n == 1 else "accounts not listed yet carry"
    show = "Show it" if n == 1 else "Show them"
    look = (
        page.form("/identity/look", f"<button type='submit'>{show}</button>", "ids-look", HERE)
        if _open_to(page)
        else ""
    )
    return k.note(
        f"<p class='ids-line'><b>{n:,} {are} a name on this page.</b> Mabillon looks when you add"
        f" a person or say who used a phone, not when you add a file.</p>{look}",
        "you",
    )


def _waiting(f: Facts) -> str:
    """The changes the verdicts do not hold. It stays until a full audit has run."""
    c = f.changes
    if not c.waiting:
        return ""
    if c.total:
        are = "change here is" if c.total == 1 else "changes here are"
        lead = f"<b>{c.total:,} {are} not in the verdicts yet:</b> {_changed(c)}."
    else:
        lead = "<b>What changed here is not in the verdicts yet.</b>"
    many = c.total > 1
    return _notice(
        "",
        f"{lead} {'They count' if many else 'It counts'} from the next full audit. Re-running the"
        f" verdicts does not apply {'them' if many else 'it'}, and the claims read"
        ' "Not current" until it runs.',
        "The full audit sends every claim through the AI again, which can take hours. Your"
        f" {S.KEPT}.",
    )


def _changed(c: Changes) -> str:
    each = [
        (c.added, "person added", "people added"),
        (c.removed, "person removed", "people removed"),
        (c.renamed, "other name changed", "other names changed"),
        (c.answered, "account answered", "accounts answered"),
    ]
    return ", ".join(k.count(n, one, many) for n, one, many in each if n)


# ---------------------------------------------------------------- the open question


def _question(f: Facts, page: Page, ask: Ask, waiting: int, draft: Mapping[str, str]) -> str:
    """What it is judged by at the left, the answer at the right."""
    if ask.person is not None and ask.group is not None:
        left, answer = _account_question(f, page, ask, ask.person, ask.group, waiting, draft)
    else:
        left, answer = _name_question(f, page, ask.name, draft)
    return (
        f"<div class='ids-work'><div class='ids-left'>{left}</div><section class='ids-ans'"
        f" id='answer' aria-labelledby='a1'>{answer}</section></div>"
    )


def _column(title: str, words: str) -> str:
    """The answer column where there is nothing to choose."""
    return f"<div class='k-ask'><h3 id='a1'>{title}</h3>{words}</div>"


def _closed(page: Page) -> str:
    """The answer column while nothing can be recorded; "" when it can."""
    if page.busy:
        return _column(
            "Your answer",
            "<p>Answers open again when the audit ends. You can read this page meanwhile.</p>",
        )
    if not page.expert:
        return _column(
            "Your answer",
            "<p>Your name goes with every answer in the audit log, so enter it first.</p>"
            + name_form(page, HERE),
        )
    return ""


def _choice(name: str, val: str, title: str, means: str, chosen: str, id: str = "") -> str:
    """One answer with what it means. Nothing is chosen beforehand; `chosen` is what the expert
    had picked in a form that was refused."""
    named = f" id='{id}'" if id else ""
    on = " checked" if chosen == val else ""
    return (
        f"<label><input type='radio' name='{name}' value='{val}'{named} required{on}{FRESH}><span>"
        f"<b>{title}</b><small>{means}</small></span></label>"
    )


def _choices(each: Iterable[str]) -> str:
    return (
        "<h3 id='a1'>Your answer</h3><div class='k-choices' role='radiogroup'"
        f" aria-labelledby='q1'>{''.join(each)}</div>"
    )


def _cut[T](rows: list[T], most: int) -> tuple[list[T], list[T]]:
    """The rows in view and the rows that fold. One left over is drawn, not folded."""
    return (rows, []) if len(rows) <= most + 1 else (rows[:most], rows[most:])


def _hidden(**each: str) -> str:
    return "".join(f"<input type='hidden' name='{n}' value='{e(v)}'>" for n, v in each.items())


# ---- did this person use this account?


def _account_question(
    f: Facts,
    page: Page,
    ask: Ask,
    person: L.Person,
    group: L.AccountGroup,
    waiting: int,
    draft: Mapping[str, str],
) -> tuple[str, str]:
    """The account's names, the document's paragraph, the records for and against, and the
    conversations with it; then the answer."""
    cand, own = L.pair(f.case, person, group), _own(person, group)
    yes, no = R.support(f, person, group, cand), R.against(f, person, group, cand)
    gives = {s.record_id: s.given for s in [*cand.support, *cand.against] if s.kind == L.INTRO}
    cards, total = conversations(f, group, gives, L.name_words(person, group))
    none = (
        "No record names this account this way now."
        if ask.link is not None and not ask.link.by_hand
        else "No record puts this person's name on this account."
    )
    context = ""
    if cards:
        talk = "conversations below are" if len(cards) > 1 else "conversation below is"
        context = f" The {talk} context: no message there is labeled for or against."
    left = (
        "<section class='k-card ids-q' aria-labelledby='q1'><div class='ids-top'><h2 id='q1'>Did"
        f" {R.who(f, person)} use {q(group.label)}{R.copy(f, ask.link)}?</h2>"
        f"{_pager(f, ask, person)}</div><p class='ids-fact'>{R.shows(f, group)}</p>"
        f"{_tier(ask.link, own)}{_taken(f, person, group)}"
        "<a class='ids-go' href='#answer'>Go to your answer</a>"
        f"{R.document(f, person, group, cand, open_=ask.link is not None or not own)}"
        f"<div class='ids-two'><div><h3>{'For: a name matches' if yes else 'For'}</h3>"
        f"{R.listed(yes, none)}{''.join(limit(x) for x in R.limits(person, cand))}</div><div>"
        "<h3>Against, or pointing elsewhere</h3>"
        f"{R.listed(no, 'None found in the records searched.')}</div></div>"
        "<div class='k-read ids-foot'><p><b>observed</b> Each record here is read straight from"
        f" the files.{context}</p>{R.ids([*yes, *no], ask.link)}</div></section>{''.join(cards)}"
    )
    if more := total - len(cards):
        left += limit(
            f"{k.count(more, 'more conversation')} with this account"
            f" {'is' if more == 1 else 'are'} not drawn here. Those above are the ones where its"
            " user gives a name, then the longest."
        )
    return left, _closed(page) or _account_answer(f, page, ask, person, group, waiting, draft)


def _own(person: L.Person, group: L.AccountGroup) -> list[str]:
    """The phones stipulated to the person that this is an own account of."""
    return [d for d in dict.fromkeys(group.owner_devices) if d in person.devices]


def _pager(f: Facts, ask: Ask, person: L.Person) -> str:
    """ "Account 1 of 2", with a step to the next one."""
    mine = f.links(person)
    if ask.link is None or len(mine) < 2:
        return ""
    at = next(i for i, x in enumerate(mine) if x.id == ask.link.id)

    def step(to: int, word: str, way: str) -> str:
        if not 0 <= to < len(mine):
            return ""
        group = f.group(mine[to].account_id)
        name = f"{word} account: {group.label if group else mine[to].account_id}"
        href = link(HERE, link=mine[to].id)
        return f"<a class='step' href='{e(href)}' aria-label='{e(name)}'>{icon(way)}</a>"

    parts = (
        step(at - 1, "Previous", "left"),
        f"Account {at + 1} of {len(mine)}",
        step(at + 1, "Next", "right"),
    )
    return f"<span class='k-pager'>{' '.join(x for x in parts if x)}</span>"


def _tier(link_: Link | None, own: list[str]) -> str:
    """Where the link stands and who put it there."""
    if link_ is None:
        if own:
            return ""
        words = (
            "You picked this account and this person together. Nothing ties them until you"
            " confirm it."
        )
    elif not link_.answered:
        words = (
            "<b>inferred</b> Mabillon's code proposed this link because a name matches. It stays"
            " a proposal until you confirm it."
        )
    else:
        origin = (
            "It was tied by hand, not proposed by Mabillon's code."
            if link_.by_hand
            else "Mabillon's code proposed this link because a name matches."
        )
        words = f"{_stands(link_)} {origin}"
    return f"<p class='k-read ids-tier'><span>{words}</span></p>"


def _stands(link_: Link) -> str:
    """An answered link: its tier, the answer, who gave it, when and why."""
    stands = {
        "confirmed": "<b>confirmed</b> by",
        "rejected": "<b>inferred</b> Rejected.",
        "unresolved": "<b>inferred</b> Cannot tell yet.",
    }[link_.status]
    by = f"{typed(records.by(link_.by))}, {e(k.day(link_.at))}"
    reason = link_.reason.strip()
    return f"{stands} {by}" + (f': "{said(reason)}"' if reason else ".")


def _taken(f: Facts, person: L.Person, group: L.AccountGroup) -> str:
    """Who else the account is confirmed for: the audit counts it for each of them."""
    have = [p for p in f.people if p is not person and (x := f.linked(p, group)) and x.counts]
    if not have:
        return ""
    return limit(
        f"<b>This account is confirmed for {k.listed(R.who(f, p) for p in have)} already.</b> A yes"
        f" here counts its messages and calls for {'both' if len(have) == 1 else 'each of them'}.",
        "warn",
    )


def _account_answer(
    f: Facts,
    page: Page,
    ask: Ask,
    person: L.Person,
    group: L.AccountGroup,
    waiting: int,
    draft: Mapping[str, str],
) -> str:
    own = _own(person, group)
    if own and ask.link is None:
        return _column(
            "Nothing to answer",
            f"<p>This is an own account of the {k.listed(value(f.short[d]) for d in own)}. It"
            f" counts as {R.who(f, person)}'s already, by the stipulation on who used that"
            f" phone.</p><p><a href='{e(S.HREF[S.PHONES])}'>See the stipulation</a></p>",
        )
    yes = (
        "Checks count its messages and calls as this person's. Every report lists it as a"
        " limitation: your decision, not a finding."
    )
    if ask.link is not None:
        action, held, needed = "/identity/decide", _hidden(id=ask.link.id), "yes and no"
        kept = draft if draft.get("id") == ask.link.id and draft.get("path") == action else {}
        was = kept.get("status", "")
        choices = [
            _choice("status", "confirmed", "Yes, confirm", yes, was),
            _choice(
                "status",
                "rejected",
                "No, reject",
                "The audit stops searching it for this person.",
                was,
            ),
            _choice(
                "status",
                "unresolved",
                "Cannot tell yet",
                "The audit still searches it for this person. No check counts it as theirs.",
                was,
            ),
        ]
    else:
        action, needed = "/identity/link", "yes"
        held = _hidden(account=group.account_ids[0], person=person.id)
        same = draft.get("account") in group.account_ids and draft.get("person") == person.id
        kept = draft if same and draft.get("path") == action else {}
        was = kept.get("use", "")
        choices = [
            _choice("use", "yes", "Yes, confirm", yes, was),
            _choice(
                "use",
                "no",
                "No, or cannot tell yet",
                "Nothing is recorded, and the account stays as it is.",
                was,
            ),
        ]
    covers = covered_by_name(f.conn, group.account_ids[0])
    what = limit(f"This covers {e(covers)}.") if covers else ""
    return page.form(
        action,
        f"{held}{what}{_choices(choices)}<div class='k-field'><label for='why'>Your reason, in one"
        f" sentence</label><small>Needed for {needed}. The audit log keeps it with your name."
        f"</small><textarea id='why' name='note' rows='2' maxlength='300'{FRESH}>"
        f"{e(kept.get('note', ''))}</textarea>{_refusal(kept)}</div><button type='submit'"
        " class='primary'>Record my answer</button>"
        f"<p class='after'>{_when(f, ask, waiting)}</p>",
        "k-ask",
        HERE,
    )


def _when(f: Facts, ask: Ask, waiting: int) -> str:
    """When the answer counts, and what to do before then."""
    counts = "It counts from the next full audit"
    before = "you run one"
    if f.run is None:
        counts, before = "It applies when you run the audit", "you run it"
    left = waiting if ask.link is not None and not ask.link.answered else waiting + 1
    if left < 2:
        return f"{counts}. You can change it later."
    each = "both accounts" if left == 2 else f"all {left:,} accounts"
    return f"{counts}, so answer {each} before {before}. You can change it later."


# ---- who is this name?


def _name_question(f: Facts, page: Page, name: str, draft: Mapping[str, str]) -> tuple[str, str]:
    """The paragraph that uses the name and the accounts that carry it; then who it is."""
    key = aliases.key(name)
    use = next((u for u in f.names if aliases.key(u.name) == key), None)
    aside = next((s for s in f.aside if aliases.key(s.name) == key), None)
    here = [p for p in f.people if p.id in L.resolves(f.case.persons, name)]
    clash = None if here else person_clash(f.conn, name)
    carries = [] if here else f.carrying(name)
    left = (
        "<section class='k-card ids-q' aria-labelledby='q1'><h2 id='q1'>Who is"
        f" {q(use.name) if use is not None else typed(name)}?</h2>"
        f"<p class='ids-fact'>{_known(f, name, use, aside, here, clash)}</p>"
        "<a class='ids-go' href='#answer'>Go to your answer</a>"
        + _paragraph(f, f.claims_using(name, use))
        + ("" if here else _carrying(f, carries, clash is not None))
        + "</section>"
    )
    if here:
        return left, _column(
            "Nothing to answer",
            '<p>To add another name for someone, open "Add another name" beside them under'
            " People.</p>",
        )
    if closed := _closed(page):
        return left, closed
    kept = draft if draft.get("path") == "/person/add" and draft.get("name") == name else {}
    return left, _name_answer(f, page, name, len(carries), clash is not None, aside, kept)


def _known(
    f: Facts,
    name: str,
    use: L.UnplacedName | None,
    aside: set_aside.SetAside | None,
    here: list[L.Person],
    clash: tuple[str, str] | None,
) -> str:
    """What the page knows of the name."""
    if len(here) == 1:
        if same_text(name).casefold() == same_text(here[0].name).casefold():
            return "This person is on this page already, under People."
        return f"The audit reads this name as {R.who(f, here[0])} already."
    if here:
        whom = k.listed(R.who(f, p) for p in here)
        return (
            f"This name fits {whom}. The audit cannot tell which one a claim means, so it does"
            " not check who it was."
        )
    said_ = []
    if aside is not None:
        by = f"by {typed(records.by(aside.actor))}, {e(k.day(aside.at_utc))}"
        said_.append(f"Set aside as {e(aside.why)}, {by}.")
    if clash is not None:
        same = L.tokens(name)[-1:] == L.tokens(clash[0])[-1:]
        why = "It has the same surname as" if same else "The audit would also read it as"
        said_.append(
            f"{why} {typed(clash[0])}. The audit could not tell the two apart, so this name"
            " cannot be added as a person."
        )
    elif aside is None and use is not None:
        said_.append(
            "The document names this person, and nobody on this page has the name yet. Until you"
            " place it, the audit cannot check what a claim says about them."
        )
    elif aside is None:
        used = "" if f.claims_using(name, None) else ", and no claim uses it"
        said_.append(f"Nobody on this page has this name yet{used}.")
    return " ".join(said_)


def _paragraph(f: Facts, claims: list[L.Claimed]) -> str:
    """The first paragraph that uses the name, whole, and every claim that does."""
    first = f.claim(claims[0].id) if claims else None
    if first is None:
        return ""
    here = [c for c in claims if c.paragraph_id == first.claim.paragraph_id]
    rest = [c for c in claims if c.paragraph_id != first.claim.paragraph_id]
    noun = "This person's claim" if len(here) == 1 else "This person's claims"
    out = (
        f"<div class='ids-doc'>{R.quoted(first)}<p class='k-src k-plain ids-st'>"
        f"{R.titled(f, first)}, {e(first.where)}. {noun}:"
        f" {', '.join(_with_verdict(f, c) for c in here)}</p>"
    )
    if rest:
        out += f"<p class='k-src'>Also named in {_some_claims(f, rest)}.</p>"
    return out + "</div>"


def _with_verdict(f: Facts, claim: L.Claimed) -> str:
    st = f.claim(claim.id)
    verdict = f" {_pill(st)}" if st is not None and st.decision is not None else ""
    return R.claim_link(f, claim) + verdict


def _some_claims(f: Facts, claims: list[L.Claimed]) -> str:
    more = f" and {len(claims) - CLAIMS} more" if len(claims) > CLAIMS else ""
    return ", ".join(R.claim_link(f, c) for c in claims[:CLAIMS]) + more


def _carrying(f: Facts, carries: list[L.Candidate], clash: bool) -> str:
    """The accounts Mabillon would ask about, before the name is added. clash: it cannot be."""
    n = len(carries)
    if not n:
        tie = (
            ""
            if clash
            else " Claims that rest on who this person is stay Unproven unless you tie an account"
            " to them yourself."
        )
        return (
            "<h3>No account on the phones carries a part of this name</h3><p class='ids-none'>What"
            f" was searched stands under People.{tie}</p>"
        )
    rows = [
        f"<li><b>{R.account(c.group)}</b><span>{_carried(c)} {_held(f, c.group)}</span></li>"
        for c in carries
    ]
    are = "account on the phones carries" if n == 1 else "accounts on the phones carry"
    shown, more = _cut(rows, CARRIED)
    out = f"<h3>{n:,} {are} a part of this name</h3><ul class='ids-acc'>{''.join(shown)}</ul>"
    if more:
        out += (
            f"<details class='ids-rest'><summary>{k.count(len(more), 'more account')}</summary>"
            f"<ul class='ids-acc'>{''.join(more)}</ul></details>"
        )
    return out


def _carried(c: L.Candidate) -> str:
    """The names that match: 'Account name and saved contact "Alex".'"""
    by_kind: dict[tuple[str, ...], list[str]] = {}
    for n in names_on(c.group):
        if L.match_level(list(c.person.words), L.tokens(n.text)) is None:
            continue
        # a conversation is most often titled with the contact's name: once is enough here
        kinds = [x for x in n.kinds if x != "conversation title"] or n.kinds
        by_kind.setdefault(tuple(kinds), []).append(f'"{q(n.text)}"')
    out = []
    for kinds, texts in by_kind.items():
        words = k.listed(MANY[x] if len(texts) > 1 else x for x in kinds)
        out.append(f"{words[:1].upper()}{words[1:]} {k.listed(texts)}.")
    if not out:
        user = any(s.kind == "user name" for s in c.support)
        out.append("Its user name holds it." if user else "Its user gives it in a message.")
    return " ".join(out)


def _held(f: Facts, group: L.AccountGroup) -> str:
    """ "21 messages in item1.xlsx, 8 in item2.xlsx." """
    out: list[str] = []
    for file in f.files:
        messages, calls = f.amounts.get((group.key, file.id), (0, 0))
        if messages or calls:
            short = out and messages and not calls
            amount = f"{messages:,}" if short else _amount(messages, calls)
            out.append(f"{amount} in {value(file.name)}")
    return f"{', '.join(out)}." if out else "No message or call was read as from or to it."


def _amount(messages: int, calls: int) -> str:
    each = [(messages, "message"), (calls, "call")]
    return ", ".join(k.count(n, noun) for n, noun in each if n)


def _name_answer(
    f: Facts,
    page: Page,
    name: str,
    carries: int,
    clash: bool,
    aside: set_aside.SetAside | None,
    kept: Mapping[str, str],
) -> str:
    was = kept.get("who", "")
    choices = []
    if not clash:
        asks = "Added with no account."
        if carries == 1:
            asks += " Mabillon then asks about the account that carries the name."
        elif carries:
            asks += f" Mabillon then asks about the {carries:,} accounts, one at a time."
        if f.unnamed_phones:
            asks += " If they used one of the phones, say so on Set up and run instead."
        choices.append(_choice("who", "new", "A person not listed here yet", asks, was))
    if f.people:
        both = "The audit then reads both names as one person."
        choices.append(
            _choice("who", "other", "Another name for someone here", both, was, "w2")
            + "<div class='ids-pick'><label for='w2p'>Who is it?</label>"
            + _select("same_as", _people_options(f, kept.get("same_as", "")), f" id='w2p'{FRESH}")
            + "</div>"
        )
    # The answers from here on tie nothing, so no audit has to run for them: each says so, because
    # the line under the button is about the two above.
    if clash:
        judge = (
            "Set aside, and no verdict changes. The audit does not check who they are, so judge"
            " their claims on the claims' own pages."
        )
        choices.append(_choice("who", "alike", "Someone else", judge, was))
    words = "Set aside, and no verdict changes. For capitalized words such as TARGET PHONE."
    choices.append(_choice("who", "none", "Not a person", words, was))
    if aside is not None:
        back = "Mabillon asks who it is again. No verdict changes."
        choices.append(_choice("who", "back", "Not decided yet", back, was))
    counts = "It counts from the next full audit."
    if f.run is None:
        counts = "It applies when you run the audit."
    elif not f.changes.waiting:
        counts += ' Until that runs, the claims read "Not current".'
    return page.form(
        "/person/add",
        f"{_hidden(name=name)}{_choices(choices)}{_refusal(kept)}<button type='submit'"
        " class='primary'>Save my answer</button>"
        + limit(f"{counts} A full audit can take hours, so answer everything on this page first."),
        "k-ask",
        HERE,
    )


def _people_options(f: Facts, chosen: str = "") -> str:
    """The people as choices, starting on none."""
    known = f.person(chosen) is not None
    return (CHOOSE.replace(" selected", "") if known else CHOOSE) + "".join(
        f"<option value='{e(p.id)}'{' selected' if p.id == chosen else ''}>{value(p.name)}"
        f"{R.apart(f, p)}</option>"
        for p in f.people
    )


# ---------------------------------------------------------------- the people


def _people(f: Facts, page: Page, ask: Ask | None, draft: Mapping[str, str]) -> str:
    out = k.group(
        "People",
        len(f.people),
        "A phone's own accounts count as its user's, by stipulation. Any other account counts as"
        " a person's only after you confirm it.",
        id="people",
    )
    if not f.people:
        return out + (
            "<p class='ids-none'>Nobody yet. Say who used each phone on"
            f" <a href='{e(S.HREF[S.PHONES])}'>Set up and run</a>, and place the names the"
            " document uses.</p>"
        )
    body = "".join(_person(f, page, ask, p, i, draft) for i, p in enumerate(f.people, 1))
    return f"{out}{_table(f, body, 'Person')}"


def _table(f: Facts, body: str, *first: str) -> str:
    """Accounts with the names on them and one column for each file, or one for them all when
    there are many. first: the head of a column before them."""
    heads = [*first, "Account", "Names on it"]
    n = len(f.files)
    if n > FILES:
        heads.append("In each file")
    else:
        for file in f.files:
            phones = k.listed(value(f.short[d]) for d in file.phones)
            heads.append(f"In {value(file.name)}{f'<small>{phones}</small>' if phones else ''}")
    shape = " n1" if n > FILES else f" n{n}"
    return (
        f"<table class='ids-t{'' if first else ' four'}{shape}'><thead><tr>"
        + "".join(f"<th scope='col'>{h}</th>" for h in heads)
        + f"</tr></thead>{body}</table>"
    )


def _span(f: Facts) -> int:
    """The columns beside the person."""
    return 2 + (1 if len(f.files) > FILES else len(f.files))


def _cells(f: Facts, group: L.AccountGroup, link_: Link | None = None) -> str:
    """One account: what it is, the names on it, and how much of it each file holds."""
    names = names_on(group)
    first, more = _cut(names, NAMES)
    shown = ", ".join(q(n.text) for n in first)
    if more:
        shown += (
            f"<details class='ids-more'><summary>{k.count(len(more), 'more name')}</summary>"
            f"<p>{', '.join(q(n.text) for n in more)}</p></details>"
        )
    held = [(x, *f.amounts.get((group.key, x.id), (0, 0))) for x in f.files]
    # a file can list an account and give no record from or to it that could be read as such
    lists, unread = f.held_in(group), "none read as from or to it"
    if len(f.files) > FILES:
        parts = [f"{value(x.name)}: {_amount(m, c)}" for x, m, c in held if m or c]
        none = unread if lists else "none"
        amounts = f"<td class='n{'' if parts else ' no'}'>{'<br>'.join(parts) or none}</td>"
    else:
        amounts = "".join(
            f"<td class='n{'' if m or c else ' no'}'><span class='on'>{value(x.name)}: </span>"
            f"{_amount(m, c) or (unread if x.id in lists else 'none')}</td>"
            for x, m, c in held
        )
    return (
        f"<th scope='row' class='a'>{R.account(group)}{R.copy(f, link_)}</th>"
        f"<td class='nm{'' if names else ' no'}'>{shown or 'none'}</td>{amounts}"
    )


def _person(
    f: Facts, page: Page, ask: Ask | None, person: L.Person, at: int, draft: Mapping[str, str]
) -> str:
    """A person, and a row for each account: the phone's own, then those asked about, each with
    its answer under it."""
    own, links = f.own(person), f.links(person)
    accounts = [[("", _cells(f, g))] for g in own]
    for x in links:
        if (group := f.group(x.account_id)) is None:
            continue
        off = " off" if x.status == "rejected" else ""
        answer = f"<td colspan='{_span(f)}'>{_status(ask, x)}</td>"
        accounts.append([(f"has{off}", _cells(f, group, x)), (f"st{off}", answer)])
    shown, more = _cut(accounts, ACCOUNTS)
    rows = [row for each in shown for row in each]
    if more:
        folded = "".join(_tr(*row) for each in more for row in each)
        rows.append(
            (
                "last",
                f"<td colspan='{_span(f)}'><details class='ids-rest'><summary>"
                f"{k.count(len(more), 'more account')}</summary>"
                f"{_table(f, f'<tbody>{folded}</tbody>')}</details></td>",
            )
        )
    if not links:
        rows.append(("last", f"<td colspan='{_span(f)}'>{_none_found(f, person, bool(own))}</td>"))
    first, *others = rows
    cell = _person_cell(f, page, person, at, len(rows), links, draft)
    return f"<tbody>{_tr(*first, cell)}{''.join(_tr(*row) for row in others)}</tbody>"


def _tr(cls: str, cells: str, first: str = "") -> str:
    return f"<tr{f" class='{cls}'" if cls else ''}>{first}{cells}</tr>"


def _none_found(f: Facts, person: L.Person, own: bool) -> str:
    if own:
        return "No other account found with this name or a part of it."
    none = "No account found with this name or a part of it."
    if person.devices:
        return f"The files list no account as this phone's own. {none}"
    if not f.claims_with(person):
        return none
    return (
        f"{none} Claims that rest on who this person is stay Unproven unless you tie an account"
        " to them, under Other accounts."
    )


def _status(ask: Ask | None, x: Link) -> str:
    """An account's answer, and the way to give or change it."""
    here = ask is not None and ask.link is not None and ask.link.id == x.id
    href = "#q1" if here else link(HERE, link=x.id)
    word = "Change" if x.status in ("confirmed", "rejected") else "Answer it"
    way = f"<a href='{e(href)}'>{word}{' above' if here else ''}</a>"
    if not x.answered:
        return f"<b>inferred</b> Proposed, not confirmed. {way}"
    return f"{_stands(x)} {way}"


def _person_cell(
    f: Facts,
    page: Page,
    person: L.Person,
    at: int,
    rows: int,
    links: list[Link],
    draft: Mapping[str, str],
) -> str:
    set_up = f"<a href='{e(S.HREF[S.PHONES])}'>"
    withdrawn = f.withdrawn.get(person.id)
    if person.devices:
        phones = k.listed(f"the {value(f.phones[d])}" for d in person.devices)
        kind = f"Used {phones}, {set_up}stipulated on Set up and run</a>. Not a finding."
    elif withdrawn is not None:
        kind = (
            f"Was stipulated as the user of the {value(f.phones.get(withdrawn, withdrawn))}. That"
            f" is withdrawn on {set_up}Set up and run</a>."
        )
    elif (before := f.earlier.get(person.id)) is not None:
        phones = k.listed(f"the {value(f.phones[d])}" for d in before)
        kind = (
            f"Was stipulated as the user of {phones or 'a phone no longer in this case'}, until"
            f" another person was named on {set_up}Set up and run</a>."
        )
    else:
        kind = f"Named in the document. Added by {typed(records.by(person.created_by))}."
    claims = f.claims_with(person)
    named = (
        f"Named in {k.count(len(claims), 'claim')}: {_some_claims(f, claims)}"
        if claims
        else "No claim uses this name as the audit reads it (whole name or surname)."
    )
    removable = not person.devices and withdrawn is None and _open_to(page)
    return (
        f"<th scope='rowgroup' rowspan='{rows}' class='p'><h3 id='{e(person.id)}'>"
        f"{R.who(f, person)}</h3><p>{kind}</p><p class='cl'>{named}</p>"
        + _other_names(f, page, person, at, draft)
        + (_remove(page, person, links) if removable else "")
        + "</th>"
    )


def _other_names(f: Facts, page: Page, person: L.Person, at: int, draft: Mapping[str, str]) -> str:
    """The other names the document uses for a person, and the field that sets them."""
    have = f.other_names.get(person.id, [])
    out = f"<p class='cl'>Also called {', '.join(typed(a) for a in have)}.</p>" if have else ""
    if not _open_to(page):
        return out
    kept = draft if draft.get("path") == "/person/aliases" and draft.get("id") == person.id else {}
    form = page.form(
        "/person/aliases",
        f"{_hidden(id=person.id)}<label for='al{at}'>Also called in the document</label>"
        f"<input type='text' id='al{at}' name='aliases' maxlength='600'{FRESH}"
        " placeholder='For example SUBJECT-1, HAL'"
        f" value='{e(kept.get('aliases', ', '.join(have)))}'>{_refusal(kept)}<button"
        " type='submit'>Save names</button><small>As the document writes it. The audit then reads"
        " it as this person. Mabillon does not search the phones for it.</small>",
        "",
        HERE,
        anchor=person.id,
    )
    title = "Change the other names" if have else "Add another name"
    return (
        f"{out}<details class='ids-more'{' open' if kept else ''}><summary>{title}</summary>{form}"
        "</details>"
    )


def _remove(page: Page, person: L.Person, links: list[Link]) -> str:
    if any(x.counts for x in links):
        body = (
            "<p>A person with a confirmed account cannot be removed. Answer no for the account"
            " first.</p>"
        )
    else:
        body = page.form(
            "/person/remove",
            f"{_hidden(id=person.id)}<small>Takes the name off this page, with its other names and"
            " the answers given for it. The audit log keeps a line. A person with a confirmed"
            f" account cannot be removed.</small><button type='submit'>Remove {value(person.name)}"
            "</button>",
            "",
            HERE,
            anchor="people",
        )
    return f"<details class='ids-more'><summary>Remove this person</summary>{body}</details>"


# ---------------------------------------------------------------- what was searched


def _searched(f: Facts) -> str:
    """What an account that is not listed does and does not mean. It stays in view."""
    if not f.files:
        return ""
    n = len(f.files)
    names = [value(x.name) for x in f.files]
    words = (
        "<b>What was searched for these names:</b> saved contacts, account names, one-to-one"
        " conversation titles, printed senders, user names, and messages where the user names"
        f" themselves, in {k.listed(names) if n <= 4 else f'all {n} files'}."
    )
    curated = [value(x.name) for x in f.files if x.fidelity is Fidelity.CURATED_REPORT]
    unknown = [value(x.name) for x in f.files if x.fidelity is Fidelity.UNKNOWN]
    if curated:
        one = len(curated) == 1
        if len(curated) < n:
            which = f"{k.listed(curated)} {'is a curated report' if one else 'are curated reports'}"
        elif one:
            which = "It is a curated report"
        else:
            which = f"{'Both' if n == 2 else f'All {n}'} are curated reports"
        them = "it" if one else "them"
        words += (
            f" {which}: whoever made {them} chose which records went in, so names left out of"
            f" {them} were not searched."
        )
    if unknown:
        words += f" Mabillon cannot tell whether {k.listed(unknown, 'or')} holds every record."
    return limit(f"{words} Not found does not mean there is no such account.")


def _missing(f: Facts, page: Page) -> str:
    """A name the page did not find in the claims. The form reads and records nothing: the page
    then asks who it is, beside the accounts that carry it."""
    out = (
        "<p class='ids-none'>A name that is missing here can be added when the audit ends.</p>"
        if page.busy
        else f"<form method='get' action='{HERE}' class='ids-row'><label class='f wide' for='np'>Is"
        " a name in the document missing here?<input type='text' id='np' name='name' required"
        f" maxlength='{aliases.MAX_LEN}' placeholder='The name as the document prints it'></label>"
        "<button type='submit'>Add person</button></form>"
    )
    if f.aside:
        names = ", ".join(
            f"<a href='{e(link(HERE, name=s.name))}'>{typed(s.name)}</a> ({e(s.why)})"
            for s in f.aside
        )
        out += f"<p class='ids-aside'>Set aside, and asked about no more: {names}.</p>"
    return out


# ---------------------------------------------------------------- the accounts tied to nobody


def _others(f: Facts, page: Page) -> str:
    out = k.group(
        "Other accounts on the phones",
        len(f.others),
        "Tied to nobody. If you know who used one, choose both here: you see the records for and"
        " against before you answer.",
        id="others",
    )
    if not f.case.groups:
        out += "<p class='ids-none'>The files list no account.</p>"
    elif not f.people:
        out += "<p class='ids-none'>An account is tied to a person, so place a name first.</p>"
    else:
        groups = sorted(f.case.groups.values(), key=lambda g: g.label.casefold())
        accounts = CHOOSE + "".join(
            f"<option value='{e(g.account_ids[0])}'>{_option(f, g)}</option>" for g in groups
        )
        out += (
            f"<form method='get' action='{HERE}' class='ids-row'><label class='f wide' for='oa'>"
            f"Account{_select('account', accounts, " id='oa' required")}</label><label class='f'"
            f" for='op'>Person{_select('person', _people_options(f), " id='op' required")}</label>"
            "<button type='submit'>Show the records</button></form>"
        )
    return f"{out}<div class='k-folds ids-in'>{_loose(f)}{_how(page)}</div>"


def _option(f: Facts, group: L.AccountGroup) -> str:
    """ "Phone +12125550111 · Dan P (the Apple iPhone 13's own)"."""
    names = names_on(group)
    phones = [f"the {value(f.short[d])}" for d in dict.fromkeys(group.owner_devices)]
    return (
        value(group.label)
        + (f" · {value(names[0].text)}" if names else "")
        + (f" ({k.listed(phones)}'s own)" if phones else "")
    )


def _loose(f: Facts) -> str:
    """The accounts tied to nobody, in one fold."""
    others = f.others
    n = len(others)
    if not n:
        return ""
    holds = "with their names and how much each file holds"
    title, note = f"All {n:,} accounts, {holds}", ""
    if n == 1:
        title = "The account, with its names and how much each file holds"
    elif n > OTHERS:

        def size(g: L.AccountGroup) -> int:
            return sum(sum(f.amounts.get((g.key, x.id), (0, 0))) for x in f.files)

        largest = {g.key for g in sorted(others, key=size, reverse=True)[:OTHERS]}
        others = [g for g in others if g.key in largest]
        title = f"The {OTHERS} accounts with the most messages and calls, {holds}"
        note = limit(f"The other {n - OTHERS:,} are in the list above, under Account.")
    rows = "".join(f"<tr>{_cells(f, g)}</tr>" for g in others)
    return k.fold(title, f"{_table(f, f'<tbody>{rows}</tbody>')}{note}")


def _how(page: Page) -> str:
    look = "<button type='submit'>Look for accounts again</button>"
    return k.fold(
        "How Mabillon finds accounts for a name, and how to look again",
        "<p>It proposes an account only where the records themselves put a form of the person's"
        " name on it: a saved contact, an account name, the title of a one-to-one conversation,"
        " the sender a report prints, a user name, or a message where the user names themselves. It"
        " compares letters. No AI is used, and nothing is ever merged: a proposal stays a proposal"
        " until you confirm it.</p><p>It looks when you add a person or say who used a phone, not"
        " when you add a file. After adding a file, look again.</p>"
        + (page.form("/identity/look", look, "ids-look", HERE) if _open_to(page) else "")
        + "<p class='k-read'>The code that proposes them: identity-names"
        f" {e(L.PROPOSER_VERSION)}.</p>",
    )
