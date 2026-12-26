"""What an examiner is asked to confirm of an account must rest on something.

"Confirm that (646) 555-0104 is QUILL" is a fair question when a record points to him: the account
gives his name, a phone saves it under one that fits, a contact holds it beside a number that is
his, or the document itself says so. "He called that night" points to nobody, and the name of
somebody else points away. Then the part is open.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from core.audit import claim_answer as ca
from core.audit import claim_terms
from core.audit.claim_who import _BY_DOCUMENT, AN_ID
from core.audit.record_search import SearchError
from core.identity.aliases import person_names

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, Part

_NO_NAME = frozenset(  # words of a label or a role, and words that any message holds
    "subject unknown user person contact number account phone the and for from with his her him"
    " mr mrs ms dr agent officer detective defendant"
    " she they that this was are you your not but all man woman out new one two has had".split()
)
_SAYS_WHO = re.compile(  # "its toby", "this is Ada", "thx dez"
    r"\b(?:it'?s|its|this is|i'?m|im|name is|names|here is|thx|thanks|hey|hi|yo) (\w{3,})", re.I
)


def points_nowhere(check: AnswerCheck, p: Part) -> str:
    """Why nothing a part cites points to the person whom an account is to be confirmed as."""
    c, search = p.confirm, check.search
    if c is None or not c.account or not c.person:
        return ""
    why = f"{c.because} {p.why}"
    document = check.who.document
    names = {c.person} | search.names_for(c.person)
    if document:
        given = claim_terms.given(document, c.person, search.known)
        names |= {*given, *claim_terms.also_called(document, c.person)}
        first = rf"\b[A-Z][a-z]+ (?={re.escape(c.person)}(?!\w))"  # "Otto LIND"
        names |= set(re.findall(first, document))
        for n in given:
            names |= search.names_for(n)
    elif _BY_DOCUMENT.search(why.casefold()):
        return ""  # the document is not at hand to look
    said = [set(ca._words(n).split()) - _NO_NAME for n in names]
    for full, aliases in person_names(search.conn).values():  # an expert's other names for them
        if any(x and x <= set(ca._words(n).split()) for x in said for n in (full, *aliases)):
            names = {*names, full, *aliases}
    numbers = {d for n in names if len(d := claim_terms.digits(n)) > 6 and not _LETTER.search(n)}
    asked = claim_terms.digits(c.account)
    if tied := _of_the_number(check, asked):
        # the very number is one that an expert tied, in another app or for its calls
        if tied & {ca._words(n) for n in names}:
            return ""
        return (
            f"an expert tied the number of {c.account!r} to somebody else, so nothing here"
            f" points to {c.person!r}: what they wrote from it once does not make it theirs, and it"
            " is open"
        )
    if document and len(asked) > 6 and asked in numbers:
        if any(claim_terms.same(asked, n) for n in claim_terms.given(document, c.person, ())):
            return ""
    wanted = {w for n in names for w in ca._words(n).split() if not w.isdigit() and len(w) > 2}
    wanted -= _NO_NAME

    cited = [r.id for r in p.records]
    ids = dict.fromkeys([*cited, *(i.rstrip(".") for i in AN_ID.findall(why))])
    about = {i: None for i in ids if _is_of(check, i, c.account)}
    texts = [line for i in about if (line := _line(check, i))]
    texts += [
        search.run(s.search, s.filters).text for s in p.searches
        if s.search in ("members", "contacts")
    ]  # fmt: skip
    # a record of another account counts by a name that the account asked about has too
    has = _letters("\n".join([*texts, *_printed(check, about)]))
    texts += [
        _line(check, i).replace(r.text, " ") if (r := check.search.row(i)) and r.text
        else _line(check, i)
        for i in ids if i not in about and any(n in has for n in _names_shown(check, i))
    ]  # fmt: skip
    prints = [n for n in _printed(check, ids) if _letters(n) in has]
    held = "\n".join([*texts, *prints])
    runs = re.sub(r"[\W_]+", "", held.casefold())
    if any(w in runs if len(w) > 3 else f" {w} " in f" {ca._words(held)} " for w in wanted):
        return ""
    if any(n in re.sub(r"\D", "", x) for n in numbers - {asked} for x in _LONG.findall(held)):
        return ""  # it stands beside a number that is theirs
    short = {w for x in (*prints, *_SAYS_WHO.findall(held))
             for w in ca._words(x).split() if len(w) > 2} - _NO_NAME  # fmt: skip
    if any(w[:3] == x[:3] for w in wanted for x in short if not x.isdigit()):
        return ""  # "Ray" for Raymond, "Toby" for Tobias
    if any(search.held_by(i) & names for i in ids if i not in cited):
        return ""  # a record of that person's own phone
    return (
        f"nothing it cites points to {c.person!r}: name in 'because' the record that gives their"
        " name or a saved name that fits, or what the document says; a saved name of somebody"
        " else, or that a call or a message was made, points to nobody, and then it is open"
    )


def _of_the_number(check: AnswerCheck, number: str) -> set[str]:
    """The names of those whom an expert tied to a full number, in whatever app."""
    if len(number) < 10:
        return set()
    accounts = check.search.names.account_names
    held = [a for a in accounts if check.search.holds_number(a, number)]
    return {ca._words(n) for a in held for n in check.search.names_of(a)}


def _is_of(check: AnswerCheck, i: str, account: str) -> bool:
    """Whether a record says anything of an account: it is on a side, a message names its number,
    or a contact holds it. "Its toby", from another number, says whose that number is."""
    r = check.search.row(i)
    asked, name = claim_terms.digits(account), account.casefold().split(" ")[-1]
    if r is None:
        held = "\n".join(_line(check, x) for x in _beside(check, i))
    elif not r.sides[0] or not r.sides[1]:
        return True  # it does not say who both are
    else:
        idents = [check.search.names.account_names.get(a) for a in (r.sides[0], *r.sides[1]) if a]
        held = "\n".join([r.text, *(x.identifier for x in idents if x)])
        held += "\n" + "\n".join(n for a in (r.sides[0], *r.sides[1]) if a
                                 for n in check.search.shown_as(a))  # fmt: skip
    return bool(
        not held
        or name in held.casefold()
        or len(asked) > 6 and asked in re.sub(r"[^\d\n]", "", held)
    )  # fmt: skip


def _letters(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.casefold())


def _names_shown(check: AnswerCheck, i: str) -> list[str]:
    """The name of a saved contact, or those a record shows for the other side's accounts."""
    if r := check.search.row(i):
        far = [
            a for a in (r.sides[0], *r.sides[1]) if a and not check.search.is_own(a, r.device_id)
        ]
        names = [n for a in far for n in check.search.shown_as(a)]
    else:
        rows = check.conn.execute("SELECT name FROM contacts WHERE id = ?", (i,))
        names = [n for (n,) in rows if n]
    return [x for n in names if len(x := _letters(n)) > 3]


def _beside(check: AnswerCheck, contact: str) -> list[str]:
    """The entries of one saved contact: "contact:x:Contact[7]#2" stands beside its "#1"."""
    head = contact.partition("#")[0]
    rows = check.conn.execute("SELECT id FROM contacts WHERE id = ? OR id LIKE ?",
                              (contact, head.replace("_", "\\_") + "#%"))  # fmt: skip
    return [i for (i,) in rows if i.partition("#")[0] == head] or [contact]


_SAVED = re.compile(  # "saved in the iPHONE as Cal", "stored under the contact name "Liz""
    r"\b(?:saved?|stored?|listed|entered|kept|labell?ed)\b(?: (?!as\b|under\b)[\w.'’()+-]+){0,8}?"
    r",? (?:as|under(?: the)?(?: contact)?(?: name)?(?: of)?),? "
    r"(?:[\"“](?P<q>[^\"“”]+)[\"”]|(?P<n>[A-Z][\w'’]*(?: [A-Z][\w'’]*)*))"
)


def saved_as(check: AnswerCheck, p: Part) -> str:
    """Why the name a phone is said to have saved somebody under is not the one it saved."""
    names = [m["q"] or m["n"] for m in _SAVED.finditer(p.words)]
    if not names or not p.records:
        return ""
    held = [*_printed(check, dict.fromkeys(r.id for r in p.records))]
    held += [_line(check, r.id) for r in p.records if r.id.startswith("contact:")]
    held += [
        check.search.run(s.search, s.filters).text for s in p.searches if s.search == "contacts"
    ]
    printed = f" {' | '.join(ca._words(x) for x in held)} "
    for name in names:
        if f" {ca._words(name)} " not in printed:
            return (
                f"no record it cites shows {name!r} as the name saved there: cite the contact that"
                " has it; another saved name differs"
            )
    return ""


_LETTER = re.compile(r"[^\W\d_]")
_LONG = re.compile(r"\+?\d[\d() .-]{6,}\d")


def _line(check: AnswerCheck, i: str) -> str:
    try:
        return check.search.record(i)
    except SearchError:
        return ""


def _printed(check: AnswerCheck, ids: dict[str, None]) -> list[str]:
    """The names the files print for the accounts on the sides of some records."""
    rows = [r for i in ids if (r := check.search.row(i))]
    return [n for r in rows for a in (r.sides[0], *r.sides[1]) if a
            for n in check.search.shown_as(a)]  # fmt: skip
