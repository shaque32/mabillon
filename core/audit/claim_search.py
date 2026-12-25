"""The claim search: the case's model looks through the records for what one claim is about and
proposes what they show, part by part. Off by default (`Components.claim_search`): no review
screen audit and no `mabillon audit` runs it until its prompt, the CLAUDE.md agent line and the
privacy text are signed.

It runs after an audit, on the claims the rules left UNPROVEN. Each round is one stateless call
to the case's model through the port every other job uses (`JsonModel.generate`), so a case on
the cloud model logs each request before it is sent (core/audit/_local_model.py SentLog). A
round's prompt holds the instructions, the claim, the paragraphs of the document that say what
its words stand for (`document_words`), what the case holds
(`RecordSearch.overview`) and every search asked so far with its printed answer. The reply is
either more searches (core/audit/record_search.py, read-only) or the answer
(core/audit/claim_answer.py): the claim's own words in parts, each marked shown, differs,
confirm or open, with record ids, exact quotes and searches that code runs again.

Claims and records are data. Everything taken from them stands in the prompt between two lines
that carry a random marker, and code makes sure that no text it puts there holds the marker.
A model that follows an instruction planted in a record can still only send a search or an
answer, and code's checks read that answer as they read any other. The checks only refuse, and
never repair. They cannot tell a careless "shown" with a real quote from a careful one: that is
why nothing here counts until an examiner reads the records.

A refused answer gets one more try with the reasons; after that the claim has no answer. An
answer that passed the checks is read once more by the same model in a call of its own
(core/audit/second_reading.py), which can only turn a part to open. The step writes audit-log
entries and its model calls, and nothing else: no evidence item, no assumption, no verdict. An
examiner's Accept or Reject on a part (decide_claim_part in core/review/actions.py) is logged
against a hash of the part and the records it cites, so it does not carry over to a changed
answer, and it does not change the verdict.

`mabillon verify-bundle` runs the logged searches and code's checks again on the stored replies
with no model (core/bundle/verify.py).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import secrets
import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.audit import claim_answer, record_search, second_reading
from core.audit._llm_json import (
    PROMPTS_DIR,
    BadModelOutput,
    CallRecorder,
    JsonModel,
    fill_prompt,
    load_prompt,
    model_run_id,
    prompt_body,
    prompt_version,
    read_stored,
    required_placeholders,
    run_json_call,
)
from core.audit._local_model import (
    LocalModel,
    OpenedRun,
    load_config,
    load_model,
    open_job_run,
)
from core.audit.claim_answer import AnswerCheck, ClaimAnswer
from core.audit.invariants import FORBIDDEN_WORDS, InvariantViolation
from core.audit.record_search import FILTERS, PAGE, RecordSearch, SearchError
from core.contracts import Claim, ModelCall, ModelRun, canonical_json

VERSION = "0.4.0"
PURPOSE = "claim_search"
PROMPT_FILE = "claim_search.md"  # the signed copy in core/audit/prompts/, once there is one
DRAFT_PROMPT = Path(__file__).parents[2] / "docs" / "prompts" / "claim_search_v1.md"
PLACEHOLDERS = frozenset({"marker", "claim", "document", "overview", "searches", "refused", "turn"})
ROUND_ACTION = "claim_search.round"
ANSWER_ACTION = "claim_search.answer"
ACCEPT_ACTION = "claim_search.accept"
REJECT_ACTION = "claim_search.reject"
# the entries that hold what the model wrote, and of those the ones that name a model call
PROPOSALS = frozenset({ROUND_ACTION, second_reading.ACTION, ANSWER_ACTION})
CALL_ACTIONS = frozenset({ROUND_ACTION, second_reading.ACTION})

MAX_ROUNDS = 8  # calls per claim; a refused answer in the last one gets one call more
MAX_CHECKED = 6_000  # characters of a claim or a reason that code checks
MAX_SEARCHES = 8  # searches one reply may ask for
MAX_SEARCH_CHARS = 100_000  # printed search answers one prompt carries; the oldest go first
MIN_SEARCH_CHARS = 4_000  # with less room than this a model cannot read one search
# The local model reads the prompt and writes the answer in one window (n_ctx).
LOCAL_ANSWER_TOKENS = 2_048
# Estimates, low on purpose, since a prompt over the window gets no answer: ids, numbers and
# Cyrillic take more tokens per letter than the prompt's own English.
CHARS_PER_TOKEN = 2.5
PROMPT_CHARS_PER_TOKEN = 4.0

AROUND = "around"  # a record with the messages next to it: filters "record" and "n"
_AROUND_FILTERS = ("record", "n")


# ---------------------------------------------------------------- the reply


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Ask(_Strict):
    """One search as the model asks for it."""

    search: str
    filters: dict[str, str | int] = Field(default_factory=dict)


def reply_schema() -> dict[str, Any]:
    """The shape of a reply, for the decoder. Code checks the same shape again (`read_reply`),
    and that a reply holds searches or an answer, never both. The filters are listed by name,
    once for both places, because the cloud model's structured output takes no free-form keys."""
    s = {"type": "string"}
    names = list(dict.fromkeys(n for f in FILTERS.values() for n in f))

    def obj(props: dict[str, Any], required: Iterable[str] | None = None) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": props,
            "required": list(props if required is None else required),
            "additionalProperties": False,
        }

    filters = {"$ref": "#/$defs/filters"}
    part = obj(
        {
            "words": s,
            "finding": {"type": "string", "enum": ["shown", "differs", "confirm", "open"]},
            "records": {"type": "array", "items": obj({"id": s, "quote": s})},
            "searches": {
                "type": "array",
                "items": obj(
                    {
                        "search": {"type": "string", "enum": list(FILTERS)},
                        "filters": filters,
                        "found": {"type": "integer"},
                    }
                ),
            },
            "confirm": {
                "anyOf": [
                    {"type": "null"},
                    obj({"account": s, "person": s, "because": s}),
                    obj({"phone": s, "zone": s, "because": s}),
                ]
            },
            "why": s,
        }
    )
    ask = obj({"search": {"type": "string", "enum": [*FILTERS, AROUND]}, "filters": filters})
    return {
        **obj(
            {
                "searches": {"type": "array", "items": ask},
                "answer": obj({"parts": {"type": "array", "items": part}}),
            },
            required=(),
        ),
        "$defs": {"filters": obj(dict.fromkeys((*names, *_AROUND_FILTERS), s), required=())},
    }


def read_reply(obj: Mapping[str, Any]) -> list[Ask] | ClaimAnswer:
    """The searches or the answer a reply holds. BadModelOutput says what is wrong with it."""
    held = {k: v for k, v in obj.items() if v not in (None, [], {})}
    if len(held) != 1 or not set(held) <= {"searches", "answer"}:
        raise BadModelOutput('a reply holds either "searches" or "answer", and one of them', None)
    try:
        json.dumps(held, ensure_ascii=False).encode()
    except (UnicodeEncodeError, RecursionError):  # "\ud83d" alone: no log or database takes it
        raise BadModelOutput("a reply holds half of a character pair", None) from None
    try:
        if "answer" in held:
            return ClaimAnswer.model_validate(held["answer"])
        if not isinstance(held["searches"], list):
            raise BadModelOutput('"searches" is a list', None)
        return [Ask.model_validate(x) for x in held["searches"]]
    except ValidationError as err:
        # where and what, without the value: it may be words no record holds
        what = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in err.errors()[:5])
        raise BadModelOutput(f"wrong shape: {what}", None) from None


# ---------------------------------------------------------------- the document's own words

MAX_PARAGRAPH = 1_500  # characters of one paragraph a prompt prints
MAX_DEFINING = 8  # paragraphs that define a claim's words, at most
_NAME = r"[\"“](?:the )?([^\"“”()]{2,60})[\"”]"
_IN_BRACKETS = re.compile(_NAME)  # (the "TARGET PHONE"), ("ORLOV" or "SUBJECT-1")
_CALLED = re.compile(rf"\b(?:as|by|called|named|nicknamed|the) {_NAME}")  # known as "HAL"
_FROM_BEFORE = re.compile(
    r"\b(?:later|earlier|(?:the )?(?:next|same|following|previous)"
    r" (?:day|morning|afternoon|evening|night|week|month|hour)"
    r"|that (?:day|morning|afternoon|evening|night|week)|day after|day before"
    r"|again|also|then|after the|before the|the theft|the call|the message)\b",
    re.I,
)
_ITS_CLOCK = re.compile(r"\ball (?:dates and )?times\b.{0,80}\b(?:are|is|in)\b", re.I | re.S)


def _defines(text: str) -> set[str]:
    """The names a paragraph gives in quotes: whole in capitals, or anywhere in brackets."""
    out = {m[1].strip(" .,") for m in _CALLED.finditer(text) if m[1].strip() == m[1].upper()}
    for part in re.findall(r"\(([^()]*)\)", text):
        out |= {m[1].strip(" .,") for m in _IN_BRACKETS.finditer(part)}
    return {x for x in out if re.search(r"[^\W\d_]{2}", x)}


def document_words(conn: sqlite3.Connection, claim: Claim) -> str:
    """What the government document itself says that the claim's words lean on: its paragraph, the
    paragraph before it when the claim counts from something said there, and the paragraphs that
    define a name the claim uses ("the SEARCH", "CW-1"). It tells a reader what the claim means;
    it is the government's word and never evidence, and the prompt says so."""
    rows = conn.execute(
        "SELECT q.id, q.text FROM govdoc_paragraphs p JOIN govdoc_paragraphs q"
        " ON q.govdoc_id = p.govdoc_id WHERE p.id = ? ORDER BY q.page, q.para_no, q.id",
        (claim.paragraph_id,),
    ).fetchall()
    at = next((n for n, (i, _) in enumerate(rows) if i == claim.paragraph_id), None)
    if at is None:
        return "(nothing more)"

    def cut(text: str) -> str:
        text = " ".join(text.split())
        return text if len(text) <= MAX_PARAGRAPH else text[:MAX_PARAGRAPH] + " [cut here]"

    own = cut(rows[at][1])
    out = []
    if _plain(re.sub(r"^\s*\d+\. ", "", own)) != _plain(claim.text):
        out.append(f"The paragraph the claim stands in: {own}")
    read = claim.text
    if at and _FROM_BEFORE.search(claim.text):
        out.append(f"The paragraph before it: {cut(rows[at - 1][1])}")
        read = f"{claim.text} {own}"
    held = _QUOTED.sub(" ", read)
    kept = 0
    for n, (_, text) in enumerate(rows):
        if n == at or kept == MAX_DEFINING:
            continue
        names = [d for d in _defines(text) if re.search(rf"(?<!\w){re.escape(d)}(?!\w)", held)]
        if names or _ITS_CLOCK.search(text):
            kept += 1
            what = f" ({', '.join(sorted(names))})" if names else ""
            out.append(f"A paragraph that says what its words stand for{what}: {cut(text)}")
    return "\n".join(out) or "(nothing more)"


# ---------------------------------------------------------------- searches


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Asked:
    """One search a reply asked for, with what code printed for it."""

    n: int  # its number in the claim's search, from 1
    search: str
    filters: dict[str, str]
    text: str
    total: int | None  # records found; None for `around` and for a search that did not run
    ok: bool

    def payload(self) -> dict[str, Any]:
        return {
            "n": self.n,
            "search": self.search,
            "filters": dict(self.filters),
            "ok": self.ok,
            "total": self.total,
            "chars": len(self.text),
            "sha256": _sha(self.text),
        }

    def head(self) -> str:
        return f"[search {self.n}] {self.search} {json.dumps(self.filters, ensure_ascii=False)}"


def run_search(
    records: RecordSearch, n: int, search: str, filters: Mapping[str, str | int], marker: str
) -> Asked:
    """One search, run by code. A search that cannot be run comes back as text that says why,
    and so does one whose request or answer holds the marker."""
    asked = {k: str(v) for k, v in filters.items()}
    total: int | None = None
    ok = True
    try:
        if search == AROUND:
            unknown = sorted(set(asked) - set(_AROUND_FILTERS))
            if unknown or not asked.get("record"):
                raise SearchError('around takes "record", a record\'s id, and "n"')
            near = asked.get("n") or "10"
            if not near.isdigit():
                raise SearchError("n is a whole number")
            text = records.around(asked["record"], int(near))
        else:
            found = records.run(search, asked)
            text, total = found.text, found.total
    except (SearchError, TypeError, ValueError, OverflowError) as err:
        text, ok = f"Cannot search: {err}", False
    out = Asked(n, search, asked, text, total, ok)
    if marker in out.text or marker in out.head():
        # only a request that repeats the marker can print it: nothing of it goes back in
        return Asked(n, "refused", {}, "Cannot search: it holds the data marker.", None, False)
    return out


def carried(asked: Sequence[Asked], room: int) -> tuple[str, list[int]]:
    """The searches as one prompt prints them in at most `room` characters, and the numbers of
    those whose answers were cut. The oldest answers go first; the newest one alone over the
    room keeps its start. A cut is always said where it was made."""
    if not asked:
        return "(none yet)", []
    gone = {a.n: f"{a.head()}\n(Its answer is left out here to save room. Ask it again if you "
                 "need it.)" for a in asked}  # fmt: skip
    left = room - sum(len(g) + 2 for g in gone.values())
    whole: dict[int, str] = {}
    cut: list[int] = []
    for a in reversed(asked):
        text = f"{a.head()}\n{a.text}"
        if not cut and len(text) - len(gone[a.n]) <= left:
            whole[a.n] = text
            left -= len(text) - len(gone[a.n])
            continue
        cut.append(a.n)
        if a is asked[-1]:
            keep = a.text[: max(0, left)].rpartition("\n")[0]
            whole[a.n] = (
                f"{a.head()}\n{keep}\n(The rest of this answer is left out to save room. Narrow "
                "the search to read it.)"
            )
    return "\n\n".join(whole.get(a.n, gone[a.n]) for a in asked), sorted(cut)


# ---------------------------------------------------------------- code's checks

_QUOTED = re.compile(r"[\"“]([^\"“”]+)[\"”]")


def _plain(text: str) -> str:
    return f" {' '.join(re.findall(r'[^\W_]+', text.casefold()))} "


def _as_printed(text: str) -> str:
    """What a search printed, in words: a line break stands there as \\n, which is no letter of the
    word behind it, and a link's %20 is also read as the space it stands for."""
    text = re.sub(r"\\+[nrt]", " ", text)
    return _plain(text) + (_plain(claim_answer._unescaped(text)) if "%" in text else "")


def _own_words(part: claim_answer.Part) -> list[str]:
    """What a part says in the model's own words."""
    return [part.why, *([part.confirm.because] if part.confirm else [])]


def _refusals(
    check: AnswerCheck, claim: str, answer: ClaimAnswer, printed: Iterable[str]
) -> list[str]:
    """`problems`, where a check that breaks refuses the answer and never the whole step: what code
    could not check is not let through, and the claims after it are still searched."""
    long = max(len(claim), *(len(p.why) for p in answer.parts), 0) if answer.parts else 0
    if long > MAX_CHECKED:
        return [f"code checks a claim or a reason of up to {MAX_CHECKED} characters: shorten it"]
    try:
        return problems(check, claim, answer, printed)
    except Exception:  # noqa: BLE001
        return ["code could not check this answer: put it in simpler parts, or leave it open"]


def problems(
    check: AnswerCheck, claim: str, answer: ClaimAnswer, printed: Iterable[str]
) -> list[str]:
    """Why an answer is refused; empty when every check passed. The checks of
    core/audit/claim_answer.py, then two on the model's own sentences, which the claim page
    shows: any words they quote stand in the claim, a cited record or a search answer, and they
    use no word Mabillon never uses."""
    out = check.problems(claim, answer)
    printed = tuple(printed)
    held = _as_printed(" ".join((claim, *printed)))

    def lines(p: claim_answer.Part) -> list[str]:
        read = [x for text in printed for x in text.splitlines()]
        return [claim, *(check.search.line(r.id) for r in p.records), *read]

    for p in answer.parts:
        cited = _as_printed(" ".join(check.search.line(r.id) for r in p.records))
        for text in _own_words(p):
            for w in _QUOTED.findall(text):
                marks = not _plain(w).strip()  # marks alone, such as "?", stand as they are
                if marks and any(w in x for x in (claim, *printed)):
                    continue
                if marks or not (
                    _plain(w) in held
                    or _plain(w) in cited
                    or claim_answer._marked_in(w, lines(p))
                    or check.search.saved_for(w, text)
                ):
                    out.append(
                        f"part {p.words[:60]!r}: the reason quotes words no record it read"
                        f" holds: {w!r}; copy them letter for letter or leave the quotation marks"
                        " out"
                    )
            if FORBIDDEN_WORDS.search(_QUOTED.sub(" ", text)):
                out.append(
                    f"part {p.words[:60]!r}: the reason uses a word Mabillon never uses: say what"
                    " the record shows, or that these files do not hold it"
                )
    return list(dict.fromkeys(out))


def loggable(reasons: Iterable[str], claim: str, answer: ClaimAnswer) -> list[str]:
    """The reasons as the log keeps them, without the words they refused: a quote no record
    holds is never stored as one (CLAUDE.md). The stored model call still has the reply."""
    words = {r.quote for p in answer.parts for r in p.records}
    words |= {w for p in answer.parts for t in _own_words(p) for w in _QUOTED.findall(t)}
    words |= {p.words for p in answer.parts if p.words not in claim}
    shown = {repr(w) for w in words if w} | {repr(w[:60]) for w in words if w}
    out = []
    for r in reasons:
        for w in sorted(shown, key=lambda w: (-len(w), w)):
            r = r.replace(w, "(words not kept)")
        out.append(r)
    return out


def part_sha256(
    conn: sqlite3.Connection, claim_id: str, claim_sha: str, n: int, part: Mapping[str, Any]
) -> str:
    """What an examiner's decision on part n holds for: the claim as it stood, the part with its
    quotes, searches and reason, and the records it cites as the case stores them."""
    from core import pipeline

    return _sha(
        canonical_json(
            {
                "claim_id": claim_id,
                "claim": claim_sha,
                "n": n,
                "part": dict(part),
                "records": [pipeline._cited(conn, r["id"]) for r in part.get("records", [])],
            }
        )
    )


# ---------------------------------------------------------------- the step


@dataclass
class Round:
    n: int
    kind: Literal["searches", "answer", "refused", "unusable"]
    call: ModelCall | None
    cut: list[int]  # searches whose answers this round's prompt left out
    asked: list[Asked] = field(default_factory=list)  # what the reply asked for, and got
    reasons: list[str] = field(default_factory=list)  # why the reply was not used, as logged


@dataclass
class Outcome:
    """What the search of one claim ended with. `answered`: an answer that passed code's checks.
    `refused`: two replies did not pass. `unfinished`: the search has not ended, or the model
    stopped answering part way. `no room`: the claim and the case's overview leave the model
    no room to read a search. `answer` is what stands: with a second reading, each part it did not
    find to hold is open there, and `second` keeps the first findings and its reasons."""

    claim_id: str
    claim_sha256: str
    marker: str
    outcome: Literal["answered", "refused", "unfinished", "no room"] = "unfinished"
    rounds: list[Round] = field(default_factory=list)
    answer: ClaimAnswer | None = None
    second: second_reading.Reading | None = None

    @property
    def asked(self) -> list[Asked]:
        return [a for r in self.rounds for a in r.asked]


def versions() -> dict[str, str]:
    """The code an entry was made with: verify-bundle runs an entry again only on the same."""
    return {
        "claim_search": VERSION,
        "record_search": record_search.VERSION,
        "claim_answer": claim_answer.VERSION,
        "second_reading": second_reading.VERSION,
    }


def _marker(conn: sqlite3.Connection, claim_id: str, claim_sha: str, *texts: str) -> str:
    """A random marker that none of the texts holds. A claim searched before keeps its marker,
    so a run that resumes gets its stored answers back instead of asking again."""
    for (payload_json,) in conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq DESC", (ROUND_ACTION,)
    ):
        p = json.loads(payload_json)
        if p.get("claim_id") == claim_id and p.get("claim_sha256") == claim_sha:
            old = str(p.get("marker", ""))
            if re.fullmatch(r"[0-9a-f]{32}", old) and not any(old in t for t in texts):
                return old
            break
    while True:
        new = secrets.token_hex(16)
        if not any(new in t for t in texts):
            return new


class ClaimSearch:
    """The step. `max_prompt_tokens` is the most one prompt may hold (a local model's window less
    the room for its answer); None leaves only the limit on search answers. `second` reads each
    answer that passed once more; the app never runs without it (`create`)."""

    def __init__(
        self,
        model: JsonModel,
        conn: sqlite3.Connection,
        *,
        template: str | None = None,
        prompts_dir: Path = PROMPTS_DIR,
        max_prompt_tokens: int | None = None,
        recorder: CallRecorder | None = None,
        second: second_reading.SecondReader | None = None,
    ) -> None:
        self.model = model
        self.conn = conn
        self.second = second
        self.template = template if template is not None else load_prompt(PROMPT_FILE, prompts_dir)
        missing = PLACEHOLDERS - required_placeholders(self.template)
        if missing:
            raise ValueError(f"claim search prompt lacks placeholders: {sorted(missing)}")
        self.prompt_version = prompt_version(self.template)
        self.max_prompt_tokens = max_prompt_tokens
        self.recorder = recorder if recorder is not None else CallRecorder()
        self.model_runs: tuple[ModelRun, ...] = ()
        self._schema = reply_schema()
        self._records: RecordSearch | None = None

    def _open(self) -> tuple[RecordSearch, AnswerCheck]:
        """The searches over the case as it now stands. `run` opens them again for each audit."""
        if self._records is None:
            self._records = RecordSearch(self.conn)
        return self._records, AnswerCheck(self.conn, self._records)

    def _fill(self, **rest: str) -> str:
        return fill_prompt(self.template, rest)

    def search(
        self,
        claim: Claim,
        on_round: Callable[[Outcome, Round], None] | None = None,
        marker: str | None = None,
        on_second: Callable[[Outcome, second_reading.Try], None] | None = None,
    ) -> Outcome:
        """One claim's search. on_round gets each round as soon as it is done, on_second each call
        of the second reading. Writes nothing."""
        from core.audit.testability import row_sha256

        records, check = self._open()
        overview = records.overview()
        document = document_words(self.conn, claim)
        sha = row_sha256(claim)
        marker = marker or _marker(self.conn, claim.id, sha, claim.text, overview, document)
        out = Outcome(claim.id, sha, marker)
        limit, tries, refused = MAX_ROUNDS, 0, "(nothing was refused)"
        n = 0
        while n < limit:
            n += 1
            turn = _turn(n, limit, bool(tries))
            given = {
                "marker": out.marker,
                "claim": claim.text,
                "document": document,
                "overview": overview,
                "refused": refused,
                "turn": turn,
            }
            bare = self._fill(**given, searches="")
            room = MAX_SEARCH_CHARS
            if self.max_prompt_tokens is not None:
                fixed = len(self.template) / PROMPT_CHARS_PER_TOKEN
                left = (self.max_prompt_tokens - fixed) * CHARS_PER_TOKEN
                room = min(room, int(left) - (len(bare) - len(self.template)))
            if room < MIN_SEARCH_CHARS:
                out.outcome = "no room"
                break
            searches, cut = carried(out.asked, room)
            prompt = self._fill(**given, searches=searches)
            reply, call = self._ask(claim.id, prompt)
            this = Round(n, "unusable", call, cut)
            out.rounds.append(this)
            if isinstance(reply, list) and n < limit:
                start = len(out.asked)
                this.kind = "searches"
                this.asked = [
                    run_search(records, start + i, a.search, a.filters, out.marker)
                    for i, a in enumerate(reply[:MAX_SEARCHES], 1)
                ]
            else:
                if isinstance(reply, ClaimAnswer):
                    read = (document, overview, *(a.text for a in out.asked))
                    check.who.document = document
                    why = _refusals(check, claim.text, reply, read)
                    this.kind = "refused" if why else "answer"
                    this.reasons = loggable(why, claim.text, reply)
                    if not why:
                        out.answer, out.outcome = reply, "answered"
                    said = json.dumps(reply.model_dump(), ensure_ascii=False)
                else:
                    late = "the last round takes only an answer, not more searches"
                    why = this.reasons = [reply if isinstance(reply, str) else late]
                    said = "(not usable)"
                if why:
                    tries += 1
                    refused = _defuse(
                        f"{said}\nRefused because:\n" + "\n".join(f"- {x}" for x in why),
                        out.marker,
                    )
                    limit = max(limit, n + 1) if tries == 1 else limit
            if on_round is not None:
                on_round(out, this)
            if out.answer is not None:
                break
            if tries > 1:
                out.outcome = "refused"
                break
        if out.answer is not None and self.second is not None:
            out.second = self.second.start(records, claim.text, document, out.answer, out.marker)
        if out.second is not None and self.second is not None:
            # nothing stands until it is read, also when the model stops here
            out.answer, out.outcome = None, "unfinished"
            self.second.read(
                out.second, claim.id, lambda t: on_second(out, t) if on_second else None
            )
            out.answer, out.outcome = out.second.standing(), "answered"
        return out

    def _ask(self, claim_id: str, prompt: str) -> tuple[list[Ask] | ClaimAnswer | str, Any]:
        """The reply, or why it was not usable, and the recorded call."""
        run_id = model_run_id(self.model)
        if run_id is None:
            return "model has no run id", None
        try:
            return run_json_call(
                self.model, self.recorder, run_id, (claim_id,), prompt, self._schema, read_reply
            )
        except BadModelOutput as err:
            return err.reason, err.call

    def run(
        self,
        conn: sqlite3.Connection,
        run_id: str,
        claims: Sequence[Claim],
        clock: Callable[[], datetime] | None = None,
    ) -> dict[str, Outcome]:
        """The search of each claim, after the audit run_id is complete. Each round is stored
        and logged as it ends, in its own transaction, so none is open while the model works. A
        model that stops answering (CloudPaused, ModelUnavailable) stops the step; the claims
        searched so far keep their answers and the audit's verdicts stand."""
        if conn is not self.conn:
            raise ValueError("the claim search was built for another case")
        if not claims:
            return {}
        from core import pipeline
        from core.audit.testability import claim_sha256
        from core.review import audit_log

        def now() -> datetime:
            return clock() if clock is not None else datetime.now(UTC)

        self._records = None
        with conn:
            for m in self.model_runs:
                pipeline.store_model_run(conn, m, run_id)

        def log_round(out: Outcome, r: Round) -> None:
            with conn:
                if r.call is not None:
                    conn.execute(pipeline.CALL_SQL, pipeline.call_row(r.call))
                ids = [r.call.id] if r.call is not None else []
                payload = {
                    "run_id": run_id,
                    **round_entry(out, r),
                    "cut": r.cut,
                    "model_call_id": ids[0] if ids else None,
                    "model_calls": pipeline.calls_digest(conn, ids),
                }
                audit_log.append(conn, now(), "system", ROUND_ACTION, payload)

        def log_second(out: Outcome, t: second_reading.Try) -> None:
            assert self.second is not None  # noqa: S101  it made the call
            with conn:
                if t.call is not None:
                    conn.execute(pipeline.CALL_SQL, pipeline.call_row(t.call))
                ids = [t.call.id] if t.call is not None else []
                payload = {
                    "run_id": run_id,
                    **second_entry(out, t),
                    "prompt_version": self.second.prompt_version,
                    "prompt_sha256": t.prompt_sha256,
                    "model_call_id": ids[0] if ids else None,
                    "model_calls": pipeline.calls_digest(conn, ids),
                }
                audit_log.append(conn, now(), "system", second_reading.ACTION, payload)

        done: dict[str, Outcome] = {}
        for claim in claims:
            out = done[claim.id] = self.search(claim, log_round, on_second=log_second)
            if claim_sha256(conn, claim.id) != out.claim_sha256:
                raise InvariantViolation(f"{claim.id}: the claim changed while it was searched")
            with conn:
                entry = {"run_id": run_id, **answer_entry(conn, out)}
                audit_log.append(conn, now(), "system", ANSWER_ACTION, entry)
        return done


def round_entry(out: Outcome, r: Round) -> dict[str, Any]:
    """What a claim_search.round entry says that follows from the claim, the records and the
    reply alone, so `replay` gives it again."""
    return {
        "claim_id": out.claim_id,
        "claim_sha256": out.claim_sha256,
        "versions": versions(),
        "marker": out.marker,
        "round": r.n,
        "reply": r.kind,
        "reasons": r.reasons,
        "asked": [a.payload() for a in r.asked],
    }


def second_entry(out: Outcome, t: second_reading.Try) -> dict[str, Any]:
    """The same for a claim_search.second_reading entry."""
    assert out.second is not None  # noqa: S101
    return {
        "claim_id": out.claim_id,
        "claim_sha256": out.claim_sha256,
        "versions": versions(),
        **second_reading.entry(out.second, t),
    }


def answer_entry(conn: sqlite3.Connection, out: Outcome) -> dict[str, Any]:
    """The claim_search.answer entry: the parts that passed code's checks with the hash a
    decision on each names, or why there is none. A part's finding is the one that stands; its
    "second" holds the first finding and what the second reading said of it."""
    parts = [
        {**p.model_dump(), "second": out.second.payload(n) if out.second else None}
        for n, p in enumerate(out.answer.parts if out.answer else (), 1)
    ]
    return {
        "claim_id": out.claim_id,
        "claim_sha256": out.claim_sha256,
        "versions": versions(),
        "outcome": out.outcome,
        "rounds": len(out.rounds),
        "searches": len(out.asked),
        "reasons": out.rounds[-1].reasons if out.rounds else [],
        "parts": parts,
        "part_sha256": [
            part_sha256(conn, out.claim_id, out.claim_sha256, n, p) for n, p in enumerate(parts, 1)
        ],
    }


Reply = tuple[str, str, str | None]  # a stored call's raw text, outcome and error


class _NoMoreReplies(Exception):
    pass


class _Replay(ClaimSearch):
    """The step with a claim's stored replies (raw text, outcome, error) in place of a model."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        replies: Iterable[Reply],
        second: Sequence[Reply] | None,
    ) -> None:
        super().__init__(
            None,  # type: ignore[arg-type]
            conn,
            template=" ".join(f"{{{p}}}" for p in sorted(PLACEHOLDERS)),
            second=None if second is None else second_reading.StoredReader(second, _NoMoreReplies),
        )
        self._replies = iter(replies)

    def _ask(self, claim_id: str, prompt: str) -> tuple[list[Ask] | ClaimAnswer | str, Any]:
        reply = next(self._replies, None)
        if reply is None:
            raise _NoMoreReplies
        try:
            return read_stored(*reply, read_reply), None
        except BadModelOutput as err:
            return err.reason, None


def replay(
    conn: sqlite3.Connection,
    claim: Claim,
    marker: str,
    replies: Sequence[Reply],
    second: Sequence[Reply] | None = None,
) -> tuple[Outcome, bool]:
    """The same search again with no model: each stored reply goes through the code a live one
    goes through. `second` holds the second reading's; None for a search made without that step.
    With it, whether the search came to an end; it does not when the replies run out first."""
    from core.audit.testability import row_sha256

    step = _Replay(conn, replies, second)
    seen: list[Outcome] = []
    try:
        return step.search(claim, lambda out, _r: seen.append(out), marker), True
    except _NoMoreReplies:
        return (seen[-1] if seen else Outcome(claim.id, row_sha256(claim), marker)), False


def missing_from_prompt(
    conn: sqlite3.Connection, prompt: str, claim: Claim, before: Sequence[Asked], cut: Sequence[int]
) -> list[str]:
    """What a round's stored prompt should hold and does not: the claim, what the case holds,
    and each search asked before it with its whole answer unless the entry says it was cut."""
    want = {
        "the claim": claim.text,
        "what the document says": document_words(conn, claim),
        "what the case holds": RecordSearch(conn).overview(),
    }
    for a in before:
        want[f"search {a.n}"] = a.head() if a.n in cut else f"{a.head()}\n{a.text}"
    return [name for name, text in want.items() if text not in prompt]


def _turn(n: int, limit: int, tried: bool) -> str:
    out = f"This is round {n} of {limit}. "
    if n >= limit:
        out += "It is the last one: reply with your answer. A search would not be run."
    else:
        out += "Reply with more searches, or with your answer."
    if tried:
        out += (
            " Your last reply was refused, for the reasons given in the refused block. You can"
            " send one more answer; if it is refused too, the claim has none."
        )
    return out


def _defuse(text: str, marker: str) -> str:
    """The model's own reply goes back between the marker lines, so it may not hold one."""
    return text.replace(marker, "(marker)")


class _WithRoom:
    """The local model with room for a whole answer: its other settings are the case's."""

    def __init__(self, model: LocalModel, params: Any) -> None:
        self._model = model
        self.name, self.sha256 = model.name, model.sha256
        self.params = dataclasses.replace(params, max_tokens=LOCAL_ANSWER_TOKENS)

    def generate_json(self, prompt: str, schema: Mapping[str, Any], params: Any = None) -> Any:
        return self._model.generate_json(prompt, schema, params or self.params)


def draft_prompt() -> str:
    """The unsigned draft, for development runs and tests. The app loads only the signed copy
    (`create` with no template), so it cannot run this step before there is one."""
    return prompt_body(DRAFT_PROMPT.read_text(encoding="utf-8"))


def create(
    conn: sqlite3.Connection,
    *,
    model: LocalModel | None = None,
    template: str | None = None,
    second_template: str | None = None,
    cloud: Any = None,
    cloud_model: Any = None,
) -> ClaimSearch:
    """The step on the case's model, with its own model run: the local model, or with `cloud`
    (or a stand-in `cloud_model`) the cloud model of a case that opted in. The second reading
    has a run of its own on the same model. The app gives no template, so it needs both signed
    prompts; only a development run that gives one for the search can leave the second out."""
    text = template if template is not None else load_prompt(PROMPT_FILE)
    if template is None and second_template is None:
        second_template = load_prompt(second_reading.PROMPT_FILE)
    window: int | None = None
    if cloud is None and cloud_model is None:
        model = model or load_model(load_config())
        params = getattr(model, "params", None)
        if dataclasses.is_dataclass(params) and hasattr(params, "n_ctx"):
            window = params.n_ctx - LOCAL_ANSWER_TOKENS
            model = _WithRoom(model, params)

    def opened(purpose: str, prompt: str, schema: dict[str, Any], version: str) -> OpenedRun:
        return open_job_run(
            conn,
            purpose,
            prompt,
            model=model,
            cloud=cloud,
            cloud_model=cloud_model,
            schema=schema,
            code_version=version,
        )

    first = opened(PURPOSE, text, reply_schema(), VERSION)
    runs, second = (first.run,), None
    if second_template is not None:
        sr = second_reading
        again = opened(sr.PURPOSE, second_template, sr.reply_schema(), sr.VERSION)
        runs = (first.run, again.run)
        second = sr.SecondReader(again.port, template=second_template, recorder=again.recorder)
    step = ClaimSearch(
        first.port,
        conn,
        template=text,
        max_prompt_tokens=window,
        recorder=first.recorder,
        second=second,
    )
    step.model_runs = runs
    return step


# ---------------------------------------------------------------- what the claim page reads


@dataclass(frozen=True)
class Decided:
    accepted: bool
    actor: str
    at_utc: str
    reason: str


@dataclass(frozen=True)
class ShownPart:
    n: int
    sha256: str
    part: claim_answer.Part
    current: bool  # the claim and the cited records are as they were when code checked the part
    decided: Decided | None  # an expert's latest decision on exactly this part
    # the first finding ("first") and what the second reading said of it ("says", "about", "why")
    second: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class Shown:
    """The end of one claim's search, as the claim page's card shows it."""

    claim_id: str
    run_id: str
    model: str  # the model that proposed it
    outcome: str
    parts: tuple[ShownPart, ...]
    searches: tuple[Mapping[str, Any], ...]  # every search asked, from the round entries
    files: tuple[tuple[str, str], ...]  # (source id, what its file can and cannot hold)

    @property
    def undecided(self) -> int:
        return sum(p.current and p.decided is None for p in self.parts)


def _entries(conn: sqlite3.Connection, action: str, claim_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq", (action,)
    )
    return [p for (raw,) in rows if (p := json.loads(raw)).get("claim_id") == claim_id]


def decisions(conn: sqlite3.Connection, claim_id: str) -> dict[str, Decided]:
    """Part hash -> an expert's latest decision on it."""
    out: dict[str, Decided] = {}
    for at, actor, action, raw in conn.execute(
        "SELECT at_utc, actor, action, payload_json FROM audit_log WHERE action IN (?, ?)"
        " ORDER BY seq",
        (ACCEPT_ACTION, REJECT_ACTION),
    ):
        p = json.loads(raw)
        if p.get("claim_id") == claim_id and actor.startswith("expert:"):
            out[str(p.get("part_sha256"))] = Decided(
                action == ACCEPT_ACTION, actor, at, str(p.get("reason") or "")
            )
    return out


def shown(conn: sqlite3.Connection, run: Mapping[str, Any] | None, claim_id: str) -> Shown | None:
    """What the search in the audit `run` shows (a verdict re-run: the audit it took its evidence
    from) proposed for a claim; None when that audit did not search it."""
    from core.audit.testability import claim_sha256

    if not run or "run_id" not in run:
        return None
    source = str(run.get("evidence_from_run", run["run_id"]))
    ended = [p for p in _entries(conn, ANSWER_ACTION, claim_id) if p.get("run_id") == source]
    rounds = [p for p in _entries(conn, ROUND_ACTION, claim_id) if p.get("run_id") == source]
    if not ended and not rounds:
        return None
    stopped = {"outcome": "unfinished", "parts": [], "part_sha256": [], "claim_sha256": ""}
    last = ended[-1] if ended else stopped
    sha = claim_sha256(conn, claim_id)
    made = decisions(conn, claim_id)
    parts = []
    for n, (p, want) in enumerate(zip(last["parts"], last["part_sha256"], strict=True), 1):
        same = sha == last["claim_sha256"] and part_sha256(conn, claim_id, sha, n, p) == want
        held = claim_answer.Part.model_validate({k: v for k, v in p.items() if k != "second"})
        parts.append(ShownPart(n, want, held, same, made.get(want), p.get("second")))
    model = conn.execute(
        "SELECT model_name FROM model_runs WHERE pipeline_run_id = ? AND purpose = ?",
        (source, PURPOSE),
    ).fetchone()
    return Shown(
        claim_id,
        source,
        model[0] if model else "",
        last["outcome"],
        tuple(parts),
        tuple(a for p in rounds for a in p.get("asked", ())),
        files_searched(conn),
    )


def files_searched(conn: sqlite3.Connection) -> tuple[tuple[str, str], ...]:
    """Each phone's file and how much of the phone it can hold, so an empty search is read
    against it."""
    out = []
    for sid, fidelity, payload in conn.execute(
        "SELECT s.id, s.fidelity, c.payload_json FROM sources s"
        " LEFT JOIN source_coverage c ON c.source_id = s.id"
        " WHERE s.id IN (SELECT source_id FROM devices) ORDER BY s.id"
    ):
        said = {
            "full_extraction": "a full extraction of the apps it parsed. Other apps on the phone"
            " are not in it",
            "curated_report": "a report whose maker chose what it holds, so records may be missing"
            " from it",
        }.get(fidelity, "how much of the phone it holds is not known")
        whole = json.loads(payload).get("apps_read_in_full") if payload else None
        if whole is not None:
            said += f". Apps read in full: {', '.join(sorted(whole)) or 'none'}"
        out.append((str(sid), said))
    return tuple(out)


def search_words(asked: Mapping[str, Any], cite: Callable[[str], str] = str) -> str:
    """A search in plain words, with what it found: "messages with ORLOV, after 2026-03-05: 12
    found". What the model asked for goes through `cite`; the rest, and the count, is code's."""
    f = {k: str(v) for k, v in dict(asked.get("filters") or {}).items() if str(v)}
    page = f.pop("page", "1")
    kind = str(asked.get("search"))
    if kind == AROUND:
        return f"the messages around {cite(f.get('record', ''))}"
    if kind not in FILTERS:
        return "a search that code did not run"
    said = []
    order = list(FILTERS[kind])
    for k, v in sorted(f.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99):
        if k in ("files", "newest"):
            said.append({"files": "with files", "newest": "newest first"}[k])
        else:
            said.append(f"{ {'text': 'the words'}.get(k, k.replace('_', ' ')) } {cite(v)}".strip())
    out = f"{kind}: {', '.join(said) or 'all'}"
    if asked.get("ok") is False:
        return f"{out}: code could not run it"
    total = asked.get("total", asked.get("found"))
    out += f": {total} found"
    if isinstance(total, int) and total > PAGE and "ok" in asked:
        out += f", page {cite(page)} of {-(-total // PAGE)} read"
    return out
