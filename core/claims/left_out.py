"""What a claim proposal left out, so nothing goes missing in silence.

The re-test of 2026-12-24 lost true claims to this package's own checks, and the app said only how
many proposals were dropped. This module says where: each paragraph where a proposal was dropped,
each sentence no proposed claim came from (which also covers what the model itself missed), and
each paragraph the model never read. It also gathers why a proposed claim waits for the expert on
its own (`why_alone`): words in capitals its paragraph does not write, a limit of its paragraph it
leaves out (core/claims/limits.py), or no way to tell which record it means (core/claims/guard.py).

Everything is worked out when the page opens, by code alone, from what the proposal stored: the
model's answers (model_calls) and the drops in its audit-log entry (core/claims/propose.py). A
dropped proposal's own words are never shown: they failed their check.

The sentence list is a reading aid with one known limit: a sentence counts as used when any
proposed claim came from it, so a second statement in the same sentence can still be missed.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass

from core.audit._llm_json import BadModelOutput, parse_json_object
from core.claims import extract, guard, limits
from core.claims.propose import PROPOSE_ACTION, has_claims, load_paragraphs
from core.contracts import ClaimType, canonical_json
from core.ingest.govdoc import whole_text
from core.timeline.stated import sentences

# the reasons LocalClaimExtractor gives, by how each one starts, in words for the examiner. A
# repeat of a claim that was kept loses nothing, so it is not named.
_REPEAT = "duplicate claim"
_WHY = (
    ("span not verbatim", "it cites words the paragraph does not have"),
    ("quote not verbatim", "it quotes words the paragraph does not have"),
    ("name not in paragraph", "it names something the paragraph does not write"),
    ("numbers not in paragraph", "it gives a number the paragraph does not write"),
)
_UNUSABLE = "it was not in a form that could be used"
_WHOLE = "the model's whole answer could not be used"

_WORD = re.compile(r"[^\W\d_]{2,}")


@dataclass(frozen=True)
class DroppedIn:
    paragraph_id: str
    why: tuple[str, ...]  # one per dropped proposal, in the model's order


@dataclass(frozen=True)
class Unclaimed:
    paragraph_id: str
    sentences: tuple[str, ...]  # as printed, line breaks folded


@dataclass(frozen=True)
class Unread:
    paragraph_id: str
    has_claim: bool  # the expert had given it a claim, so the proposal passed over it


@dataclass(frozen=True)
class LeftOut:
    dropped: tuple[DroppedIn, ...] = ()
    unclaimed: tuple[Unclaimed, ...] = ()
    unread: tuple[Unread, ...] = ()


def unwritten_names(conn: sqlite3.Connection, paragraph_id: str, text: str) -> list[str]:
    """The words in capitals the claim writes and its whole paragraph does not
    (extract.names_not_in); empty for a paragraph that is not there."""
    paragraph = whole_text(conn, paragraph_id)
    return extract.names_not_in(text, paragraph) if paragraph is not None else []


@dataclass(frozen=True)
class Alone:
    """Why "Accept all" leaves a proposed claim for the expert to decide on its own. False when
    it does not."""

    unclear: bool = False  # it does not say which record it means (core/claims/guard.py)
    points: tuple[str, ...] = ()  # its words that point to something it does not hold
    limits: tuple[limits.Limit, ...] = ()  # what its paragraph limits and it does not
    names: tuple[str, ...] = ()  # words in capitals its paragraph does not write

    def __bool__(self) -> bool:
        return self.unclear or bool(self.limits or self.names)


def why_alone(
    conn: sqlite3.Connection, paragraph_id: str, text: str, claim_type: ClaimType | str
) -> Alone:
    """The reasons one proposed claim waits, read from its words and its whole paragraph."""
    paragraph = whole_text(conn, paragraph_id)
    found: list[limits.Limit] = []
    kind = claim_type  # the model's own type when code changed it: the safe type asks for less
    if paragraph is not None:
        span, model_type = _proposed_as(conn, paragraph_id, paragraph, text)
        kind = model_type or claim_type
        found = limits.lost_limits(text, paragraph, kind, span)
    return Alone(
        unclear=guard.waits(text, kind),
        points=tuple(guard.points_elsewhere(text)),
        limits=tuple(found),
        names=tuple(unwritten_names(conn, paragraph_id, text)),
    )


def waits_alone(
    conn: sqlite3.Connection, paragraph_id: str, text: str, claim_type: ClaimType | str
) -> bool:
    """True for a proposed claim "Accept all" leaves for the expert to decide on its own."""
    return bool(why_alone(conn, paragraph_id, text, claim_type))


def _proposed_as(
    conn: sqlite3.Connection, paragraph_id: str, paragraph: str, text: str
) -> tuple[str, str | None]:
    """The paragraph's words the model said a claim came from, and the type it gave it, from its
    latest answer for the paragraph; nothing when the claim is not in it."""
    row = conn.execute(
        "SELECT c.raw_output FROM model_calls c JOIN model_runs r ON r.id = c.model_run_id"
        " WHERE r.purpose = 'claims' AND c.subject_json = ? ORDER BY c.rowid DESC LIMIT 1",
        (canonical_json([paragraph_id]),),
    ).fetchone()
    if row is None:
        return "", None
    try:
        items = extract._validate_list(parse_json_object(row[0]))
    except BadModelOutput:
        return "", None
    for item in items:
        if extract.settle_quote_ends(str(item.get("text", "")).strip(), paragraph) == text:
            kind = item.get("claim_type")
            return str(item.get("span", "")), kind if kind in set(ClaimType) else None
    return "", None


def retyped(conn: sqlite3.Connection) -> dict[str, tuple[str, str]]:
    """Each claim whose type code changed when it was proposed: the model's type, and the
    claim's words that no phone record settles (core/claims/safe_type.py)."""
    return {
        r["claim_id"]: (r["from"], r["words"])
        for (payload,) in conn.execute(
            "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq", (PROPOSE_ACTION,)
        )
        for r in json.loads(payload).get("retyped", ())
    }


def _why(reason: str, whole: bool) -> str:
    if whole:
        return _WHOLE
    return next((words for start, words in _WHY if reason.startswith(start)), _UNUSABLE)


def _kept(raw: str, dropped: set[int]) -> list[tuple[str, str]]:
    """The (span, text) of each proposal in the model's answer that was not dropped."""
    try:
        items = extract._validate_list(parse_json_object(raw))
    except BadModelOutput:
        return []
    return [
        (str(item.get("span", "")), str(item.get("text", "")))
        for i, item in enumerate(items)
        if i not in dropped
    ]


def _used(text: str, parts: list[tuple[int, int]], kept: list[tuple[str, str]]) -> set[int]:
    """Which of the paragraph's sentences a kept proposal came from: every sentence its span
    touches, and the one sentence that holds a quote of its text. Words that stand in several
    places count only where the sentences share most of the claim's words, so a short span
    never hides a sentence it did not come from."""
    folded = [extract._plain(text[s:e]) for s, e in parts]
    words = [set(_WORD.findall(f.casefold())) for f in folded]
    used: set[int] = set()
    for span, claim in kept:
        said = set(_WORD.findall(claim.casefold()))
        places = [
            [i for i, (s, e) in enumerate(parts) if s < m.end() and m.start() < e]
            for m in re.finditer(r"\s+".join(map(re.escape, span.split())) or r"(?!)", text)
        ]
        places = [p for p in places if p]
        if places:
            used.update(max(places, key=lambda p: len(said & set().union(*(words[i] for i in p)))))
        for m in extract._CLAIM_QUOTE.finditer(claim):
            quote = extract._plain(m.group(1))
            held = [i for i, f in enumerate(folded) if quote in f]
            if len(held) == 1:
                used.add(held[0])
    return used


def left_out(conn: sqlite3.Connection) -> LeftOut:
    """What the latest proposal of each paragraph left out, in document order; all empty when no
    claims were ever proposed."""
    dropped: dict[str, list[tuple[int | None, str]]] = {}  # by paragraph: latest proposal wins
    for (payload,) in conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq", (PROPOSE_ACTION,)
    ):
        entry = json.loads(payload)
        for pid in entry.get("paragraphs", ()):
            dropped[pid] = []
        for d in entry.get("drops", ()):
            dropped.setdefault(d["paragraph_id"], []).append((d["index"], d["reason"]))
    if not dropped:
        return LeftOut()
    answers: dict[str, str] = {}
    for subject, raw in conn.execute(
        "SELECT c.subject_json, c.raw_output FROM model_calls c JOIN model_runs r"
        " ON r.id = c.model_run_id WHERE r.purpose = 'claims' ORDER BY c.rowid"
    ):
        for pid in json.loads(subject):
            answers[pid] = raw

    drops: list[DroppedIn] = []
    unclaimed: list[Unclaimed] = []
    unread: list[Unread] = []
    for p in load_paragraphs(conn):
        if p.id not in dropped:
            if p.text.strip():
                unread.append(Unread(p.id, has_claims(conn, p.id)))
            continue
        gone = [(i, r) for i, r in dropped[p.id] if r != _REPEAT]
        if gone:
            drops.append(DroppedIn(p.id, tuple(_why(r, i is None) for i, r in gone)))
        parts = sentences(p.text)
        kept = _kept(answers.get(p.id, ""), {i for i, _ in gone if i is not None})
        used = _used(p.text, parts, kept)
        rest = tuple(
            said
            for n, (s, e) in enumerate(parts)
            if n not in used and _WORD.search(said := " ".join(p.text[s:e].split()))
        )
        if rest:
            unclaimed.append(Unclaimed(p.id, rest))
    return LeftOut(tuple(drops), tuple(unclaimed), tuple(unread))
