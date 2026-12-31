"""Step 4 of Set up and run (ui/setup_page.py): who used each phone.

A stipulation the examiner makes, never a finding, and every report lists it as a limitation. The
step puts beside the names what they rest on: the document's own paragraph about the phones, and
how the claims write each person. One button records every name given; a phone may be left without
one, and its checks then come back inconclusive.

The names, and the time zone of a phone whose report records none, are fields of one form that
stands under them, so each field names it (the form attribute). What changes a thing already said is
a form of its own: a withdrawal, a second name, another zone."""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import asdict, dataclass

from core import pipeline
from core.audit import case_events
from core.contracts import Stipulation, StipulationStatus
from core.identity import phone_users
from core.identity.links import (
    UnplacedName,
    claims_naming,
    load_persons,
    resolves,
    unplaced_names,
)
from core.ingest.govdoc import whole_paragraphs
from core.report.fmt import e, q, typed
from core.review import account_names, as_shown, device_names
from core.review.status import claim_names
from core.zones import (
    ZONE_CHANGED,
    device_files,
    given_zones,
    recorded_spans,
    set_aside_zones,
    stated_zone,
)
from ui import parts as k
from ui import records as screen_records
from ui import standing as S
from ui.icons import icon
from ui.pages import Page
from ui.setup_case import Setup, Shown, at, first, on

OF = " form='who'"
NAMES = 6  # the names from the claims listed before "and 3 more"
SHOWN_CLAIMS = 3  # the claims listed beside a name with no person
_CODE = re.compile(r"^(.*\S)\s*(\([^()]*\))$")  # "Apple iPhone 13 (A2482)"


@dataclass(frozen=True)
class Phone:
    id: str
    label: str  # "Apple iPhone 13 (A2482)"
    model: str
    file: str
    source: str
    zone: str  # the time zone its extraction records
    said: Stipulation | None  # who used it, as stated, or as withdrawn
    person: str  # that person's name

    @property
    def used(self) -> bool:
        return self.said is not None and self.said.status == StipulationStatus.CONFIRMED

    @property
    def user(self) -> str:
        """That person's id; "" for a phone nobody was named for."""
        return self.said.person_id if self.said is not None else ""

    @property
    def short(self) -> str:
        """Its name without the maker's code, for a sentence."""
        found = _CODE.match(self.label)
        return found[1] if found else self.label

    @property
    def title(self) -> str:
        """Its name as a heading: the maker's code never breaks from its brackets."""
        found = _CODE.match(self.label)
        if not found:
            return q(self.label)
        return f"{q(found[1])} <span class='su-nb'>{q(found[2])}</span>"


def phones(conn: sqlite3.Connection) -> list[Phone]:
    said = {x.subject_id: x for x in pipeline.load_stipulations(conn)}
    people = dict(conn.execute("SELECT id, name FROM persons"))
    return [
        Phone(
            id,
            str(label or id),
            str(model or ""),
            str(file),
            str(source),
            str(zone or ""),
            said.get(id),
            str(people.get(said[id].person_id, "")) if id in said else "",
        )
        for id, label, model, file, source, zone in conn.execute(
            "SELECT d.id, d.label, d.model, s.file_name, d.source_id, d.timezone FROM devices d"
            " JOIN sources s ON s.id = d.source_id ORDER BY d.id"
        )
    ]


def step(page: Page, conn: sqlite3.Connection, s: Setup) -> Shown:
    each = phones(conn)
    if not each:
        return Shown(
            "import a phone report first",
            "<section class='k-card su-step' aria-label='Who used each phone'><p>The phones come "
            "from the phone reports, and this case has none yet.</p><div class='su-go'>"
            + k.button(at(S.FILES), "Go to step 1: the files", not s.asks_first)
            + "</div></section>",
        )
    empty = [p for p in each if not p.used]
    if not empty:
        says = {1: "the phone has a user", 2: "both phones have a user"}.get(
            len(each), f"all {len(each):,} phones have a user"
        )
    elif len(empty) < len(each):
        says = f"{k.count(len(empty), 'phone')} {'has' if len(empty) == 1 else 'have'} no user yet"
    else:
        says = "say who used " + ("the phone" if len(each) == 1 else "each phone")
    para, seen = _paragraph(conn, each)
    names = _people(conn, unplaced_names(conn, []))  # with nobody known, every name they write
    return Shown(
        says,
        "<section class='k-card su-step su-who' aria-label='Who used each phone'>"
        "<p>Mabillon needs this to test who sent a message. It is a stipulation you make, not a "
        "finding. Every report lists it as a limitation.</p>"
        + ("<p class='su-foot'>Locked while the audit runs.</p>" if s.locked else "")
        + para
        + (_names(names) if empty and not s.locked else "")
        + _device_notes(conn)
        + "".join(_phone(page, conn, s, p, i, bool(empty), each) for i, p in enumerate(each, 1))
        + _after(conn, s, each, empty, seen)
        + _bar(page, s, empty)
        + "</section>"
        + k.folds(_called(page, conn, s, each)),
    )


def fact(conn: sqlite3.Connection) -> str:
    """The step's one line in the list of steps, as HTML."""
    people = users(conn)
    return ", ".join(map(typed, people)) if people else "You state it. It is not a finding."


def users(conn: sqlite3.Connection) -> list[str]:
    """The people stated to have used a phone, each once."""
    return list(dict.fromkeys(p.person for p in phones(conn) if p.used))


def stated_by(p: Phone) -> str:
    """Who said so, as the screen names them. HTML."""
    return typed(screen_records.by(p.said.decided_by)) if p.said is not None else ""


# ---------------------------------------------------------------- what the names rest on


def _written(name: str, text: str) -> str:
    """How the text writes a phone's name, compared as the audit compares it: case and spacing do
    not count, so the phone in item1.xlsx is "Item 1". "" when it does not."""
    chars = [re.escape(ch) for ch in device_names.name_key(name)]
    if not chars:
        return ""
    found = re.search(r"(?<![\w@+])" + r"\s*".join(chars) + r"(?!\w)", text, re.IGNORECASE)
    return " ".join(found[0].split()) if found else ""


def _paragraph(conn: sqlite3.Connection, each: list[Phone]) -> tuple[str, str]:
    """The document's paragraph that names the most phones, whole, and its text ("" with none)."""
    given = device_names.logged_names(conn)

    def named(p: Phone, text: str) -> bool:
        return any(_written(n, text) for n in (p.source, p.label, p.short, *given.get(p.id, ())))

    best, most = None, 0
    for w in whole_paragraphs(conn):
        n = sum(named(p, w.text) for p in each)
        if n > most:
            best, most = w, n
    if best is None:
        return "", ""
    where = best.first.label or f"#{best.first.para_no}"
    return (
        f"<div class='su-para'><h2>What the document says, in paragraph {e(where)}</h2>"
        f"<p class='k-doc su-flow'>{q(best.text)}</p><p class='k-src'>Where a phone was seized "
        "does not show who used it.</p></div>",
        best.text,
    )


def _names(names: list[UnplacedName]) -> str:
    """How the claims write each person: the audit finds a sender by the last name."""
    if not names:
        return ""
    said = [
        f"<b>{q(n.name)}</b> ({k.count(len(n.claim_ids), 'claim') if i == 0 else len(n.claim_ids)})"
        for i, n in enumerate(names[:NAMES])
    ]
    more = f" and {len(names) - NAMES:,} more" if len(names) > NAMES else ""
    return f"<p class='su-names'>Write the last name as the claims do: {', '.join(said)}{more}.</p>"


def _people(conn: sqlite3.Connection, names: list[UnplacedName]) -> list[UnplacedName]:
    """The names without those the examiner said mean a phone, an event or an account: a name in
    capitals is not always a person ("TARGET PHONE", "the SEARCH")."""
    other = [n for x in device_names.logged_names(conn).values() for n in x]
    other += [n for x in account_names.logged_names(conn).values() for n in x]
    other += [ev.name for ev in case_events.stored(conn)]
    known = {key for n in other for key in device_names.keys(n)}
    return [n for n in names if not device_names.keys(n.name) & known]


def unplaced(conn: sqlite3.Connection, but: str = "") -> list[UnplacedName]:
    """The names the claims use for nobody the case knows. but: a text whose names are left out."""
    found = _people(conn, unplaced_names(conn, load_persons(conn)))
    return [n for n in found if not n.matches and not (but and _written(n.name, but))]


def shared(conn: sqlite3.Connection) -> list[UnplacedName]:
    """The names the claims use that fit more than one person here: the audit gives such a name to
    nobody."""
    found = _people(conn, unplaced_names(conn, load_persons(conn)))
    return [n for n in found if n.matches > 1]


def others(conn: sqlite3.Connection) -> list[UnplacedName]:
    """The names in the claims that are nobody's yet, apart from the phones' own users: while a
    phone has none, a name that the document gives beside the phones is likely that user, whom
    this step asks for."""
    each = phones(conn)
    return unplaced(conn, _paragraph(conn, each)[1] if any(not p.used for p in each) else "")


def who_is(conn: sqlite3.Connection, names: list[UnplacedName]) -> str:
    """ "ALEXANDER SOKOLOV, in ¶14.1": the names with no person, and where the claims write them.
    A name with many claims shows the first few."""

    def where(n: UnplacedName) -> str:
        ids = claim_names(conn, list(n.claim_ids))
        more = [f"{len(ids) - SHOWN_CLAIMS:,} more"] if len(ids) > SHOWN_CLAIMS else []
        return e(k.listed([*ids[:SHOWN_CLAIMS], *more]))

    said = [f"<b>{q(n.name)}</b>, in {where(n)}" for n in names[:NAMES]]
    if len(names) > NAMES:
        said.append(f"{len(names) - NAMES:,} more")
    return k.listed(said) if len(said) < 3 else "; ".join(said)


# ---------------------------------------------------------------- a phone


def _phone(
    page: Page,
    conn: sqlite3.Connection,
    s: Setup,
    p: Phone,
    nth: int,
    together: bool,
    each: list[Phone],
) -> str:
    """One phone: what it is and which file it came from, then who used it. together: the form
    under the phones is there to take its time zone, too (_bar)."""
    records = k.count(s.records.get(p.source, 0), "record")
    model = f"<br>{q(p.model)}" if p.model and p.model not in p.label else ""
    zone, control = _zone(page, conn, s, p, together)
    return (
        f"<section class='su-phone' id='dev-{e(p.id)}' aria-labelledby='ph{nth}'>"
        f"<div>{icon('phone')}<div><h2 id='ph{nth}'>{p.title}</h2><small>{q(p.file)} \u00b7 "
        f"{records}{model}<br>{zone}</small></div></div>"
        f"<div>{_user(page, conn, s, p, nth, each) if p.used else _ask(conn, s, p, nth, each)}"
        f"{control}</div>"
        "</section>"
    )


def _refused(s: Setup, p: Phone, form: str, field: str) -> tuple[str | None, str]:
    """What a refused form held in this phone's field, to stand there again, and what was wrong
    with it (ui/setup_forms.py kept). None, "" when no such form came back."""
    if s.draft.get("form") != form:
        return None, ""
    own = s.draft.get(field) if s.draft.get("device") == p.id else None
    wrong = s.draft.get("field") == f"{field}.{p.id}"
    return s.draft.get(f"{field}.{p.id}", own), s.draft.get("why", "") if wrong else ""


def _field(p: Phone, id: str, name: str, of: str = "", kept: str = "", why: str = "") -> str:
    return k.field(
        id,
        f"Used by <span class='vh'>the {q(p.short)} </span>(full name)",
        f"<input type='text' id='{id}' name='{e(name)}' maxlength='120' autocomplete='off'"
        f"{f" value='{e(kept)}'" if kept else ''}{of}>",
        error=e(why),
    )


def _ask(conn: sqlite3.Connection, s: Setup, p: Phone, nth: int, each: list[Phone]) -> str:
    """The field for its user, and who that is when the name did not tell: of the form under the
    phones (_bar)."""
    gone = (
        f"<p class='su-was'>You withdrew {typed(p.person)}.</p>"
        if p.said is not None and p.said.status == StipulationStatus.REJECTED and p.person
        else ""
    )
    if s.locked:
        return f"<p class='muted'>No user stated.</p>{gone}"
    kept, why = _refused(s, p, "/stipulate", "person")
    people = asked(_refused(s, p, "/stipulate", "asked")[0] or "")
    return (
        _field(p, f"u{nth}", f"person.{p.id}", OF, kept or "", why)
        + (_whom(conn, s, p, people, kept or "", each, f".{p.id}", OF) if people else "")
        + _shown(conn, p, f".{p.id}", OF)
        + gone
    )


def _shown(conn: sqlite3.Connection, p: Phone, of: str = "", form: str = "") -> str:
    """The user this page shows, which the form sends back: nobody is named over, or withdrawn in
    place of, somebody it did not show (core/review/as_shown.py)."""
    return f"<input type='hidden' name='user{e(of)}' value='{as_shown.of_user(conn, p.id)}'{form}>"


def to_ask(people: Collection[phone_users.Known]) -> str:
    """Whom a name could mean, as the form carries it, so that a refused form asks the same."""
    return json.dumps([asdict(x) for x in people]) if people else ""


def asked(sent: str) -> tuple[phone_users.Known, ...]:
    """The same as the form sent it back."""
    try:
        return tuple(
            phone_users.Known(
                str(x["person_id"]),
                str(x["name"]),
                tuple(map(str, x["devices"])),
                str(x["here"]),
                tuple(map(str, x["before"])),
                (int(x["nth"][0]), int(x["nth"][1])),
            )
            for x in json.loads(sent)
        )
    except (ValueError, TypeError, LookupError):
        return ()


def _whom(
    conn: sqlite3.Connection,
    s: Setup,
    p: Phone,
    people: Collection[phone_users.Known],
    name: str,
    each: list[Phone],
    of: str = "",
    form: str = "",
) -> str:
    """Who a name is, where it does not tell: one of these people, or another. Nothing is chosen
    beforehand. With the phone's own user alone it is what changes, their name or the person."""
    chosen = _refused(s, p, "/stipulate", "who")[0] or ""
    alone = all(x.here == "confirmed" for x in people)
    choices = [(x.person_id, *_known(x, alone, each)) for x in people]
    stays = p.used and phone_users.holds(conn, p.user)
    choices.append(
        (phone_users.ANOTHER, "Another person", "Whom this case does not have yet.")
        if not alone
        else (
            phone_users.ANOTHER,
            "The person",
            "Someone else used it."
            + (f" What you confirmed for {typed(p.person)} stays with them." if stays else ""),
        )
    )
    return (
        f"<fieldset class='k-choices su-whom'><legend>"
        f"{'What changes?' if alone else f'Who is {typed(name)}?'}</legend>"
        + "".join(
            f"<label><input type='radio' name='who{e(of)}' value='{e(id)}' required"
            f"{' checked' if id == chosen else ''} autocomplete='off'{form}><span><b>{title}</b>"
            f"<small>{means}</small></span></label>"
            for id, title, means in choices
        )
        + f"</fieldset><input type='hidden' name='asked{e(of)}' value='{e(to_ask(people))}'{form}>"
    )


def _known(x: phone_users.Known, alone: bool, each: list[Phone]) -> tuple[str, str]:
    """Somebody the case has or had, as a choice: who, and what choosing them means. HTML."""
    if x.here == "confirmed":
        same = "the same person used this phone."
        if alone:
            return "Only the name", f"{same[0].upper()}{same[1:]}"
        return f"Still {typed(x.name)}", f"Only the name changes: {same}"
    if x.here:
        return typed(x.name), "Whom you withdrew. Only the name changes."
    phones = _apart(each)
    used, before = (
        k.listed([f"the {phones[d]}" for d in of if d in phones]) for of in (x.devices, x.before)
    )
    if used:
        return typed(x.name), f"Who used {used}."
    if before:
        return typed(x.name), f"Named before as the user of {before}{phone_users.which(x)}."
    return typed(x.name), "Already in this case, under People and accounts."


def _apart(each: Iterable[Phone]) -> Mapping[str, str]:
    """Each phone as a sentence names it, with its file where two have one name. HTML."""
    each = list(each)
    many = Counter(p.short for p in each)
    return {p.id: q(p.short) + (f" in {q(p.file)}" if many[p.short] > 1 else "") for p in each}


def _user(
    page: Page, conn: sqlite3.Connection, s: Setup, p: Phone, nth: int, each: list[Phone]
) -> str:
    """Who was stated to have used it, how the claims write them, and how to change it."""
    if p.said is None:
        return ""
    back, of = at(S.PHONES), f"the {q(p.short)}"
    kept, why = _refused(s, p, "/stipulate", "person")
    people = asked(_refused(s, p, "/stipulate", "asked")[0] or "")
    own = phone_users.Known(p.user, p.person, (p.id,), p.said.status.value)
    change = (
        ""
        if s.locked
        else f"<div class='do'><details{' open' if kept is not None else ''}><summary>Change the "
        f"name<span class='vh'> for {of}</span></summary>"
        + page.form(
            "/stipulate",
            f"<input type='hidden' name='device' value='{e(p.id)}'>{_shown(conn, p)}"
            + _field(p, f"u{nth}", "person", kept=kept or "", why=why)
            + _whom(conn, s, p, people or (own,), kept or "", each)
            + "<button type='submit'>Save the name</button>",
            "",
            back,
            f"dev-{p.id}",
        )
        + "</details>"
        + page.form(
            "/stipulation/withdraw",
            f"<input type='hidden' name='id' value='{e(p.said.id)}'>{_shown(conn, p)}"
            f"<button type='submit' class='rm'>Withdraw<span class='vh'> {typed(p.person)} for "
            f"{of}</span></button>",
            "inline",
            back,
            f"dev-{p.id}",
        )
        + "</div>"
    )
    written, n, _alone = named_in_claims(conn, p)
    uses = f"{q(written) if written else 'Named'} in {k.count(n, 'claim')}. " if n else ""
    if not n and conn.execute("SELECT 1 FROM claims LIMIT 1").fetchone() is not None:
        uses = "No claim uses this name. "
    return (
        f"<div class='su-user'><p><b>{typed(p.person)}</b><small>{uses}{_elsewhere(p, each)}"
        f"Stipulated by {stated_by(p)}</small></p>{change}</div>"
    )


def _elsewhere(p: Phone, each: list[Phone]) -> str:
    """Whether the other phones that have a user of this name were this person's too, or somebody
    else's: the examiner said which. HTML."""
    phones = _apart(each)
    others = [x for x in each if x.used and x.id != p.id]
    same = [f"the {phones[x.id]}" for x in others if x.user == p.user]
    alike = [
        f"the {phones[x.id]}"
        for x in others
        if x.user != p.user and phone_users.same_name(x.person, p.person)
    ]
    return (f"Also used {k.listed(same)}. " if same else "") + (
        f"Not the person of that name who used {k.listed(alike)}. " if alike else ""
    )


def named_in_claims(conn: sqlite3.Connection, p: Phone) -> tuple[str, int, bool]:
    """How the claims write the phone's user ("PETROV"), which is how the audit finds them, in how
    many claims, and whether that name is theirs alone in this case."""
    persons = load_persons(conn)
    person = [x for x in persons if p.said is not None and x.id == p.said.person_id]
    named = claims_naming(conn, person[0]) if person else []
    last = p.person.split()[-1] if p.person.strip() else ""
    written = next((w for _id, text in named if (w := _written(last, text))), "")
    return written, len(named), len(resolves(persons, written or p.person)) < 2


def _zone(
    page: Page, conn: sqlite3.Connection, s: Setup, p: Phone, together: bool
) -> tuple[str, str]:
    """The time zone its times are read in, and the way to give one when its report records none.
    A phone that changed zone takes none (core/zones.py)."""
    if p.id in recorded_spans(conn):
        said = f"No time zone can be given. {e(first(ZONE_CHANGED))}."
        if p.id in (aside := set_aside_zones(conn)):
            zone, by, when = aside[p.id]
            said += (
                f" The zone {e(zone)} that {typed(screen_records.by(by))} gave on {e(k.day(when))} "
                "is set aside and not read."
            )
        return "Its times: more than one time zone", k.limit(said)
    unread = p.zone if p.zone and stated_zone(p.zone) is None else ""
    if p.zone and not unread:
        return f"Its times: {e(p.zone)}", ""
    given = given_zones(conn).get(p.id)
    one = together and given is None  # saved with the names, in one press
    kept, why = _refused(s, p, *(("/stipulate", "zone") if one else ("/device/zone", "zone")))
    now = kept if kept is not None else given[0] if given else ""
    field = k.field(
        f"z-{p.id}",
        f"Time zone of <span class='vh'>the {q(p.short)}, </span>this phone",
        f"<input type='text' id='z-{e(p.id)}' name='{f'zone.{e(p.id)}' if one else 'zone'}'"
        f" maxlength='60' autocomplete='off' placeholder='America/New_York' value='{e(now)}'"
        f"{OF if one else ''}>",
        help=(
            f"Its file says {q(unread)}, which Mabillon does not read. "
            if unread
            else "Its report records none. "
        )
        + "Without one, no time range on it can be read.",
        error=e(why),
    )
    # the file this phone is from, as shown: a zone saved once another file took its id is refused
    sha = device_files(conn).get(p.id, "")
    field += (
        f"<input type='hidden' name='{f'file.{e(p.id)}' if one else 'file'}' value='{e(sha)}'"
        f"{OF if one else ''}>"
    )
    form = (
        ""
        if s.locked
        else f"<div class='su-zone'>{field}</div>"
        if one
        else page.form(
            "/device/zone",
            f"<input type='hidden' name='device' value='{e(p.id)}'>{field}"
            "<button type='submit'>Save the time zone</button>",
            "su-zone",
            at(S.PHONES),
            f"dev-{p.id}",
        )
    )
    if given is None:
        if unread:
            return f"Its times: {q(unread)}, a time zone Mabillon does not read", form
        return "Its times: no time zone recorded", form
    by = typed(screen_records.by(given[1]))
    return (
        f"Its times: {e(given[0])}, given by {by}",
        f"<details class='su-more'{' open' if kept is not None else ''}><summary>Change its time "
        f"zone<span class='vh'>: {q(p.short)}</span></summary>{form}</details>"
        if form
        else "",
    )


# ---------------------------------------------------------------- after the phones


def _after(
    conn: sqlite3.Connection, s: Setup, each: list[Phone], empty: list[Phone], seen: str
) -> str:
    """What a phone without a user means, and the names in the claims that are nobody's yet."""
    what = "checks on who sent a message come back inconclusive"
    it = (
        "it" if all(p.zone and stated_zone(p.zone) for p in empty) else "the name"
    )  # beside a field for the time zone
    leave = f"Leave {it} empty" if empty else "Withdraw the name"
    if not s.locked:
        out = f"<p>Not sure, or disputed? {leave}: {what}.</p>"
    else:
        out = f"<p>For a phone with no user, {what}.</p>" if empty else ""
    if both := shared(conn):
        n = len({id for name in both for id in name.claim_ids})
        means = "this claim means" if n == 1 else f"these {n} claims mean"
        out += (
            f"<p>{who_is(conn, both)}, {'fits' if len(both) == 1 else 'each fit'} more than one "
            f"person here. The audit cannot tell which one {means}, so it does not check who it "
            "was.</p>"
        )
    names = unplaced(conn, seen if empty else "")  # as others() has it, its paragraph at hand
    if names:
        whose = {1: "is not this phone's user?", 2: "is neither phone's user?"}.get(
            len(each), "used none of these phones?"
        )
        say = "Say who this is"
        if len(names) > 1:
            whose, say = "used none of these phones?", "Say who they are"
        way = f"<a href='/identities'>{say}</a>"
        if s.locked:
            todo = f"You can {say[0].lower()}{say[1:]} when the audit is done."
        elif s.audited:
            todo = f"{way}, then run the full audit again."
        else:
            todo = f"{way} now: a name added after the audit needs a second audit."
        out += (
            f"<p class='su-you'>{icon('ring')}<span>{who_is(conn, names)}, {whose} {todo}</span>"
            "</p>"
        )
    waits = conn.execute(
        "SELECT COUNT(*) FROM identity_links WHERE status = 'proposed'"
    ).fetchone()[0]
    if waits:
        what = "A link between a person and an account waits" if waits == 1 else (
            f"{waits:,} links between people and accounts wait"
        )  # fmt: skip
        out += (
            f"<p class='su-you'>{icon('ring')}<span>{what} for your decision. "
            "<a href='/identities'>Open People and accounts</a></span></p>"
        )
    return f"<div class='su-after'>{out}</div>" if out else ""


def _bar(page: Page, s: Setup, empty: list[Phone]) -> str:
    """The one button: it records every name given, then goes on."""
    if s.locked:
        return ""
    href, words, _name = s.after(S.PHONES)
    if not empty:
        go = s.onward(S.PHONES)
        return f"<div class='su-go'>{go}</div>" if go else ""
    save = "Save" if s.settled else f"Save and {words}"
    solid = "" if s.asks_first else " class='primary'"
    return page.form(
        "/stipulate",
        ("" if s.settled else on(href)) + f"<button type='submit'{solid}>{e(save)}</button>",
        "su-go",
        back=at(S.PHONES),
    ).replace("<form ", "<form id='who' ", 1)


def _called(page: Page, conn: sqlite3.Connection, s: Setup, each: list[Phone]) -> str:
    """The names the document gives a phone ("TARGET PHONE"), and those the audit reads already."""
    given = device_names.logged_names(conn)
    texts = [w.text for w in whole_paragraphs(conn)]
    known = dict.fromkeys(
        w for p in each if (w := next(filter(None, (_written(p.source, t) for t in texts)), ""))
    )
    out = ""
    if known:
        names = k.listed(f"\u201c{q(n)}\u201d" for n in known)
        out = (
            f"<p>{names} in the document already "
            f"{'means this phone' if len(known) == 1 else 'mean these phones'}.</p>"
        )

    def field(p: Phone) -> str:
        kept, why = _refused(s, p, "/device/names", "names")
        now = kept if kept is not None else ", ".join(given.get(p.id, []))
        return k.field(
            f"n-{p.id}",
            f"Also called: {q(p.short)}",
            f"<input type='text' id='n-{e(p.id)}' name='names.{e(p.id)}' maxlength='400'"
            f" placeholder='TARGET PHONE' autocomplete='off' value='{e(now)}'"
            f"{' disabled' if s.locked else ''}>",
            error=e(why),
        )

    fields = "".join(map(field, each))
    out += (
        f"<div class='su-ev'>{fields}</div>"
        if s.locked
        else page.form(
            "/device/names",
            f"<div class='su-ev'>{fields}</div><button type='submit'>Save the names</button>",
            "",
            at(S.PHONES),
            "names",
        )
    )
    n = sum(len(v) for v in given.values())
    title = (
        "Other names the document gives a phone"
        if n
        else "Does the document call a phone something else, like TARGET PHONE?"
    )
    return k.fold(
        title, out, count=n or None, open=s.draft.get("form") == "/device/names", id="names"
    )


# ---------------------------------------------------------------- checks on the phones themselves


def _digits(number: str) -> str:
    """A phone number compared by its last ten digits (+1 212 555 0111 and 2125550111 match)."""
    d = re.sub(r"\D", "", number)
    return d[-10:] if len(d) >= 10 else ""


def _device_notes(conn: sqlite3.Connection) -> str:
    """Two cheap checks on the phones, as notes, never merges: two reports that list the same
    number as the phone's own (the same handset in two formats, or two handsets that shared a
    SIM), and a document whose phone numbers match none of the phones' own numbers."""
    own: dict[str, set[str]] = {}
    files = dict(
        conn.execute("SELECT d.id, s.file_name FROM devices d JOIN sources s ON s.id = d.source_id")
    )
    for dev, ident in conn.execute(
        "SELECT device_id, identifier FROM accounts WHERE device_id IS NOT NULL"
    ):
        d = _digits(ident or "")
        if d:
            own.setdefault(dev, set()).add(d)
    notes = []
    devs = sorted(own)
    for i, a in enumerate(devs):
        for b in devs[i + 1 :]:
            if own[a] & own[b]:
                notes.append(
                    f"The phones in {q(files.get(a, a))} and {q(files.get(b, b))} list the same "
                    "number as their own. They may be one handset in two report formats (or two "
                    "handsets that shared a SIM). Mabillon keeps them apart: say who used each, "
                    "and choose the same person if they are one phone."
                )
    numbers = {
        _digits(m)
        for (text,) in conn.execute("SELECT text FROM govdoc_paragraphs")
        for m in re.findall(r"\+?\(?\d[\d\s().-]{8,}\d", text or "")
    } - {""}
    mine: Iterable[str] = set().union(*own.values()) if own else set()
    if numbers and mine and not numbers & set(mine):
        notes.append(
            "The government document gives phone numbers, and none of them is a number these "
            "phones list as their own. Check that the reports belong to this case (a number "
            "can also be missing from a report's own accounts)."
        )
    return "".join(k.note(f"<p>{n}</p>") for n in notes)
