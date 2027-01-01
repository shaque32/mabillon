"""What a claim proposal left out, so nothing goes missing in silence.

The re-test of 2026-12-24 lost true claims to this package's own checks, and the app said only how
many proposals were dropped. This module says where: each paragraph where a proposal was dropped,
each sentence no proposed claim came from (which also covers what the model itself missed), each
part of a sentence that the claims from it do not say, the words of a claim that stand for something
said earlier in the document (core/claims/back.py), each half sentence held back from the
model because words may be missing where it starts or ends, and each paragraph the model never read.
It also gathers why a proposed claim waits for the expert on its own (`why_alone`): a name or a
number its paragraph does not write, a detail taken from the earlier place that was sent beside
its paragraph (core/claims/places.py), a full stop or comma that code moved out of its quote
(core/claims/extract.py, settle_quote_ends), a limit of its paragraph it leaves out, or a date,
time, length or count its paragraph seems to give of another record (core/claims/limits.py), or no
way to tell which record it means (core/claims/guard.py).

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
from dataclasses import dataclass, replace

from core.audit._llm_json import BadModelOutput, parse_json_object
from core.casework.remove import ACTION as REMOVE_ACTION
from core.claims import extract, guard, limits
from core.claims.back import points_back
from core.claims.places import Place
from core.claims.propose import PROPOSE_ACTION, has_claims
from core.claims.safe_type import TYPE_BACK_ACTION
from core.contracts import ClaimType, canonical_json
from core.ingest.govdoc import WholeParagraph, whole_paragraphs, whole_text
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
WHOLE = "the model's whole answer could not be used"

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
class PointsBack:
    """Claims from the paragraph use words that stand for something said earlier (back.py)."""

    paragraph_id: str
    words: tuple[str, ...]


@dataclass(frozen=True)
class Unread:
    paragraph_id: str
    has_claim: bool  # the expert had given it a claim, so the proposal passed over it
    failed: bool = False  # it was sent, and no answer that could be used came back


@dataclass(frozen=True)
class ToRead:
    """What the reader of the whole document (core/claims/whole/) leaves to the examiner in one
    paragraph, or sets apart as nothing about phone evidence: the document's words, and why."""

    paragraph_id: str
    items: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class LeftOut:
    dropped: tuple[DroppedIn, ...] = ()
    unclaimed: tuple[Unclaimed, ...] = ()
    partly: tuple[PartlyClaimed, ...] = ()
    unread: tuple[Unread, ...] = ()
    withheld: tuple[Withheld, ...] = ()
    back: tuple[PointsBack, ...] = ()
    ask: tuple[ToRead, ...] = ()
    apart: tuple[ToRead, ...] = ()


class Proposals:
    """What the case's log and stored model answers say of the claim proposals. Read once for a
    page: read again for each of 1,200 claims, a page took five seconds."""

    def __init__(self, conn: sqlite3.Connection, paragraph_id: str | None = None) -> None:
        """Of one paragraph, or of them all."""
        self.entries: dict[str, list[dict]] = {}  # by paragraph, the latest first
        self.answers: dict[str, str] = {}  # by paragraph: the model's latest
        self.of_run: dict[tuple[str, str], str] = {}  # by paragraph and model run
        self._words: dict[str, frozenset[str]] = {}  # by document
        sql, of = "SELECT payload_json FROM audit_log WHERE action = ?", [PROPOSE_ACTION]
        if paragraph_id is not None:
            sql, of = f"{sql} AND instr(payload_json, ?) > 0", [*of, canonical_json(paragraph_id)]
        for (payload,) in conn.execute(f"{sql} ORDER BY seq DESC", of):
            entry = json.loads(payload)
            ended = (x["paragraph_id"] for x in entry.get("quote_ends", ()))
            for pid in {*entry.get("paragraphs", ()), *ended}:
                self.entries.setdefault(pid, []).append(entry)
        sql, of = (
            (
                "SELECT c.subject_json, c.raw_output, c.model_run_id FROM model_calls c"
                " JOIN model_runs r ON r.id = c.model_run_id WHERE r.purpose = 'claims'"
            ),
            [],
        )
        if paragraph_id is not None:
            sql, of = f"{sql} AND c.subject_json = ?", [canonical_json([paragraph_id])]
        for subject, raw, run in conn.execute(f"{sql} ORDER BY c.rowid", of):
            for pid in json.loads(subject):
                self.answers[pid] = self.of_run[pid, run] = raw

    def words(self, conn: sqlite3.Connection, paragraph_id: str) -> frozenset[str]:
        """Each word the paragraph's document writes whole (extract.whole_words)."""
        found = conn.execute(
            "SELECT govdoc_id FROM govdoc_paragraphs WHERE id = ?", (paragraph_id,)
        ).fetchone()
        if found is None:
            return frozenset()
        if found[0] not in self._words:
            rows = conn.execute(
                "SELECT text FROM govdoc_paragraphs WHERE govdoc_id = ?"
                " ORDER BY para_no, page, char_start, id",
                (found[0],),
            )
            self._words[found[0]] = extract.whole_words("\n".join(r[0] for r in rows))
        return self._words[found[0]]


def places_sent(
    conn: sqlite3.Connection, paragraph_id: str, log: Proposals | None = None
) -> tuple[Place, ...]:
    """The earlier places that went to the model beside the paragraph (core/claims/places.py), from
    the latest proposal that read it; their words are read from the document again."""
    log = log or Proposals(conn, paragraph_id)
    for entry in log.entries.get(paragraph_id, ()):
        if paragraph_id not in entry.get("paragraphs", ()):
            continue
        out = []
        for x in entry.get("places", ()):
            text = whole_text(conn, x["from"]) if x["paragraph_id"] == paragraph_id else None
            if text is not None:
                spans = tuple((s, e) for s, e in x["spans"])
                words = "\n".join(text[s:e] for s, e in spans)
                said = x.get("said", "")
                out.append(Place(x["kind"], x["from"], x["name"], spans, words, x["day"], said))
        return tuple(out)
    return ()


@dataclass(frozen=True)
class Told:
    """A place the reader of the whole document (core/claims/whole/) took a fact of a claim from."""

    paragraph_id: str
    name: str  # "paragraph 5"
    words: str  # the document's own
    gives: str  # date, person, number, app, record, other; rest: its own sentence goes on there
    fact: str  # what the claim says of it


def _told(
    conn: sqlite3.Connection, log: Proposals, paragraph_id: str, text: str
) -> tuple[dict, tuple[Told, ...]] | None:
    """What the whole-document reader logged with this claim, and the places it names, their words
    read from the document again. A claim the examiner has reworded has the places of every claim
    from its paragraph. None for a paragraph the paragraph reader read last."""
    entry = next(iter(log.entries.get(paragraph_id, ())), {})
    if "whole_document" not in entry:
        return None
    of = [c for c in entry["whole_document"]["claims"] if c["paragraph_id"] == paragraph_id]
    same = [c for c in of if c["text"] == text]
    if not of:
        return None
    was = {r["claim_id"]: r["from"] for r in entry.get("retyped", ())}
    claim = {"span": None, "marks": [], "was": None}
    if same:
        claim |= {**same[0], "was": was.get(same[0]["claim_id"])}
    out: dict[Told, None] = {}
    for x in (x for c in same or of for x in c["from"]):
        there = whole_text(conn, x["paragraph_id"])
        if there is None:
            continue
        label, page = conn.execute(
            "SELECT label, page FROM govdoc_paragraphs WHERE id = ?", (x["paragraph_id"],)
        ).fetchone()
        name = f"paragraph {label}" if label else f"page {page}"
        s, e = x["span"]
        out[Told(x["paragraph_id"], name, there[s:e], x["gives"], x["fact"])] = None
    return claim, tuple(out)


def unwritten_names(
    conn: sqlite3.Connection, paragraph_id: str, text: str, sent: tuple[Place, ...] | None = None
) -> list[str]:
    """The words in capitals and numbers the claim writes and neither its whole paragraph nor the
    places sent beside it do (extract.names_not_in), with the accounts, files and labels of a
    sentence that was sent for its day alone; empty for a paragraph that is not there."""
    paragraph = whole_text(conn, paragraph_id)
    if paragraph is None:
        return []
    sent = places_sent(conn, paragraph_id) if sent is None else sent
    given = extract.day_only(paragraph, sent)
    more = extract.anchors_not_in(text, given) if given != extract.source(paragraph, sent) else []
    return list(dict.fromkeys([*more, *extract.names_not_in(text, given)]))


@dataclass(frozen=True)
class Alone:
    """Why "Accept all" leaves a proposed claim for the expert to decide on its own. False when
    it does not."""

    unclear: bool = False  # it does not say which record it means (core/claims/guard.py)
    points: tuple[str, ...] = ()  # its words that point to something it does not hold
    limits: tuple[limits.Limit, ...] = ()  # what its paragraph limits and it does not
    names: tuple[str, ...] = ()  # words in capitals its paragraph does not write
    places: tuple[Place, ...] = ()  # the earlier places it took a date, a row or a name from
    quote_ends: tuple[str, ...] = ()  # its quotes whose closing full stop or comma code moved
    # its dates, times, lengths, counts and numbers that seem to be of another record
    elsewhere: tuple[str, ...] = ()
    broken: tuple[str, ...] = ()  # its words that the document breaks across a line
    told: tuple[Told, ...] = ()  # where the whole-document reader took its facts from
    marks: tuple[str, ...] = ()  # what that reader could not settle about it

    def __bool__(self) -> bool:
        return self.unclear or bool(
            self.limits
            or self.names
            or self.places
            or self.quote_ends
            or self.elsewhere
            or self.broken
            or self.told
            or self.marks
        )


def why_alone(
    conn: sqlite3.Connection,
    paragraph_id: str,
    text: str,
    claim_type: ClaimType | str,
    log: Proposals | None = None,
) -> Alone:
    """The reasons one proposed claim waits, read from its words and its whole paragraph. `log` is
    for a page that asks of many (`Proposals(conn)`)."""
    log = log or Proposals(conn, paragraph_id)
    paragraph = whole_text(conn, paragraph_id)
    whole, told = _told(conn, log, paragraph_id, text) or (None, ())
    if whole is not None and told:
        # its places stand beside it, and a second reader has compared it with them (whole/).
        # What follows compares it with its own paragraph alone, and would name each of them
        given = " ".join(
            [paragraph or "", *(x for t in told for x in (t.words, t.fact))]
        ).casefold()
        names = (
            n
            for n in extract.names_not_in(text, given)
            if not all(w in given for w in _WORD.findall(n.casefold()))
        )
        return Alone(names=tuple(names), told=told, marks=tuple(whole["marks"]))
    model_text, ended = _quote_ends(log, paragraph_id, text)
    found: list[limits.Limit] = []
    sent = places_sent(conn, paragraph_id, log)
    # code may have changed the model's type. The safe type asks for less of the record a claim
    # names, but an absence asks for more of its limits, so those are read under both
    kinds = [ClaimType(claim_type)]
    if paragraph is not None:
        if whole is not None:
            at, model_type = whole["span"], whole["was"]
            span = paragraph[slice(*at)] if at else ""
        else:
            span, model_type = _proposed_as(log, paragraph_id, model_text)
        kinds = list(dict.fromkeys([ClaimType(model_type or claim_type), *kinds]))
        found = [x for k in kinds for x in limits.lost_limits(text, paragraph, k, span)]
    names = tuple(unwritten_names(conn, paragraph_id, text, sent))
    quoted = {x.words for x in found if x.kind == "quoted"}
    broken = extract.broken_words(
        text,
        [paragraph or "", *(p.words for p in sent)],
        lambda: log.words(conn, paragraph_id),
    )
    return Alone(
        unclear=guard.waits(text, kinds[0]),
        points=tuple(guard.points_elsewhere(text)),
        limits=tuple(dict.fromkeys(x for x in found if x.kind != "elsewhere")),
        names=names,
        places=extract.takes_from(text, paragraph or "", sent),
        quote_ends=ended,
        elsewhere=tuple(
            dict.fromkeys(
                x.words
                for x in found
                if x.kind == "elsewhere"
                and x.words not in quoted
                and not {*names} & {*x.words.split(), x.words}
            )
        ),
        broken=tuple(w for w in broken if w not in names),
        marks=tuple(whole["marks"]) if whole is not None else (),
    )


def waits_alone(
    conn: sqlite3.Connection, paragraph_id: str, text: str, claim_type: ClaimType | str
) -> bool:
    """True for a proposed claim "Accept all" leaves for the expert to decide on its own."""
    return bool(why_alone(conn, paragraph_id, text, claim_type))


def _quote_ends(log: Proposals, paragraph_id: str, text: str) -> tuple[str, tuple[str, ...]]:
    """The claim as the model wrote it, and its quotes whose closing mark code moved, from the
    latest proposal that names it; the claim itself and no quotes when code moved nothing."""
    for entry in log.entries.get(paragraph_id, ()):
        for x in entry.get("quote_ends", ()):  # none in an older case's log
            if (x["paragraph_id"], x["text"]) == (paragraph_id, text):
                return x["model_text"], tuple(x["quotes"])
    return text, ()


def _proposed_as(log: Proposals, paragraph_id: str, text: str) -> tuple[str, str | None]:
    """The paragraph's words the model said a claim came from, and the type it gave it, from its
    latest answer for the paragraph; nothing when the claim is not in it."""
    if paragraph_id not in log.answers:
        return "", None
    try:
        items = extract._validate_list(parse_json_object(log.answers[paragraph_id]))
    except BadModelOutput:
        return "", None
    for item in items:
        if str(item.get("text", "")).strip() == text:
            kind = item.get("claim_type")
            return str(item.get("span", "")), kind if kind in set(ClaimType) else None
    return "", None


@dataclass(frozen=True)
class Retyped:
    """A claim whose type code changed when it was proposed (core/claims/safe_type.py)."""

    model: str  # the type the model gave
    code: str  # the type code gave instead
    words: str  # the claim's words that no phone record settles
    back_by: str = ""  # the expert who set it back to the model's type, or ""


def retyped(conn: sqlite3.Connection) -> dict[str, Retyped]:
    """Each claim whose type code changed, from the latest proposal that stored the claim (a file
    removed and added again gives the same ids), and who set the type back since."""
    out: dict[str, Retyped] = {}
    for actor, action, payload in conn.execute(
        "SELECT actor, action, payload_json FROM audit_log WHERE action IN (?, ?) ORDER BY seq",
        (PROPOSE_ACTION, TYPE_BACK_ACTION),
    ):
        p = json.loads(payload)
        if action == TYPE_BACK_ACTION:
            if (was := out.get(p["claim_id"])) is not None:
                out[p["claim_id"]] = replace(was, back_by=actor)
            continue
        for cid in p.get("claims", ()):
            out.pop(cid, None)
        for r in p.get("retyped", ()):
            out[r["claim_id"]] = Retyped(r["from"], r["to"], r["words"])
    return out


def repeats_a_kept_claim(reason: str) -> bool:
    """True for a proposal dropped only because the same claim was kept: nothing was left out."""
    return reason == _REPEAT


def _why(reason: str, whole: bool) -> str:
    if whole:
        return WHOLE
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
            for m in re.finditer(extract.span_pattern(span, text), text)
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
    run: str | None  # the model run its answers are stored under
    drops: list[tuple[int | None, str]]
    cut: list[tuple[int, int]]  # where the half sentences it did not send stand in the text
    whole: dict | None = None  # what the whole-document reader logged of its reading


def _removed(conn: sqlite3.Connection) -> dict[str, int]:
    """By paragraph row, where the log last says its document was taken out of the case. The same
    file imported again gets the same ids, and nothing read before that is about it now."""
    gone: dict[str, int] = {}
    for seq, payload in conn.execute(
        "SELECT seq, payload_json FROM audit_log WHERE action = ? ORDER BY seq", (REMOVE_ACTION,)
    ):
        gone[json.loads(payload).get("source_id", "")] = seq
    if not gone:
        return {}
    return {
        pid: gone[source]
        for pid, source in conn.execute(
            "SELECT p.id, g.source_id FROM govdoc_paragraphs p JOIN govdocs g ON g.id = p.govdoc_id"
        )
        if source in gone
    }


def _latest(conn: sqlite3.Connection) -> dict[str, _Read] | None:
    """By paragraph row, for the copy of its document that is in the case now; None when no claims
    were ever proposed."""
    removed = _removed(conn)
    out: dict[str, _Read] | None = None
    for seq, payload in conn.execute(
        "SELECT seq, payload_json FROM audit_log WHERE action = ? ORDER BY seq", (PROPOSE_ACTION,)
    ):
        entry = json.loads(payload)
        drops = entry.get("drops", ())
        for pid in (*entry.get("paragraphs", ()), *(d["paragraph_id"] for d in drops)):
            out = {} if out is None else out
            if seq < removed.get(pid, 0):
                continue
            out[pid] = _Read(
                seq,
                entry.get("model_run_id"),
                [(d["index"], d["reason"]) for d in drops if d["paragraph_id"] == pid],
                [
                    (c["start"], c["end"])
                    for c in entry.get("cut_sentences", ())  # none in an older case's log
                    if c["paragraph_id"] == pid
                ],
                entry.get("whole_document"),
            )
    return out


def _nowhere(p: WholeParagraph, doc: dict) -> tuple[str, ...]:
    """The paragraph's sentences that stand in no claim and in none of the lists the reader of the
    whole document made: code's own look, so that none is lost without a word."""
    starts = dict(zip(p.part_ids, p.part_starts, strict=True))
    of = [(c["paragraph_id"], c["span"]) for c in doc["claims"] if c["span"]]
    # the rest of a claim's own sentence; a place that only lent it a fact gave no claim itself
    rest = [x for c in doc["claims"] for x in c["from"] if x["gives"] == "rest"]
    of += [(x["paragraph_id"], x["span"]) for x in rest]
    said = [(starts[i] + s, starts[i] + e) for i, (s, e) in of if i in starts]
    told = [
        " ".join(x["words"].split())
        for x in (*doc["ask"], *doc["apart"])
        if x["paragraph_id"] in starts
    ]
    out = []
    for s, e in sentences(p.text):
        words = " ".join(p.text[s:e].split())
        if not _WORD.search(words) or any(a < e and s < b for a, b in said):
            continue
        if not any(words in t or (_WORD.search(t) and t in words) for t in told):
            out.append(words)
    return tuple(out)


def left_out(conn: sqlite3.Connection) -> LeftOut:
    """What the latest proposal of each paragraph left out, in document order; all empty when no
    claims were ever proposed. A document removed and added again is not read until claims are
    proposed from it again."""
    latest = _latest(conn)
    if latest is None:
        return LeftOut()
    log = Proposals(conn)
    drops: list[DroppedIn] = []
    unclaimed: list[Unclaimed] = []
    partly: list[PartlyClaimed] = []
    unread: list[Unread] = []
    withheld: list[Withheld] = []
    back: list[PointsBack] = []
    ask: list[ToRead] = []
    apart: list[ToRead] = []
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
        if (doc := latest[read[0]].whole) is not None:  # it says itself where each line went
            if not set(doc["unread"]).isdisjoint(read):
                unread.append(Unread(pid, has_claims(conn, pid), failed=True))
                continue
            for out, items, why_ in ((ask, doc["ask"], "what"), (apart, doc["apart"], "why")):
                here = [(x["words"], x[why_]) for x in items if x["paragraph_id"] in read]
                if here:
                    out.append(ToRead(pid, tuple(here)))
            if lost := _nowhere(whole, doc):
                unclaimed.append(Unclaimed(pid, lost))
            continue
        why: list[str] = []
        kept: list[tuple[str, str]] = []
        for i in read:
            gone = [(n, r) for n, r in latest[i].drops if not repeats_a_kept_claim(r)]
            why += [_why(r, n is None) for n, r in gone]
            if all(n is not None for n, _ in gone):
                # not the answer of a later proposal that stopped before its claims were stored
                raw = log.of_run.get((i, latest[i].run or ""), log.answers.get(i, ""))
                kept += _kept(raw, {n for n, _ in gone if n is not None})
        if why:
            drops.append(DroppedIn(pid, tuple(why)))
        if said_back := dict.fromkeys(w for _, claim in kept for w in points_back(claim)):
            back.append(PointsBack(pid, tuple(said_back)))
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
    return LeftOut(
        tuple(drops),
        tuple(unclaimed),
        tuple(partly),
        tuple(unread),
        tuple(withheld),
        tuple(back),
        tuple(ask),
        tuple(apart),
    )
