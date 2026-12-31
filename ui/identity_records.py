"""What the records and the document say about one account and one person, in words, for People and
accounts (ui/identity_pages.py).

core/identity/links.py finds the records and says which side each is on; this module says each one
in a sentence, once, with every place in the files that holds it. It weighs nothing: a record for
and a record against are worded alike, and what a match does not show is said beside it.

Everything returned is HTML. Names and record text are the source's, so they go through q() or
value(), and the forbidden-word check can tell them from the tool's own words.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from core.audit.checks._common import BY_NAME_ONLY, name_only
from core.identity import aliases
from core.identity import links as L
from core.report.fmt import e, q, value
from core.review.status import ClaimState
from ui import parts as k
from ui import records
from ui.icons import icon
from ui.identity_facts import Facts, Link, Name, names_on, same_text
from ui.pages import link

HERE = "/identities"
SHOWN = 3  # records on one side of a question in view, when there are more than one more
CITED = 4  # claims named in the line under the document's paragraph

ANSWERED = {
    "confirmed": "confirmed",
    "rejected": "rejected",
    "unresolved": "cannot tell yet",
}


# ---------------------------------------------------------------- small words


def limit(words: str, mark: str = "info") -> str:
    """parts.limit as a paragraph, which is what a sentence between other sentences is."""
    return f"<p class='k-limit'>{icon(mark)}<span>{words}</span></p>"


def who(f: Facts, person: L.Person) -> str:
    """A person's name, with what tells them apart from somebody else of the same name."""
    return q(person.name) + apart(f, person)


def apart(f: Facts, person: L.Person) -> str:
    if aliases.key(person.name) not in f.shared_names:
        return ""
    if person.devices:
        return f" (the {k.listed(value(f.short[d]) for d in person.devices)}'s user)"
    if (phone := f.withdrawn.get(person.id)) is not None:
        return f" (withdrawn as the {value(f.short.get(phone, phone))}'s user)"
    if (before := f.earlier.get(person.id)) is not None:
        phones = k.listed(f"the {value(f.short[d])}" for d in before)
        return f" ({phones}'s earlier user)" if phones else " (an earlier phone's user)"
    return " (named in the document)"


def copy(f: Facts, link_: Link | None) -> str:
    """The file of the copy of an account a link is about, where the person is tied to more than
    one copy of it: " in item2.xlsx"."""
    group = f.group(link_.account_id) if link_ is not None else None
    person = f.person(link_.person_id) if link_ is not None else None
    if link_ is None or group is None or person is None:
        return ""
    if sum(x.account_id in group.account_ids for x in f.links(person)) < 2:
        return ""
    return f" in {value(f.sources.get(f.case.account_refs[link_.account_id][0])[0])}"


def account(group: L.AccountGroup) -> str:
    """An account's app and identifier, the identifier as the file's text. One known only by a
    name says so, as AccountGroup.label does."""
    only = BY_NAME_ONLY if name_only(group.key) else ""
    return f"{value(group.app)} {q(group.identifier)}{only}"


def asks(link_: Link | None, group: L.AccountGroup, person: L.Person) -> str:
    """The address of the question about an account and a person."""
    if link_ is not None:
        return link(HERE, link=link_.id)
    return link(HERE, account=group.account_ids[0], person=person.id)


def files(f: Facts, ids: Iterable[str]) -> list[str]:
    """The names of these files, in the page's order."""
    held = set(ids)
    return [value(x.name) for x in f.files if x.id in held]


def place(f: Facts, source_id: str, locator: str) -> str:
    """Where a record is in its file: "item1.xlsx, Chats sheet, row 938"."""
    file = value(f.sources.get(source_id)[0])
    sheet = f.sources.sheet(source_id, locator)
    if sheet is None:
        return f"{file}, <span class='mono'>{e(locator)}</span>"
    return f"{file}, {value(sheet)} sheet, row {e(locator.rpartition('!')[2])}"


def claim_link(f: Facts, claim: L.Claimed) -> str:
    return f"<a href='{e(link('/claim', id=claim.id))}'>{value(f.claim_name(claim))}</a>"


# ---------------------------------------------------------------- the account, by its files


def shows(f: Facts, group: L.AccountGroup) -> str:
    """The names each file gives the account, and whose phone's own account it is."""
    sure = {s.source_id for n in names_on(group) for s in n.seen if not s.note}
    by_names: dict[tuple[str, ...], list[str]] = {}
    for file in f.files:
        if file.id not in f.held_in(group) | sure:
            continue
        listed = tuple(
            f"<b>{q(n.text)}</b> ({k.listed(kinds)})"
            for n in names_on(group)
            if (kinds := _kinds_in(n, file.id))
        )
        by_names.setdefault(listed, []).append(file.id)
    out = []
    for listed, ids in by_names.items():
        many = len(ids) > 1
        if many and len(ids) == len(f.files):
            which = "Both files" if len(ids) == 2 else f"All {len(ids)} files"
        else:
            which = k.listed(files(f, ids))
        verb = ("show" if many else "shows") if listed else ("give" if many else "gives")
        out.append(f"{which} {verb} it {f'as {k.listed(listed)}' if listed else 'no name'}.")
    for d in dict.fromkeys(group.owner_devices):
        out.append(f"It is an own account of the {value(f.phones[d])}.")
    return " ".join(out)


def _kinds_in(name: Name, source_id: str) -> list[str]:
    """How one file gives a name, but for a contact that may be for another app."""
    seen = tuple(s for s in name.seen if s.source_id == source_id and not s.note)
    return Name(name.text, seen).kinds


# ---------------------------------------------------------------- what the document says


def document(
    f: Facts, person: L.Person, group: L.AccountGroup, cand: L.Candidate, open_: bool
) -> str:
    """The document's paragraph the question comes from, whole, and, while it can be answered
    (open_), what a yes does not decide."""
    stated = set(L.claims_stating(f.case, cand))
    claims = f.in_order(c for c in f.case.claims if c.id in stated)
    does = "claims this in"
    if claims:
        names = k.listed([value(f.claim_name(c)) for c in claims], "or")
        still = "that claim still needs" if len(claims) == 1 else "those claims still need"
        warn = f"Confirming it here does not decide {names}: {still} records you accept there."
    else:
        claims, does = _naming(f, person, group)
        warn = "Your answer here decides no claim."
    warned = limit(f"<b>Confirm only what the records show.</b> {warn}", "warn") if open_ else ""
    first = f.claim(claims[0].id) if claims else None
    if first is None:
        none = "No claim uses this name as the audit reads it (whole name or surname)."
        return f"<div class='ids-doc'>{limit(none)}{warned}</div>"
    source = f"{titled(f, first)} {does} {_cited(f, claims)}."
    return f"<div class='ids-doc'>{quoted(first)}<p class='k-src'>{source}</p>{warned}</div>"


def _naming(f: Facts, person: L.Person, group: L.AccountGroup) -> tuple[list[L.Claimed], str]:
    """The claims that write the account, and what the document does with it there. One that ties
    it to another account asked about this person comes first; with none that writes it, the first
    claim that names the person."""
    writes = [(c, w) for c in f.in_order(f.case.claims) if (w := L.written_in(group, c.text))]
    near = [g for x in f.links(person) if (g := f.group(x.account_id)) and g is not group]
    for claim, written in writes:
        for g in near if claim.claim_type == "identity" else ():
            if other := L.written_in(g, claim.text):
                return [claim], f"ties this {_noun(written)} to {q(other)} in"
    if writes:
        return [c for c, _ in writes], f"names this {_noun(writes[0][1])} in"
    named = f.claims_with(person)[:1]
    return named, f"does not name this account. It names {who(f, person)} in"


def _noun(written: str) -> str:
    """What the document calls the account by: a phone number, or a name or an id."""
    digits = sum(ch.isdigit() for ch in written)
    return "number" if digits >= 10 or (written.startswith("+") and digits >= 7) else "account"


def titled(f: Facts, st: ClaimState) -> str:
    """The document a claim is from: by its title where the case holds more than one."""
    if len(set(f.documents.values())) < 2:
        return "The government's document"
    return q(f.documents.get(st.claim.paragraph_id, "The government's document"))


def quoted(st: ClaimState) -> str:
    return f"<p class='k-doc'>{q(st.paragraph_text or st.claim.text)}</p>"


def _cited(f: Facts, claims: list[L.Claimed]) -> str:
    """ "C18, page 3, paragraph 14", with the claims of one paragraph together."""
    at: dict[str, list[str]] = defaultdict(list)
    for c in claims[:CITED]:
        st = f.claim(c.id)
        at[st.where if st else ""].append(claim_link(f, c))
    out = [f"{k.listed(links)}, {e(where)}" for where, links in at.items()]
    if len(claims) > CITED:
        out.append(k.count(len(claims) - CITED, "more claim"))
    return "; ".join(out)


# ---------------------------------------------------------------- the records for and against


@dataclass
class Record:
    """One thing the records say, with every place that says it."""

    head: str  # the name, the message or the account
    says: str  # a sentence
    named: str  # how the list of record ids calls it
    under: list[str] = field(default_factory=list)  # who sent it, where it is
    ids: list[str] = field(default_factory=list)  # plain text


def listed(found: list[Record], empty: str) -> str:
    """The first records of a side in view, the rest in a fold: every record is on the page."""
    if not found:
        return f"<p class='ids-none'>{empty}</p>"
    rows = [
        f"<li>{r.head}<p>{r.says}</p>"
        + (f"<small>{'<br>'.join(r.under)}</small>" if r.under else "")
        + "</li>"
        for r in found
    ]
    if len(rows) <= SHOWN + 1:
        return f"<ul class='ids-sig'>{''.join(rows)}</ul>"
    more = k.count(len(rows) - SHOWN, "more record")
    return (
        f"<ul class='ids-sig'>{''.join(rows[:SHOWN])}</ul><details class='ids-rest'><summary>"
        f"{more}</summary><ul class='ids-sig'>{''.join(rows[SHOWN:])}</ul></details>"
    )


def support(f: Facts, person: L.Person, group: L.AccountGroup, cand: L.Candidate) -> list[Record]:
    """The records that put the name on the account. One name from several places is one record."""
    by_text: dict[str, list[L.Signal]] = defaultdict(list)
    for s in cand.support:
        if s.kind != L.INTRO:
            by_text[same_text(s.quote)].append(s)
    unsure = {(n.record_id, n.kind) for n in group.names if n.note}
    out = []
    for text, signals in by_text.items():
        says = f"{_kinds(f, signals)}. {_match(person, text)}"
        if all((s.record_id, s.kind) in unsure for s in signals):
            says += " The contact list does not say which app that is for."
        out.append(_name(f, text, says, signals))
    return out + [_introduced(f, person, s) for s in cand.support if s.kind == L.INTRO]


def against(f: Facts, person: L.Person, group: L.AccountGroup, cand: L.Candidate) -> list[Record]:
    """What weighs against the link: whose phone it is an own account of, how its user names
    themselves, its other names, and the other accounts that carry the name."""
    by_kind: dict[str, list[L.Signal]] = defaultdict(list)
    for s in cand.against:
        by_kind[s.kind if s.kind in (L.OWNER, L.INTRO, L.RIVAL) else ""].append(s)
    out = []
    for s in by_kind[L.OWNER]:
        user = f.person(f.case.stipulated.get(s.about, ""))
        whose = who(f, user) if user is not None else "someone else"
        phone = value(f.phones[s.about])
        says = f"This is an own account of the {phone}, stipulated as the phone of {whose}."
        head = f"<span class='nm'>{account(group)}</span>"
        at = [place(f, s.source_id, s.locator)]
        out.append(Record(head, says, q(group.label), at, [s.record_id]))
    out += [_introduced(f, person, s) for s in by_kind[L.INTRO]]
    for text in dict.fromkeys(same_text(s.quote) for s in by_kind[""]):
        # core keeps one record for each other name: the page gives every place that holds it
        seen = [n for n in group.names if same_text(n.text) == text]
        out.append(_name(f, text, _other_name(f, group, seen), seen))
    return out + [_rival(f, person, s) for s in by_kind[L.RIVAL]]


def _name(f: Facts, text: str, says: str, held: list[L.Signal] | list[L.Seen]) -> Record:
    places = list(dict.fromkeys(place(f, s.source_id, s.locator) for s in held))
    ids = list(dict.fromkeys(s.record_id for s in held))
    return Record(f"<span class='nm'>{q(text)}</span>", says, q(text), places, ids)


_NAMED = {
    "account name": "the account name",
    "saved contact": "the saved contact",
    "thread title": "the title of the conversation",
    "printed sender": "the sender the report prints",
    "user name": "the user name",
}


def _kinds(f: Facts, signals: list[L.Signal] | list[L.Seen]) -> str:
    """What holds a name: "The account name in both files", "The account name, the saved contact
    and the title of the conversation"."""
    kinds = [words for kind, words in _NAMED.items() if any(s.kind == kind for s in signals)]
    held = {s.source_id for s in signals}
    where = ""
    if len(kinds) == 1 and len(held) > 1:
        if len(held) < len(f.files):
            where = f" in {k.listed(files(f, held))}"
        else:
            where = " in both files" if len(held) == 2 else f" in all {len(held)} files"
    text = k.listed(kinds)
    return text[:1].upper() + text[1:] + where


def _match(person: L.Person, text: str) -> str:
    """How a name on the account matches: 'Its "alex" is a short form of ALEXANDER.'"""
    words = L.tokens(text)
    level = L.match_level(list(person.words), words)
    if level is None:
        return ""
    if level is L.Level.FULL:
        return "It holds the full name."
    first = person.words[0]
    word = person.words[-1] if level is L.Level.SURNAME else first
    if level is L.Level.SHORT:
        word = next(w for w in words if L.match_level([first], [w]) is not None)
    seen = L.as_written(text, word)
    lead = f'"{q(seen)}"' if seen == same_text(text) else f'Its "{q(seen)}"'
    written = q(L.as_written(person.name, first))
    form = {
        L.Level.SHORT: f"a {'short' if len(word) < len(first) else 'longer'} form of {written}",
        L.Level.FIRST: "the first name",
        L.Level.SURNAME: "the surname",
        L.Level.NAME: "the name",
    }[level]
    return f"{lead} is {form}."


def _other_name(f: Facts, group: L.AccountGroup, seen: list[L.Seen]) -> str:
    if any(s.kind != "saved contact" for s in seen):
        return f"{_kinds(f, seen)}."
    says = f"Saved contact for {value(group.identifier)}."
    if all(s.note for s in seen):
        says += " The contact list does not say which app that is for."
    return says


def _introduced(f: Facts, person: L.Person, s: L.Signal) -> Record:
    """A message whose sender names themselves."""
    says = f'The account\'s user gives the name "{q(s.given)}"'
    given = L.tokens(s.given)
    level = L.match_level(list(person.words), given[:1])
    if len(given) > 1 and level in (L.Level.FIRST, L.Level.SHORT) and given[-1] != person.words[-1]:
        says += ": the same first name, a different surname"
    two = records.two_texts(s.quote, True)
    return Record(
        f"<span class='msg'>{q(s.quote)}</span>",
        f"{says}.{f' {e(two)}' if two else ''}",
        q(s.quote),
        [_sent(f, s.record_id), place(f, s.source_id, s.locator)],
        [s.record_id],
    )


def _sent(f: Facts, message_id: str) -> str:
    """Who sent a message and when, on the phone's clock: "Sent by 5551234, Feb 20, 2026,
    7:02:11 PM EST (America/New_York)"."""
    line = records._lines(f.conn, [message_id], f.sources)[0]
    device, sender = f.conn.execute(
        "SELECT t.device_id, a.identifier FROM messages m JOIN threads t ON t.id = m.thread_id"
        " LEFT JOIN accounts a ON a.id = m.sender_account_id WHERE m.id = ?",
        (message_id,),
    ).fetchone()
    by = f"Sent by {value(sender)}" if sender else "Sender unknown"
    r = records.reading(line.local)
    if r is None:
        return f"{by}, time unknown"
    zone = f.sources.zones.get(device or "")
    clock = e(zone.key) if zone is not None else "this phone's time zone is unknown"
    return f"{by}, {e(r.date)}, {e(r.clock)} ({clock})"


def _rival(f: Facts, person: L.Person, s: L.Signal) -> Record:
    """Another account that carries the name at least as well."""
    group = f.group(s.about)
    at = [place(f, s.source_id, s.locator)]
    if group is None:
        return Record(f"<span class='nm'>{q(s.quote)}</span>", "", q(s.quote), at, [s.record_id])
    levels = [
        (level, n)
        for n in names_on(group)
        if (level := L.match_level(list(person.words), L.tokens(n.text))) is not None
    ]
    if levels:
        best, name = max(levels, key=lambda x: x[0])
        what = {
            L.Level.SHORT: f"a {'short' if _shorter(person, name.text) else 'longer'} form of this"
            " first name",
            L.Level.FIRST: "this first name",
            L.Level.SURNAME: "this surname",
            L.Level.NAME: "this name",
            L.Level.FULL: "this full name",
        }[best]
        says = f'Another account with {what}: "{q(name.text)}".'
    else:
        says = "Another account whose user name or messages give this name."
    tied = f.linked(person, group)
    if tied is not None and tied.answered:
        says += f" Your answer: {ANSWERED[tied.status]}."
    says += f" <a href='{e(asks(tied, group, person))}'>See its records</a>"
    head = f"<span class='nm'>{account(group)}</span>"
    return Record(head, says, q(group.label), at, [s.record_id])


def _shorter(person: L.Person, text: str) -> bool:
    """Whether a name holds a short form of the person's first name, not a longer one."""
    first = person.words[0]
    return any(L.match_level([first], [w]) and len(w) < len(first) for w in L.tokens(text))


def limits(person: L.Person, cand: L.Candidate) -> list[str]:
    """What the match does not show. It stays in view beside the records it limits."""
    letters = (
        "Mabillon compares letters only. A nickname, another spelling or another alphabet lands"
        " under Against too."
    )
    names = [s.quote for s in cand.support if s.kind != L.INTRO]
    levels = {L.match_level(list(person.words), L.tokens(x)) for x in names}
    if not cand.support:
        return [letters]
    first, last = (q(L.as_written(person.name, w)) for w in (person.words[0], person.words[-1]))
    if L.Level.FULL in levels or len(names) < len(cand.support):  # or the user gives the name
        only = "A name on an account does not show who used it."
    elif len(person.words) == 1:
        only = "The document gives one word, and other people can go by it."
    elif levels == {L.Level.SURNAME}:
        only = f"Only the surname matches. No name on this account holds {first}."
    elif L.Level.SURNAME in levels:
        only = "The first name and the surname match in different names, never together in one."
    else:
        part = "the first name"
        if L.Level.FIRST not in levels:
            short = any(_shorter(person, x) for x in names)
            part = f"a {'short' if short else 'longer'} form of the first name"
        only = f"Only {part} matches. No name on this account holds {last}."
    return [only, letters]


def ids(found: list[Record], link_: Link | None) -> str:
    """The ids of every record above, in one fold."""
    pairs = [(r.named, ", ".join(e(x) for x in r.ids)) for r in found if r.ids]
    if link_ is not None:
        pairs.append(("The link", e(link_.id)))
    if not pairs:
        return ""
    rows = "".join(f"<dt>{name}</dt><dd>{each}</dd>" for name, each in pairs)
    return f"<details><summary>Record ids</summary><dl>{rows}</dl></details>"
