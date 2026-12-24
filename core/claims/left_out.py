"""What a claim proposal left out, so nothing goes missing in silence.

The re-test of 2026-12-24 lost true claims to this package's own checks, and the app said only how
many proposals were dropped. This module says where: each paragraph where a proposal was dropped,
each sentence no proposed claim came from (which also covers what the model itself missed), each
part of a sentence that the claims from it do not say, each half sentence held back from the
model because the reader found only part of it, and each paragraph the model never read.
It also names the words in capitals, and the numbers, that a proposed claim writes and its
paragraph does not.

Everything is worked out when the page opens, by code alone, from what the proposal stored: the
model's answers (model_calls) and the drops in its audit-log entry (core/claims/propose.py). A
dropped proposal's own words are never shown: they failed their check.

The sentence lists are a reading aid. They compare words, so a part is found only when at least
half of its words, or a number, a "not" or a limit such as "last" or "only", are in no claim from
its sentence. A claim that says the words and gets them wrong is not found here, and neither is
one that leaves out a single plain word ("outgoing").
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass

from core.audit._llm_json import BadModelOutput, parse_json_object
from core.claims import extract, guard
from core.claims.propose import PROPOSE_ACTION, has_claims
from core.contracts import ClaimType
from core.ingest.govdoc import whole_paragraphs, whole_text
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

# the parts of a sentence that can each make a statement: cut after a comma, colon or semicolon,
# after a sentence end the splitter could not be sure of ("at 9:05 p.m. The call"), and before a
# word that opens a clause ("..., none of which lasted")
_PART = re.compile(
    r"(?<=[,;:])\s+|(?<=[.?!])[\"”]?\s+(?=[\"“(]?[A-Z])"
    r"|\s+(?=(?:and|but|although|because|which|who|where|that|none|while|when)\s)"
)
_TOKEN = re.compile(r"[$@]?\w(?:[\w.:/@'’-]*\w)?")
_NEGATIONS = frozenset("no not none never neither nor without cannot only".split())
_LIMITS = frozenset("first last earliest latest recent final least most".split())
# words that carry no statement of their own, and how an affiant speaks of himself
_PLAIN_WORDS = frozenset(
    "a an the and or but of to in on at by for from with as is are was were be been being it its "
    "this that these those which who whom whose he she they his her their i my me we our you your "
    "said also then than there here between through during into over under about after before so "
    "such both each all any some own same other another more very just where while when would "
    "could should may might did do does has have had will can if because although though however "
    "based training experience believe believes know knows".split()
)


@dataclass(frozen=True)
class DroppedIn:
    paragraph_id: str
    why: tuple[str, ...]  # one per dropped proposal, in the model's order


@dataclass(frozen=True)
class Unclaimed:
    paragraph_id: str
    sentences: tuple[str, ...]  # as printed, line breaks folded


@dataclass(frozen=True)
class PartlyClaimed:
    paragraph_id: str
    # each sentence as printed, and the parts of it no claim from it says
    sentences: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True)
class Withheld:
    """Half sentences the model was not sent (propose.without_cut_sentences)."""

    paragraph_id: str
    sentences: tuple[str, ...]  # as read, line breaks folded


@dataclass(frozen=True)
class Unread:
    paragraph_id: str
    has_claim: bool  # the expert had given it a claim, so the proposal passed over it


@dataclass(frozen=True)
class LeftOut:
    dropped: tuple[DroppedIn, ...] = ()
    unclaimed: tuple[Unclaimed, ...] = ()
    partly: tuple[PartlyClaimed, ...] = ()
    unread: tuple[Unread, ...] = ()
    withheld: tuple[Withheld, ...] = ()


def unwritten_names(conn: sqlite3.Connection, paragraph_id: str, text: str) -> list[str]:
    """The words in capitals and numbers the claim writes and its whole paragraph does not
    (extract.names_not_in); empty for a paragraph that is not there."""
    paragraph = whole_text(conn, paragraph_id)
    return extract.names_not_in(text, paragraph) if paragraph is not None else []


def waits_alone(
    conn: sqlite3.Connection, paragraph_id: str, text: str, claim_type: ClaimType | str
) -> bool:
    """True for a proposed claim "Accept all" leaves for the expert to decide on its own: it names
    no record (core/claims/guard.py), or it writes a name or number its paragraph does not."""
    return guard.names_no_record(text, claim_type) or bool(
        unwritten_names(conn, paragraph_id, text)
    )


def repeats_a_kept_claim(reason: str) -> bool:
    """True for a proposal dropped only because the same claim was kept: nothing was left out."""
    return reason == _REPEAT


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


def _used(
    text: str, parts: list[tuple[int, int]], kept: list[tuple[str, str]]
) -> dict[int, list[str]]:
    """Which of the paragraph's sentences a kept proposal came from, with those proposals' texts:
    every sentence its span touches, and the one sentence that holds a quote of its text. Words
    that stand in several places count only where the sentences share most of the claim's words,
    so a short span never hides a sentence it did not come from."""
    folded = [extract._plain(text[s:e]) for s, e in parts]
    words = [set(_WORD.findall(f.casefold())) for f in folded]
    used: dict[int, list[str]] = {}
    for span, claim in kept:
        said = set(_WORD.findall(claim.casefold()))
        places = [
            [i for i, (s, e) in enumerate(parts) if s < m.end() and m.start() < e]
            for m in re.finditer(r"\s+".join(map(re.escape, span.split())) or r"(?!)", text)
        ]
        places = [p for p in places if p]
        its: set[int] = set()
        if places:
            its.update(max(places, key=lambda p: len(said & set().union(*(words[i] for i in p)))))
        for m in extract._CLAIM_QUOTE.finditer(claim):
            quote = extract._plain(m.group(1))
            held = [i for i, f in enumerate(folded) if quote in f]
            if len(held) == 1:
                its.add(held[0])
        for i in its:
            used.setdefault(i, []).append(claim)
    return used


def _stem(word: str) -> str:
    """The word without its ending, so "lasted" is said by "lasting"."""
    w = re.sub(r"'s?$", "", word)
    for end in ("ing", "ed", "es", "s", "e"):
        if w.endswith(end) and len(w) - len(end) >= 3:
            return w[: -len(end)]
    return w


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(extract._plain(text.translate(extract._SUPERSCRIPTS)).casefold())


def _unsaid(sentence: str, claims: list[str]) -> tuple[tuple[str, ...], bool]:
    """The parts of the sentence its claims do not say, and whether they say any part of it."""
    said: set[str] = set()
    for t in (t for c in claims for t in _tokens(c)):
        said.update(_stem(w) for w in (t, *re.split(r"[-/]", t)))
    out: list[str] = []
    some = False
    before = False  # the part before was unsaid too: they are one ("none of", "which lasted ...")
    for part in filter(None, _PART.split(sentence)):
        words = _tokens(part)
        telling = [w for w in words if w not in _PLAIN_WORDS]
        missing = [w for w in telling if _stem(w) not in said]
        some |= len(missing) * 2 < len(telling)
        if (
            (len(missing) >= 2 and len(missing) * 2 >= len(telling))
            or any(ch.isdigit() for w in missing for ch in w)
            or any(w in _NEGATIONS or w in _LIMITS for w in missing)
        ):
            out[-1:] = [f"{out[-1]} {part}"] if before else [*out[-1:], part]
            before = True
        else:
            before = False
    return tuple(out), some


@dataclass(frozen=True)
class _Read:
    """The latest proposal that read a paragraph row."""

    seq: int  # its place in the log
    drops: list[tuple[int | None, str]]
    cut: list[tuple[int, int]]  # where the half sentences it did not send stand in the text


def _latest(conn: sqlite3.Connection) -> dict[str, _Read]:
    """By paragraph row."""
    out: dict[str, _Read] = {}
    for seq, payload in conn.execute(
        "SELECT seq, payload_json FROM audit_log WHERE action = ? ORDER BY seq", (PROPOSE_ACTION,)
    ):
        entry = json.loads(payload)
        drops = entry.get("drops", ())
        for pid in (*entry.get("paragraphs", ()), *(d["paragraph_id"] for d in drops)):
            out[pid] = _Read(
                seq,
                [(d["index"], d["reason"]) for d in drops if d["paragraph_id"] == pid],
                [
                    (c["start"], c["end"])
                    for c in entry.get("cut_sentences", ())  # none in an older case's log
                    if c["paragraph_id"] == pid
                ],
            )
    return out


def left_out(conn: sqlite3.Connection) -> LeftOut:
    """What the latest proposal of each paragraph left out, in document order; all empty when no
    claims were ever proposed."""
    latest = _latest(conn)
    if not latest:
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
    partly: list[PartlyClaimed] = []
    unread: list[Unread] = []
    withheld: list[Withheld] = []
    for whole in whole_paragraphs(conn):
        pid, text = whole.first.id, whole.text
        read = [i for i in whole.part_ids if i in latest]
        if not read:
            if text.strip():
                unread.append(Unread(pid, has_claims(conn, pid)))
            continue
        # a case from before paragraphs were read whole logged each part on its own; a later
        # reading of the whole stands under the first part's id and replaces them
        read = [i for i in read if latest[i].seq >= latest[read[0]].seq]
        why: list[str] = []
        kept: list[tuple[str, str]] = []
        for i in read:
            gone = [(n, r) for n, r in latest[i].drops if not repeats_a_kept_claim(r)]
            why += [_why(r, n is None) for n, r in gone]
            if all(n is not None for n, _ in gone):
                kept += _kept(answers.get(i, ""), {n for n, _ in gone if n is not None})
        if why:
            drops.append(DroppedIn(pid, tuple(why)))
        # logged against the whole text, under the first part's id
        cut = latest[pid].cut if pid in read else []
        halves = tuple(" ".join(text[s:e].split()) for s, e in cut if text[s:e].strip())
        if halves:
            withheld.append(Withheld(pid, halves))
        parts = [(s, e) for s, e in sentences(text) if not any(a <= s and e <= b for a, b in cut)]
        used = _used(text, parts, kept)
        rest: list[str] = []
        some: list[tuple[str, tuple[str, ...]]] = []
        for n, (s, e) in enumerate(parts):
            said = " ".join(text[s:e].split())
            if not _WORD.search(said):
                continue
            pieces, any_said = _unsaid(said, used[n]) if n in used else ((), False)
            if n not in used or (pieces and not any_said):
                rest.append(said)
            elif pieces:
                some.append((said, pieces))
        if rest:
            unclaimed.append(Unclaimed(pid, tuple(rest)))
        if some:
            partly.append(PartlyClaimed(pid, tuple(some)))
    return LeftOut(tuple(drops), tuple(unclaimed), tuple(partly), tuple(unread), tuple(withheld))
