"""The day of a paragraph that writes none: a model names the earlier sentence, code checks it.

"At 9:14 p.m. he texted ROSS" stands in one paragraph and its date in an earlier one. Word lists
cannot tell whether that date is this paragraph's day: strict enough to be never wrong, they found
one day in four (2026-12-24). So the case's model reads the document once, before any claim is
proposed, and names for such a paragraph the earlier paragraph that writes its day, the date, and
the words that tie the two.

Code keeps an answer only when
- the paragraph writes no date itself, and is named once;
- the other one stands before it in the same document and writes that date word for word, outside
  quoted words, as a single day: not one end of a stretch of days, not "before" or "about" it;
- the tie is the paragraph's own words;
- the paragraph does not move to another day ("the next day", "two days later"); and
- no time of the paragraph may be past the midnight of an evening told of there.
Everything else is dropped, and the claim then says no day. The dated sentence goes to the claim
model as the paragraph's one earlier place (core/claims/places.py). That model may still leave the
date out, and the claim page names the paragraph a date came from.

The job runs only when its signed prompt is there, and only in a case on the cloud model: no local
model has passed the test for it. When the call fails, or the document is too long for one call,
it goes on without days and the end of the proposal says so. A key, credit, rate or network
failure stops the proposal as in every other job. It never proposes, changes or judges a claim.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError

from core.audit._llm_json import (
    PROMPTS_DIR,
    BadModelOutput,
    CallRecorder,
    JsonModel,
    fill_prompt,
    load_prompt,
    model_run_id,
    required_placeholders,
    run_json_call,
)
from core.audit._local_model import open_job_run
from core.claims import places, pointers
from core.claims.extract import span_in, span_pattern
from core.claims.places import Place
from core.contracts import GovDocParagraph, ModelRun

DAY_RULES_VERSION = "1.0.0"
PROMPT_FILE = "claim_days.md"
PURPOSE = "claim days"
MAX_DAYS = 400
# The longest prompt sent. Opus 5.5 reads 1,000,000 tokens, about 2.5 million characters, and the
# API takes 32 MB (Anthropic's documentation, 2026-12-24). At one token for every character, far
# worse than any text, this still fits.
MAX_PROMPT_CHARS = 600_000
# The most paragraphs without a date asked about at once. An answer may hold 16,000 tokens, the
# model's thinking included. A day takes up to 170 characters, about 150 tokens at the 0.88 tokens
# a character billed on 2026-12-24 (claim proposal, medium effort), so about 107 days fit. On 11
# development documents the model named a day for 17% of these paragraphs (headings, footnotes and
# table rows count too), so at 600 the answer is about full. An answer cut off before that ends the
# same way: no days, and the proposal says so.
MAX_UNDATED = 600
MAX_ANSWER_CHARS = 80_000
# 16,000 tokens took about 160 seconds at that run's speed; every other call gives up after 120.
TIMEOUT_SECONDS = 600.0

DAYS_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "days": {
            "type": "array",
            "maxItems": MAX_DAYS,
            "items": {
                "type": "object",
                "properties": {
                    "paragraph": {"type": "integer"},
                    "from": {"type": "integer"},
                    "date": {"type": "string", "minLength": 1, "maxLength": 60},
                    "tie": {"type": "string", "minLength": 1, "maxLength": 300},
                },
                "required": ["paragraph", "from", "date", "tie"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["days"],
    "additionalProperties": False,
}


class _DayOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    paragraph: StrictInt
    source: StrictInt = Field(alias="from")
    date: StrictStr = Field(min_length=1, max_length=60)
    tie: StrictStr = Field(min_length=1, max_length=300)


class _DaysOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: list[_DayOut] = Field(max_length=MAX_DAYS)


def _validate(obj: dict[str, Any]) -> list[_DayOut]:
    try:
        return _DaysOut.model_validate(obj).days
    except ValidationError as e:
        raise BadModelOutput(f"wrong shape: {e.errors(include_url=False)}", None) from None


@dataclass(frozen=True)
class NotKept:
    """A day or a link the model named that code did not keep."""

    paragraph_id: str | None  # None when the whole answer was unusable
    reason: str
    model_call_id: str | None


_HEDGED = re.compile(
    r"\b(?:before|after|since|until|through|from|by|prior\s+to|about|around|approximately|than)\s+"
    r"(?:the\s+(?:day|night|evening|morning)\s+of\s+)?$",
    re.IGNORECASE,
)
_RANGE = re.compile(
    rf"\s*(?:,\s*)?(?:{places._JOIN})\s+(?:(?:on|about|approximately|late|early)\s+)*$",
    re.IGNORECASE,
)


def _single_day(text: str, date: str) -> places._Day | str:
    """Where the text writes that date as one day, or why it does not."""
    spans = [m.span() for m in re.finditer(span_pattern(date, text), text)]
    if not spans:
        return "date not written in the earlier paragraph"
    days = places._days(text)
    here = [d for d in days if any(s < d.e and d.s < e for s, e in spans)]
    if len({d.key for d in here}) != 1 or len(here[0].key) == 1:
        return "not one calendar day"
    ends = set()
    for a, b in zip(days, days[1:], strict=False):
        if a.s == b.s or _RANGE.fullmatch(text[a.e : b.s]):
            ends |= {a.s, b.s}
    sure = [d for d in here if d.s not in ends and not _HEDGED.search(text[max(0, d.s - 40) : d.s])]
    return sure[0] if sure else "the date is an end of a period or an estimate"


_MOVES_ON = re.compile(
    r"\b(?:next|following|previous|preceding)\s+(?:day|night|morning|evening|afternoon|week|month"
    r"|year)s?\b|\b(?:days?|nights?|weeks?|months?|years?)\s+(?:later|after|before|earlier|ago"
    r"|prior)\b|\b(?:tomorrow|yesterday|overnight)\b",
    re.IGNORECASE,
)


def _past_midnight(own: str, source: str) -> bool:
    """A time after midnight in an account that began in the evening: it may be the next day."""
    evening = 18 * 60
    mine = [c.at for c in places._clocks(own) or []]
    theirs = [c.at for c in places._clocks(source) or []]
    night = re.search(r"\b(?:night|evening)\b", pointers._unquoted(source), re.IGNORECASE)
    late = night is not None or any(t >= evening for t in (*theirs, *mine))
    return late and any(t < 6 * 60 for t in mine)


def check(answers: Sequence[_DayOut], doc: Sequence[GovDocParagraph]) -> dict[str, Place | str]:
    """By paragraph id: the dated sentence, or why the model's answer is not kept."""
    out: dict[str, Place | str] = {}
    named = [a.paragraph for a in answers]
    for a in answers:
        if not 1 <= a.paragraph <= len(doc):
            continue
        own = doc[a.paragraph - 1]
        if named.count(a.paragraph) > 1:
            out[own.id] = "named more than once"
        elif not 1 <= a.source < a.paragraph:
            out[own.id] = "not an earlier paragraph"
        elif places._days(own.text) or pointers._dated(own.text):
            out[own.id] = "the paragraph writes a date itself"
        elif not span_in(a.tie, own.text):
            out[own.id] = "tie not verbatim in paragraph"
        elif _MOVES_ON.search(pointers._unquoted(own.text)):
            out[own.id] = "the paragraph tells of another day"
        elif _past_midnight(own.text, doc[a.source - 1].text):
            out[own.id] = "a time may be past midnight"
        else:
            source = doc[a.source - 1]
            day = _single_day(source.text, a.date)
            if isinstance(day, str):
                out[own.id] = day
            else:
                out[own.id] = places._date_place(source, places._statement(source.text, day.s), day)
    return out


def numbered(doc: Sequence[GovDocParagraph]) -> str:
    """The document as the prompt shows it. The numbers in brackets are code's own: printed ones
    can be missing or repeat."""
    return "\n".join(f"[{i}] {' '.join(p.text.split())}" for i, p in enumerate(doc, 1))


class DocumentJob[Answer: BaseModel]:
    """One call for each document, before any claim of it is proposed. Its checked answers are kept
    for the paragraphs read after it."""

    schema: dict[str, object]

    def __init__(
        self, model: JsonModel, template: str, recorder: CallRecorder | None = None
    ) -> None:
        if "document" not in required_placeholders(template):
            raise ValueError("the prompt lacks the {document} placeholder")
        self.model = model
        self.template = template
        self.recorder = recorder if recorder is not None else CallRecorder()
        self.model_runs: tuple[ModelRun, ...] = ()
        self.drops: list[NotKept] = []
        self.failed: set[str] = set()  # documents whose call failed or gave nothing usable
        self.too_long: set[str] = set()  # those of them too long to read or answer for at once
        self._found: dict[str, dict[str, tuple[Place, ...]]] = {}

    def needed(self, doc: Sequence[GovDocParagraph]) -> bool:
        raise NotImplementedError

    def read(self, obj: dict[str, Any]) -> list[Answer]:
        raise NotImplementedError

    def kept(
        self, answers: Sequence[Answer], doc: Sequence[GovDocParagraph]
    ) -> list[tuple[str, Place | str]]:
        """By paragraph id: each place code keeps, or why it does not."""
        raise NotImplementedError

    def answer_fits(self, doc: Sequence[GovDocParagraph]) -> bool:
        return True

    def places(self, own: GovDocParagraph, doc: Sequence[GovDocParagraph]) -> tuple[Place, ...]:
        doc = [p for p in doc if p.govdoc_id == own.govdoc_id and p.text.strip()]
        if own.govdoc_id not in self._found:
            self._found[own.govdoc_id] = self._ask(doc) if self.needed(doc) else {}
        return self._found[own.govdoc_id].get(own.id, ())

    def _ask(self, doc: Sequence[GovDocParagraph]) -> dict[str, tuple[Place, ...]]:
        run_id = model_run_id(self.model)
        if run_id is None:
            self.failed.add(doc[0].govdoc_id)
            self.drops.append(NotKept(None, "model has no run id", None))
            return {}
        prompt = fill_prompt(self.template, {"document": numbered(doc)})
        if len(prompt) > MAX_PROMPT_CHARS or not self.answer_fits(doc):
            self.failed.add(doc[0].govdoc_id)
            self.too_long.add(doc[0].govdoc_id)
            self.drops.append(NotKept(None, "document too long for one call; not sent", None))
            return {}
        try:
            answers, call = run_json_call(
                self.model,
                self.recorder,
                run_id,
                (doc[0].govdoc_id,),
                prompt,
                self.schema,
                self.read,
                MAX_ANSWER_CHARS,
            )
        except BadModelOutput as e:
            self.failed.add(doc[0].govdoc_id)
            if getattr(e.__cause__, "too_large", False):
                self.too_long.add(doc[0].govdoc_id)
            self.drops.append(NotKept(None, e.reason, e.call.id if e.call is not None else None))
            return {}
        found: dict[str, tuple[Place, ...]] = {}
        for pid, got in self.kept(answers, doc):
            if isinstance(got, Place):
                found[pid] = (*found.get(pid, ()), got)
            else:
                self.drops.append(NotKept(pid, got, call.id))
        return found


class DayFinder(DocumentJob[_DayOut]):
    schema = DAYS_SCHEMA

    @staticmethod
    def _undated(doc: Sequence[GovDocParagraph]) -> int:
        """How many paragraphs after the first one with a date write none."""
        dated = [bool(places._days(p.text)) for p in doc]
        return dated[dated.index(True) :].count(False) if True in dated else 0

    def needed(self, doc: Sequence[GovDocParagraph]) -> bool:
        return self._undated(doc) > 0

    def answer_fits(self, doc: Sequence[GovDocParagraph]) -> bool:
        return self._undated(doc) <= MAX_UNDATED

    def read(self, obj: dict[str, Any]) -> list[_DayOut]:
        return _validate(obj)

    def kept(
        self, answers: Sequence[_DayOut], doc: Sequence[GovDocParagraph]
    ) -> list[tuple[str, Place | str]]:
        return list(check(answers, doc).items())

    def day(self, own: GovDocParagraph, doc: Sequence[GovDocParagraph]) -> Place | None:
        return next(iter(self.places(own, doc)), None)


def opened(
    conn: sqlite3.Connection,
    job: type[DocumentJob[Any]],
    purpose: str,
    template: str | None,
    *,
    reuse: bool = True,
    cloud: Any = None,
    cloud_model: Any = None,
) -> Any:
    """The job on the case's cloud model; None on a local one, or without a prompt."""
    if template is None or (cloud is None and cloud_model is None):
        return None
    run = open_job_run(
        conn,
        purpose,
        template,
        cloud=cloud,
        cloud_model=cloud_model,
        schema=job.schema,
        reuse=reuse,
        timeout=TIMEOUT_SECONDS,
        drop_too_large=True,
    )
    finder = job(run.port, template, run.recorder)
    finder.model_runs = (run.run,)
    return finder


def create(conn: sqlite3.Connection, **on: Any) -> DayFinder | None:
    """None while the days prompt is not signed: its file is then not there."""
    signed = (PROMPTS_DIR / PROMPT_FILE).is_file()
    template = load_prompt(PROMPT_FILE, PROMPTS_DIR) if signed else None
    return opened(conn, DayFinder, PURPOSE, template, **on)
