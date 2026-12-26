"""What a saved name shows of a person: that a phone keeps a number under it, and nothing else.

"MARCHETTI called PRATHER" says who was called. A phone that keeps a number as "Gil Prather" says
what its owner typed, not who answers it, and a link to a person stays proposed until an expert
confirms it. So a person's name that fits an account only by its saved name, its display name or
its handle waits to be confirmed. A claim that itself speaks of the contact, the account or the
name shown is another thing, and so is a shop, a service or an automated sender: no person is
meant there. A contact entry, in the same way, holds a name and a number: not whose landlord he is
and not that "Skip" is somebody.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from core.audit import claim_terms
from core.audit import claim_who as cw

if TYPE_CHECKING:
    from core.audit.claim_answer import AnswerCheck, Part

_AN_ACCOUNT = (
    r"(?:account|contact|user|user ?name|handle|profile|screen ?name|display ?name|nickname|name"
    r"|login|e-?mail(?: address)?|address|id)"
)
# What stands before a name that the claim itself gives as a label: "the contact SHEP", "saved in
# the TABLET as Cal", "the account ThisIsDFIR", "displaying the name Gio".
_AS_LABEL = re.compile(
    rf"(?:(?<!\bto )(?<!\bnot )(?<!\bin )\b{_AN_ACCOUNT}(?: (?:named|called|of))?"
    r"|\b(?:sav\w+|stor(?:ed|es)|list(?:ed|s)|enter\w+|kept|shown|display\w*|label\w+)\b"
    r"(?:[^.;,]{0,50} (?:as|under))?|\b(?:goes|went|going) by)\W*$",
    re.I,
)
_LABEL_AFTER = re.compile(rf"[\"”]? (?:{_AN_ACCOUNT}|chat|thread|entry)\b", re.I)
_A_HANDLE = re.compile(r"[\d_@]|\w\.\w|^(?!(?:Mc|Mac|Fitz|De|Di|La|Le|Van|O)[A-Z])\w*[a-z][A-Z]")
_NO_PERSON = re.compile(  # a shop, a service, or what somebody is to the phone's owner
    r"\b(?:team|support|service|shop|store|garage|tires?|autos?|motors?|repairs?|plumbing|roofing"
    r"|electric|heating|realty|bank|credit|union|insurance|pharmacy|pizza|restaurant|cafe|diner|bar"
    r"|grill|bakery|deli|salon|barber|hotel|motel|inn|clinic|hospital|dental|church|school|office"
    r"|center|centre|depot|market|rentals?|towing|storage|locksmith|taxi|cab|gym|studio|supply"
    r"|cleaners|laundry|delivery|express|inc|llc|ltd|corp|co|company|alerts?|notifications?|info"
    r"|mom|mum|mama|ma|dad|papa|pop|pops|sis|bro|home|work)\b",
    re.I,
)


def problems(check: AnswerCheck, claim: str, p: Part) -> list[str]:
    """What a part takes from a saved name or a contact entry that neither holds."""
    why = only_saved(check, claim, p) or of_contacts(check, claim, p)
    return [why] if why else []


def only_saved(check: AnswerCheck, claim: str, p: Part) -> str:
    """Why a person's name in a part is not shown, or not what differs: it fits a side only by what
    a phone or an app calls an account that no expert tied to anyone."""
    who, rows = check.who, [r for c in p.records if (r := check.search.row(c.id))]
    if p.finding == "open" or not rows:
        return ""
    for x in who.placed(claim, check._span(claim, p), rows, check._opened, p):
        name = next((n for n in x.named if n.kind == "words"), None)
        if name is None or x.side == cw.NO_SIDE or any(n.kind == "number" for n in x.named):
            continue
        there = [(o, a) for o in who.on(rows) for a in o.of(_side(x)) if _all(x, a)]
        if not there or any(a.tied for _, a in there):
            continue
        o, a = there[0]
        if (
            _is_label(claim, name)
            or _no_person(name.text, a.printed)
            or _of_document(check, claim, name, a, p.why)
        ):
            continue
        said = claim[name.start : name.end].strip('"“” ,.')
        account = f"{o.row.app} {a.printed[0]}"
        asks = (
            f'"confirm": {{"account": "{account}", "person": "{said}", "because":'
            f' "{_pointer(check, o.row, a.printed[0])}"}}'
        )
        how = f"'confirm' with {asks}"
        if p.finding != "shown":
            how = f"give {said!r} a part of its own, {how}, and leave the name out of this part"
        return (
            f"no expert tied {account} to anyone, and a saved name, a display name or a handle does"
            f" not show that it was {said!r}: {how}"
        )
    return ""


def _side(x: cw.Someone) -> str:
    return x.side if x.side in (cw.SENT, cw.GOT) else cw.EITHER


def _all(x: cw.Someone, a: cw.Account) -> bool:
    return all(cw._is(n, a) for n in x.named)


def _is_label(claim: str, name: cw.Piece) -> bool:
    """Whether the claim gives a name as that of an account or a contact, here or elsewhere in it,
    writes it in quotation marks, as a display name, or as a handle."""
    said = claim[name.start : name.end].strip('"“” ,.')
    if _A_HANDLE.search(said) or not re.search(r"[A-Z]", said):
        return True
    for m in re.finditer(rf"(?<!\w){re.escape(said)}(?!\w)", claim, re.I):
        left, right = claim[: m.start()], claim[m.end() :]
        quoted = re.search(r"[\"“]$", left) and not re.search(r"\((?:the )?[\"“]$", left)
        if quoted or _AS_LABEL.search(left[-90:]) or _LABEL_AFTER.match(right):
            return True
    return False


def _no_person(name: str, printed: tuple[str, ...]) -> bool:
    """Whether a name is no person's: a shop's or a service's, or that of a sender whose address is
    a short code or letters alone."""
    code = re.sub(r"[\s+()-]", "", printed[0])
    if re.fullmatch(r"\d{3,6}|[A-Za-z]{3,11}", code) and code.casefold() != name.casefold():
        return True
    return bool(_NO_PERSON.search(name))


def _of_document(check: AnswerCheck, claim: str, name: cw.Piece, a: cw.Account, why: str) -> bool:
    """Whether the document sets the name as the word for this very account or number, not as the
    name of a person it says used it, and the reason says so."""
    label, document = claim[name.start : name.end].strip('"“” ,.'), check.who.document or ""
    if not document or not cw._BY_DOCUMENT.search(why.casefold()) or (
        label.casefold() not in why.casefold() or claim_terms.names_a_person(document, label)
    ):  # fmt: skip
        return False
    held = [*a.digits, *a.printed]
    return any(
        claim_terms.same(v, n)
        for v in claim_terms.given(document, label, check.search.known | {*a.printed}) for n in held
    )  # fmt: skip


def _pointer(check: AnswerCheck, row: Any, ident: str) -> str:
    """What points to somebody: the contact that saves an account, or the name the record shows."""
    for i, name, held in check.conn.execute(
        "SELECT id, name, identifier FROM contacts WHERE device_id = ? ORDER BY id",
        (row.device_id,),
    ):
        a, b = claim_terms.digits(held), claim_terms.digits(ident)
        if name and (held == ident or len(a) > 6 and a == b):
            return f"{i} saves it as {name}"
    return f"what {row.id} shows for it"


# ---------------------------------------------------------------- what a contact entry holds

_A_ROLE = re.compile(rf"\b(?:his|her|their|its|the|an?|\w+['’]s?) (?:[\w-]+ )?(?P<r>{cw._ROLE})\b",
                     re.I)  # fmt: skip


# "her dentist, Hollis Dental": whatever the word is, it says what one is to the other
_BESIDE_A_NAME = re.compile(
    r"\b(?:his|her|their|\w+['’]s?) (?:[\w-]+ ){0,2}?(?!(?:phone|device|tablet|contacts?|list|book"
    r"|numbers?|file|extraction|records?|data|accounts?|entry|entries|name|handset|cellphone)\b)"
    r"(?P<r>[a-z][a-z-]+), (?=[A-Z])"
)


# "Contact-name overlap: ...", "Entries for him": a word that opens a sentence is written with a
# capital whatever it is, and names somebody only where it is itself what the sentence is about
_OPENS_IT = re.compile(r"(?:^|[.;:!?\n]|[\"”])\s*$")
_A_HEADING = re.compile(
    rf"[A-Z][\w-]*(?! (?:{cw._LINKS}|{cw._VERBS['keep']}|{cw._VERBS['use']})\b)(?= [a-z])"
)


def of_contacts(check: AnswerCheck, claim: str, p: Part) -> str:
    """Why a part that rests on contact entries alone is not shown: it says what somebody is to
    somebody, or names a person whom no entry it cites names and no expert tied to its number."""
    ids = [r.id for r in p.records]
    if p.finding != "shown" or not ids or not all(i.startswith("contact:") for i in ids):
        return ""
    rows = [
        (name or "", ident)
        for i in ids
        for name, ident in check.conn.execute(
            "SELECT name, identifier FROM contacts WHERE id = ?", (i,)
        )
    ]
    held = {w for row in rows for x in row for w in cw.words_of(x)}
    blank = re.sub(r"[\"“][^\"“”]*[\"”]", lambda m: " " * len(m[0]), p.words)
    for m in (*_A_ROLE.finditer(blank), *_BESIDE_A_NAME.finditer(blank)):
        if not set(cw.words_of(m["r"])) <= held:
            return (
                f"a contact entry holds a saved name and a number, not what somebody is to"
                f" somebody: {m['r']!r} is a part of its own, open"
            )
    a, b = check._span(claim, p)
    owners = set().union(*(check.search.held_by(i) for i in ids))
    tied = set().union(*(check.search.names_for(n) for _, n in rows))
    for x in check.who.reading(claim).people:
        for n in x.named:
            words = set(cw.words_of(n.text))
            if n.kind == "number" or not a <= n.start < b or not words or words <= held:
                continue
            if n.text.casefold() in owners | tied or _is_term(check, claim, n):
                continue
            if _A_HEADING.match(claim, n.start) and _OPENS_IT.search(claim[: n.start]):
                continue
            said = claim[n.start : n.end].strip('"“” ,.')
            return (
                f"no contact entry it cites names {said!r}, and no expert tied its number to them:"
                " that it is they is open, a part of its own; the saved name and the number can"
                " stay shown"
            )
    return ""


def _is_term(check: AnswerCheck, claim: str, n: cw.Piece) -> bool:
    """Whether a word is one of the document's own for a phone or a number ("the BURNER", "CW-1"),
    and no person's name."""
    label = re.sub(r"^the ", "", claim[n.start : n.end].strip('"“” ,.'), flags=re.I)
    document = check.who.document
    if document and claim_terms.names_a_person(document, label):
        return False
    before = re.search(r"\bthe $", claim[: n.start], re.I) or claim[n.start : n.end] != label
    return bool(before or re.search(r"\d|phone|line|number|device", label, re.I))
