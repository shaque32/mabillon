"""The people a part of a claim names whom nothing in the case ties to the records it rests on
(core/contracts.ClaimPart.untied_people, for rule 5 of core/audit/rules.py).

A document names people the case does not hold: "CW-1", "the BUYER", "the FENCE". No record says
who that is, so a record can match every other detail and still not be theirs. Code reads every
name from the claim's own words and the document, and the rule then keeps such a part from
carrying a verdict until an expert ties the name to an account or a phone.

What counts as a name here: a person of the case (name, surname, an alias an expert recorded), a
name an expert gave a number or an account, a term the document defines in quotes and
parentheses, and any word the claim writes in capitals, in any alphabet. It leaves out what the case
records as a phone or an event, apps, common abbreviations, and terms that end in a word for a thing
("SEARCH", "KEDZIE YARD"). An unknown word in capitals counts as a person: that only holds a verdict
back.
A name in ordinary letters that the case does not know ("Toby") is not seen here.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections.abc import Collection

from core.audit import case_events
from core.audit.rules import CAPITALS, INITIALS
from core.identity import aliases
from core.review import account_names, device_names

VERSION = "0.1.0"

_QUOTED = re.compile(r"[\"“]([^\"“”]+)[\"”]")
# (the "BUYER"), ("CW-1"), ("DIAZ" or "SUBJECT-2"), (hereinafter, "the FENCE")
_DEFINES = re.compile(
    r"\((?:(?:the|a/k/a|aka|hereinafter|collectively|or|and|also|referred to as|,|\s)*"
    r"[\"“][^\"“”().!?]{1,60}[\"”][\s,]*)+\)",
    re.I,
)
_CAPITALS = re.compile(
    rf"(?<![\w@#.-])(?:{INITIALS}|{CAPITALS}(?:[-'’#](?:{CAPITALS}|\d+))*)(?![\w@])"
)
_NUMBERED = re.compile(  # "Individual-1", "Witness 2", "Person A"
    r"\b(?:subject|individual|person|victim|witness|target|defendant|source|suspect|informant"
    r"|co-?conspirator|agent|officer|buyer|seller|minor|associate|customer|male|female)"
    r"(?:[ -]?#? ?\d+|[ -][A-Z])\b",
    re.I,
)
_UNNAMED = re.compile(  # a person the document keeps unnamed
    r"\b(?:informant|co-?conspirator|(?:confidential|cooperating|undercover|unindicted"
    r"|unidentified|unknown) (?:\w+ )?(?:source|witness|defendant|officer|agent|employee"
    r"|individual|person|man|woman|male|female|buyer|seller|caller))\b",
    re.I,
)
# an account's id ("HE4RT9WW"); a word with a number after it is a role ("HAULER1", "DEALER2")
_ID = re.compile(r"(?=[A-Z]*\d)(?![A-Z]+\d{1,3}[A-Z]?$)[A-Z0-9]{6,}")
_NOT_PEOPLE = frozenset(
    "id ids sms mms rcs utc gmt est edt cst cdt mst mdt pst pdt et ct mt pt am pm gps pin url usb"
    " sim imei vin ip us usa tv pdf jpg png gif ok and or the of".split()
)
# the last word of a term that names a thing, a place or an event
_THINGS = frozenset(
    "phone phones device devices computer tablet laptop number line account accounts email address"
    " chat group site yard shop store house residence apartment garage unit locker warehouse lot"
    " premises location vehicle car truck van boat search stop arrest seizure recovery transfer"
    " surveillance theft thefts burglary burglaries robbery robberies shooting fire meeting trip"
    " period dates investigation offense offenses".split()
)


def _defined(conn: sqlite3.Connection) -> set[str]:
    """Every term the case's documents define in quotes and parentheses."""
    return {
        " ".join(q.split())
        for (text,) in conn.execute("SELECT text FROM govdoc_paragraphs")
        for d in _DEFINES.findall(text)
        for q in _QUOTED.findall(d)
    }


def _is_thing(term: str) -> bool:
    last = aliases.key(term).split()[-1:]
    return bool(last) and last[0].rstrip("0123456789") in _THINGS  # "PHONE1"


def named(conn: sqlite3.Connection, words: str) -> list[tuple[str, str | None, str | None]]:
    """(the name as written, person id, identifier) for each name a part's own words give, in
    order: a person of the case, a number or account an expert named, or neither. What stands in
    double quotes is the record's, unless it is a term in parentheses."""
    words = unicodedata.normalize("NFC", words)  # as aliases.spans counts its places
    own = _QUOTED.sub(lambda m: '"' * len(m[0]), words)
    for d in _DEFINES.finditer(words):  # (the "BUYER") names the BUYER
        own = own[: d.start()] + re.sub(r"[\"“”]", " ", d[0]) + own[d.end() :]
    spans: list[tuple[int, int, str | None, str | None]] = []
    clear: list[tuple[int, int]] = []  # a phone or an event: no person

    def find(term: str) -> list[tuple[int, int]]:
        return [s for f in {term, aliases.without_the(term)} for s in aliases.spans(f, own)]

    for pid, (full, also) in aliases.person_names(conn).items():
        for term in (full, *also):
            spans += [(*s, pid, None) for s in find(term)]
        last = full.split()[-1:]
        if last and len(full.split()) > 1:  # a surname alone, never the word in lower case
            spans += [(s, e, pid, None) for s, e in find(last[0]) if own[s].isupper()]
    for ident, names in account_names.logged_names(conn).items():
        spans += [(*s, None, ident) for n in names for s in find(n)]
    for names in device_names.logged_names(conn).values():
        clear += [s for n in names for s in find(n)]
    clear += [s for x in case_events.stored(conn) for s in find(x.name)]
    known = clear + [(s, e) for s, e, *_ in spans]

    def new(s: int, e: int) -> bool:
        """Not a part of a name already known, nor of a handle ("orlov.detailing")."""
        return not (
            any(a < e and s < b for a, b in known)
            or re.match(r"@|[._]\w", own[e:])
            or re.search(r"\w[._]$|@$", own[:s])
        )

    for term in _defined(conn):
        if not _is_thing(term):
            spans += [(s, e, None, None) for s, e in find(term) if new(s, e)]
    for rx in (_NUMBERED, _UNNAMED):
        spans += [(*m.span(), None, None) for m in rx.finditer(own) if new(*m.span())]
    runs: list[list[int]] = []  # "KEDZIE YARD" is one term
    for m in _CAPITALS.finditer(own):
        if len(m[0]) < 2 or not new(*m.span()):
            continue
        if runs and own[runs[-1][1] : m.start()].isspace():
            runs[-1][1] = m.end()
        else:
            runs.append([*m.span()])
    apps = {aliases.key(n or "") for (n,) in conn.execute("SELECT DISTINCT app FROM accounts")}
    for s, e in runs:
        if aliases.key(own[s:e]) in apps:  # "LINE"
            continue
        left = [w for w in own[s:e].split() if w.casefold().replace(".", "") not in _NOT_PEOPLE]
        # "HE4RT9WW" is an account's id, not a name
        if not _is_thing(own[s:e]) and not all(_ID.fullmatch(w) for w in left):
            spans.append((s, e, None, None))
    outer = [
        x for x in spans if not any(o[0] <= x[0] and x[1] <= o[1] and o[:2] != x[:2] for o in spans)
    ]
    outer.sort(key=lambda x: (x[0], x[2] or "~", x[3] or "~"))
    return list(dict.fromkeys((own[s:e], pid, ident) for s, e, pid, ident in outer))


def untied_people(
    conn: sqlite3.Connection, words: str, tied: Collection[str], accounts: Collection[str]
) -> tuple[str, ...]:
    """The names in a part's words that nothing an expert recorded ties to its records. tied: the
    people an expert tied to an account or a phone on those records; accounts: the accounts on
    them. A name an expert gave a number means that number only, so it must be on the records."""
    out = []
    for name, pid, ident in named(conn, words):
        if pid is not None:
            ok = pid in tied
        else:
            ok = ident is not None and bool(set(account_names.holders(conn, ident)) & set(accounts))
        if not ok:
            out.append(name)
    return tuple(dict.fromkeys(out))
