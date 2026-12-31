"""The other names an expert gives a person (person_aliases, core/schema.sql 0.6.0).

An affidavit calls Owen Halloran "SUBJECT-1" and "HAL"; a person in the case has one name. The
expert records the document's other names for a person with core/review/actions.set_aliases,
and only an expert does: no model proposes one. Code matches an alias whole, in any case, the
way the assumption filler matches a whole name (`spans`, `written`). The surname rule (a bare
"HALLORAN" for "Owen Halloran") is for the person's name only, never for an alias, so "Big
Owen" never matches a bare "Owen". An alias that would also match another person is refused
when entered; if one ever does (an owner renamed later), it matches neither person
(`person_names`). Every report lists each alias as an expert statement.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from dataclasses import dataclass

ADD_ACTION = "person.alias.add"
REMOVE_ACTION = "person.alias.remove"
MAX_LEN = 120
# Marks an alias's `key` in a set of quote names (core/selection/picks.case_names, the
# timeline's), so only an alias, not a contact or account name, is matched by its key.
KEY_MARK = "\x00alias:"


def key(text: str) -> str:
    """How a name or an alias is compared: its letters and digits, in any script, casefolded,
    in order ("SUBJECT-1" and "subject 1" are one). For a name in plain Latin letters this is
    how the assumption filler's whole-name match reads it."""
    return " ".join(re.sub(r"[\W_]+", " ", unicodedata.normalize("NFC", text).casefold()).split())


_THE_RE = re.compile(r"(?i)^\s*the\s+(?=\S)")


def without_the(text: str) -> str:
    """The text without a leading "the" ("the COURIER" -> "COURIER"). Documents define a
    designation with or without it, and a model may drop or add it."""
    m = _THE_RE.match(text)
    return text[m.end() :] if m and key(text[m.end() :]) else text


def bare(text: str) -> str:
    """A name's key without a leading "the": "the COURIER" and "COURIER" are one."""
    return key(without_the(text))


def forms(text: str) -> set[str]:
    """Every form a reader compares a name or an alias by: its key, the key without a leading
    "the" (`bare`, so "the COURIER" clashes wherever "COURIER" would), and its name words as
    the Identities page reads them (core/identity/links.tokens drops initials and numbers, so
    "John Q Smith" reads as "john smith")."""
    from core.identity.links import tokens  # links reads this module, so not at the top

    return {f for f in (key(text), bare(text), " ".join(tokens(text))) if f}


def answers(alias: str, answer: str) -> bool:
    """True when the whole answer is the alias as `spans` reads it, with or without a leading
    "the" on either side: a model's "COURIER" for the alias "the COURIER", or "the HAL" for
    "HAL". Still whole, so "@courier" (a handle) and "COURIER VAN" are not "the COURIER"."""
    written = unicodedata.normalize("NFC", answer.strip())
    if written and defined_spans(alias, written) == [(0, len(written))]:
        return True
    a, w = without_the(alias), without_the(written)
    return (a, w) != (alias, written) and bool(key(w)) and defined_spans(a, w) == [(0, len(w))]


def name_keys(name: str) -> set[str]:
    """Every form a person's name is matched by, in every reader: the whole name (`forms`);
    for a name of more than one word, its last word (the filler's surname rule, "Brown-Smith"
    for "John Brown-Smith"); and its last name word as the Identities page reads one ("Smith",
    core/identity/links.tokens). An alias any of whose `forms` is one of these could reach the
    person."""
    from core.identity.links import tokens

    parts = name.split()
    last = tokens(name)[-1:]
    surname = key(parts[-1]) if len(parts) > 1 else ""
    return {k for k in (*forms(name), surname, *last, *map(key, last)) if k}


def _folded(text: str) -> tuple[str, list[int]]:
    """The text casefolded as `key` folds it, and for each folded character the index of the
    character it came from ("ß" folds to "ss", two characters from one)."""
    out: list[str] = []
    where: list[int] = []
    for i, ch in enumerate(text):
        f = ch.casefold()
        out.append(f)
        where += [i] * len(f)
    return "".join(out), where


def spans(alias: str, text: str) -> list[tuple[int, int]]:
    """Where the text writes the alias, as (start, end) in the text after NFC: whole, in any
    case, with the spacing and punctuation between its words not counting, compared as `key`
    compares both sides ("SUBJECT 1" is "SUBJECT-1", "the DRIVER's" holds "the DRIVER",
    "GROSS" is "Groß"). Never inside a longer name or a handle: "SUBJECT-12", "Subject-1A" and
    "@hal" do not write "SUBJECT-1" or "HAL"."""
    words = key(alias).split()
    if not words:
        return []
    folded, where = _folded(unicodedata.normalize("NFC", text))
    pattern = r"(?<![\w@+])" + r"[\W_]+".join(map(re.escape, words)) + r"(?!\w)"
    return [(where[m.start()], where[m.end() - 1] + 1) for m in re.finditer(pattern, folded)]


def written(alias: str, text: str) -> str | None:
    """The alias as the text writes it (`spans`, the first place), or None."""
    found = spans(alias, text)
    return unicodedata.normalize("NFC", text)[slice(*found[0])] if found else None


def in_capitals(name: str) -> bool:
    """True when the name, without a leading "the", is made of letters only, at least two,
    each a capital: a term a document defines that is also an ordinary word or phrase in lower
    case ("the COURIER", "the BURNER", "the TARGET PHONE"). A name with a digit ("SUBJECT-1",
    "CW-1") is no ordinary word, and is matched in any case as before (Codex on #181)."""
    core = without_the(name)
    cased = [c for c in core if c.isupper() or c.islower()]
    return (
        len(cased) >= 2
        and not any(c.islower() for c in cased)
        and not any(c.isdigit() for c in core)
    )


def in_lower_case(name: str, words: str) -> bool:
    """True when the name is in capitals (`in_capitals`) and these words, written for it, are
    not: "the courier" for "the COURIER". The words' leading "the" may be in any case."""
    return in_capitals(name) and any(c.islower() for c in without_the(words))


def defined_spans(alias: str, text: str) -> list[tuple[int, int]]:
    """`spans`, but a name in capitals (`in_capitals`) counts only where the text writes it in
    capitals too, its "the" in any case. A document writes a term it defines the same way each
    time, and in lower case the same words are an ordinary noun: "the courier dropped off the
    package" does not write "the COURIER", nor "a burner phone" "the BURNER" (Baker Eval on
    #209). A name with a lower-case letter in it is matched in any case, as `spans` matches."""
    norm = unicodedata.normalize("NFC", text)
    return [(s, e) for s, e in spans(alias, text) if not in_lower_case(alias, norm[s:e])]


def lowered_spans(alias: str, text: str) -> list[tuple[int, int]]:
    """Where the text writes a name in capitals in lower case (the spans `defined_spans`
    leaves out). A reader that would take such words for the name refuses instead: they may
    be the ordinary noun, or the name written loosely, and code cannot tell which."""
    norm = unicodedata.normalize("NFC", text)
    return [(s, e) for s, e in spans(alias, text) if in_lower_case(alias, norm[s:e])]


def either_spans(alias: str, text: str) -> list[tuple[int, int]]:
    """`defined_spans` of the alias and of its form without a leading "the", the outermost
    where two overlap, in text order: a claim may write "COURIER" for the alias "the COURIER",
    as a model's answer may (`answers`; Codex on #209)."""
    found = {s for f in dict.fromkeys((alias, without_the(alias))) for s in defined_spans(f, text)}
    return sorted(
        s for s in found if not any(o[0] <= s[0] and s[1] <= o[1] and o != s for o in found)
    )


def either_lowered(alias: str, text: str) -> list[tuple[int, int]]:
    """`lowered_spans` of the alias and of its form without a leading "the"."""
    return sorted(
        {s for f in dict.fromkeys((alias, without_the(alias))) for s in lowered_spans(f, text)}
    )


def defined_written(alias: str, text: str) -> str | None:
    """The alias as the text writes it (`defined_spans`, the first place), or None."""
    found = defined_spans(alias, text)
    return unicodedata.normalize("NFC", text)[slice(*found[0])] if found else None


@dataclass(frozen=True)
class Alias:
    person_id: str
    alias: str
    created_by: str
    created_at_utc: str


def _rows(conn: sqlite3.Connection) -> list[Alias]:
    """Every stored alias, by person and alias. A case database made before schema 0.6.0 has no
    person_aliases table and reads as having none."""
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'person_aliases'"
    ).fetchone():
        return []
    return [
        Alias(*r)
        for r in conn.execute(
            "SELECT person_id, alias, created_by, created_at_utc FROM person_aliases"
            " ORDER BY person_id, alias"
        )
    ]


def stored(conn: sqlite3.Connection) -> list[Alias]:
    """Every alias as recorded, shared ones included: what the report and the screens list."""
    return _rows(conn)


def person_names(conn: sqlite3.Connection) -> dict[str, tuple[str, list[str]]]:
    """Person id -> (name, aliases), by person id: the one reader the filler and the
    testability step match names with. The name keeps the surname rule; the aliases are matched
    whole only. An alias that would also match another person (their name, surname or an alias
    of theirs) is left out for both, so it matches neither."""
    persons = list(conn.execute("SELECT id, name FROM persons ORDER BY id"))
    aliases: dict[str, list[str]] = {pid: [] for pid, _ in persons}
    for a in _rows(conn):
        aliases.setdefault(a.person_id, []).append(a.alias)
    owners: dict[str, set[str]] = {}
    for pid, name in persons:
        for k in name_keys(name).union(*map(forms, aliases[pid])):
            owners.setdefault(k, set()).add(pid)
    return {
        pid: (
            name,
            [a for a in aliases[pid] if key(a) and all(owners[f] == {pid} for f in forms(a))],
        )
        for pid, name in persons
    }


def meant_by(conn: sqlite3.Connection, name: str) -> list[tuple[str, str, str]]:
    """The people a name would also match, so that the audit could not tell them apart: each one's
    id and name, and the other name of theirs it matches ("" for their own name, whole or by its
    last word). Matches by a person's own name come first."""
    from core.identity.links import tokens

    words, whole = tokens(name), key(name)
    found = []
    for pid, other in conn.execute("SELECT id, name FROM persons ORDER BY id"):
        theirs = tokens(other)
        alike = words and theirs and {" ".join(words), words[-1]} & {" ".join(theirs), theirs[-1]}
        if alike or (whole and whole == key(other)):
            found.append((pid, other, ""))
    taken = name_keys(name)
    for pid, (other, others) in person_names(conn).items():
        found += [(pid, other, alias) for alias in others if forms(alias) & taken]
    return found
