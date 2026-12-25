"""The day of a paragraph that writes none: a model names the earlier sentence, code checks it.

"At 9:14 p.m. he texted ROSS" stands in one paragraph and its date in an earlier one. Word lists
cannot tell whether that date is this paragraph's day: strict enough to be never wrong, they found
one day in four (2026-12-24). So the case's model reads the document once, before any claim is
proposed, and names for such a paragraph the earlier paragraph that writes its day, the date, and
the words that tie the two.

Code keeps an answer only when
- the paragraph writes no date itself, and is named once;
- the other one stands before it in the same document and writes that date word for word, outside
  quoted words. It is the only date there, with its year, and nothing else in that paragraph could
  be a day, a list, a range or another choice ("or March 6", "before", "about", "the next day");
- the tie is the paragraph's own words;
- the paragraph holds nothing that could move the day ("on Monday", "the 7th", "later", "that
  week"); and
- no time told since the date may lie past a midnight, and each can be placed ("1:15" cannot).
Everything else is dropped, right days among them: a wrong day is worse than none. The claim then
says no day, and Set up points that out (core/claims/pointers.py). The dated sentence goes to the
claim model as the paragraph's one earlier place (core/claims/places.py). That model may still
leave the date out, and the claim page names the paragraph a date came from.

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
from core.timeline import stated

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


# ---------------------------------------------------------------- one certain day

# Two questions, asked of whole paragraphs and not of one wording at a time. Does the earlier one
# write exactly one full calendar date, and nothing else that could be a day? Does the undated one
# hold nothing that could put it on another day? What code cannot place counts against the day.

_PART = r"(?:morning|afternoon|evening|night)"
_DAY = rf"(?:day|date|{_PART})"
_NTH = (
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|"
    r"(?:thir|four|fif|six|seven|eigh|nine)teenth|twentieth|thirtieth|(?:twenty|thirty)[\s-]\w+)"
)
_SMALL = r"(?<![\w-])(?:[2-9]|1[01]|two|three|four|five|six|seven|eight|nine|ten|eleven)"
# Words that keep to the day, or measure from it in minutes or a few hours: "later that night",
# "the night of the robbery", "the evening he left", "ten minutes later", "later identified as"
_KEEPS = re.compile(
    r"\b(?:(?:later|earlier)\s+(?:on\s+|in\s+)?)?(?:the\s+same|that(?:\s+same)?)\s+"
    rf"(?:{_DAY}|occasion)\b"
    rf"|\b(?:in|during)\s+the\s+(?:early\s+|late\s+)?{_PART}(?:\s+hours)?\b"
    rf"|\bthe\s+(?:early\s+|late\s+)?{_DAY}(?:\s+hours)?\s+(?:of\s+)?(?!the\s+{_NTH}\b)"
    r"(?=(?:the|his|her|their|its|an?|he|she|they|it|I|we)\b|#|(?-i:[A-Z]))"
    r"|\b(?:minutes?|seconds?|moments?|(?:an|one)\s+hour)\s+(?:later|earlier|before|after|prior)\b"
    rf"|{_SMALL}\s+hours(?:\s+(?:later|earlier|before|after))?\b"
    r"|\b(?:later|subsequently|afterwards?)\s+(?:identified|determined|learned|confirmed|known)\b"
    r"|\bno\s+(?:later|earlier)\s+than\b|\byears?[\s-]old\b|\byears?\s+of\s+age\b",
    re.IGNORECASE,
)
_MONTH = (
    r"(?i:january|february|april|june|july|august|september|october|november|december)|March|MARCH"
    r"|May|MAY|(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec"
    r"|JAN|FEB|MAR|APR|JUN|JUL|AUG|SEPT?|OCT|NOV|DEC)"
)
_WEEKDAY = (
    r"(?:(?i:(?:mon|tues|wednes|thurs|fri|satur|sun)days?)"
    r"|Mon|Tues?|Wed|Thu(?:rs?)?|Fri|Sat|Sun|MON|TUES?|WED|THU(?:RS?)?|FRI|SAT|SUN)"
)
_MOVES_ON = re.compile(
    r"\b(?:(?:next|following|previous|preceding)\s+(?:day|night|morning|evening|afternoon|week"
    r"|month|year)s?|(?:last|another)\s+time"
    r"|(?:the|his|her|their|its)\s+next\s+(?!(?:\w+\s+)?(?:messages?|texts?|calls?|replies|reply"
    r"|e-?mails?|photos?|photographs?|minutes)\b)\w+"  # "his next visit"
    r"|(?:days?|nights?|weeks?|months?|years?|hours)\s+(?:later|after|before|earlier|ago|prior)"
    r"|tomorrow|yesterday|overnight|later|earlier|afterwards?|subsequent(?:ly)?|thereafter"
    r"|eventually|previous(?:ly)?|prior\s+to|ago|before\s+long)\b",
    re.IGNORECASE,
)
# Anything else that could name a day, or a stretch of them
_A_DAY = re.compile(
    r"\b(?i:(?:week|work|birth|holi|pay|to|every)?days?|(?:to|fort|week)?nights?|mornings?"
    r"|afternoons?|evenings?|dates?|weekends?|weeks?|months?|years?|daily|nightly|weekly|monthly"
    r"|yearly|anniversary|occasions?)\b"
    r"|(?<!\d{4} )(?<!:\d\d )\b(?i:hours|hrs)\b"  # "48 hours on", but not "1712 hours"
    r"|\bprior\b"  # not the surname
    rf"|\b{_WEEKDAY}\b|\b(?:{_MONTH})\b"
    r"|\b(?i:(?:on|by|at|over|until|since|before|after)\s+(?:christmas|thanksgiving|easter|halloween"
    r"|new\s+year)|(?:christmas|new\s+year\S*)\s+eve"
    r"|(?:in|during|over|that|this|last|next)\s+(?:the\s+)?(?:spring|summer|autumn|fall|winter))\b"
    # "the 7th", but not "7th Street"; "on the 7"
    r"|\b\d{1,2}(?i:st|nd|rd|th)\b(?!\s+(?i:st|street|ave|avenue|road|floor|circuit|district"
    r"|precinct|place|grade)\b)"
    r"|\b(?i:on)\s+the\s+\d{1,2}(?=\s*(?:[,.;)]|$|at\b)|\s+[A-Z])"
    # "on the seventh", but not "on the second phone"
    rf"|\b(?i:on|of|by|until|till|through|since|from|before|after|between|about)\s+the\s+(?i:{_NTH})"
    r"(?=\s*(?:[^\w\s]|$)|\s+(?:[A-Z]|(?:he|she|they|it|there|the|an?|his|her|their|we|at|around"
    r"|about|between|and|or|to|when|while|of|in|with|was|were)\b))"
    rf"|\b(?i:the\s+(?!first|second|third){_NTH})(?=\s*(?:[^\w\s]|$)|\s+[A-Z])"
    # "3/7", "on 3.7", "2026.03.07", "in 2025"
    r"|\b(?i:on)\s+\d{1,2}[.-]\d{1,2}(?![\d:])"
    r"|(?<![\d/.-])(?:\d{1,4}/\d{1,2}(?:/\d{1,4})?|\d{1,4}[.-]\d{1,2}[.-]\d{2,4}|20\d{6})"
    r"(?![\d/-]|\.\d)"
    r"|\b(?i:in|of|since|during|from|until|by|early|late|mid|before|after|or|and|to|through)[\s-]+"
    r"(?:19|20)\d\d\b(?!\s*(?i:hours|hrs)|\s+[A-Z])"
)


def _could_move(text: str) -> bool:
    """True when the text, quoted words aside, holds anything that could be a day of its own."""
    kept = _KEEPS.sub(" _ ", " ".join(pointers._unquoted(text).split()))
    return (_MOVES_ON.search(kept) or _A_DAY.search(kept)) is not None


_OF_ITS_DAY = re.compile(
    rf"(?:\b(?:the\s+)?(?:early\s+|late\s+)?(?:{_DAY})(?:\s+hours)?\s+of\s*"
    rf"|\b{_WEEKDAY}(?:\s+{_PART})?\s*,?\s*)$",
    re.IGNORECASE,
)
# "before March 5", "not on March 5", "by 9 p.m. on March 5": not that day, or not only that day
_HEDGE = re.compile(
    r"\b(?:before|after|since|until|till|through|from|by|to|prior|about|around|approximately|near|or"
    r"|nor|and|not|than|except|between|either|neither|as|for"
    r"|starting|beginning|commencing|ending|effective)\s*$"
    r"|\b(?:before|after|since|until|till|through|from|by|prior\s+to|than)\s+(?:about\s+|around\s+"
    r"|approximately\s+)?\d{1,2}(?::?\d\d)?\s*(?:[ap]\.?\s?m\b\.?|hours|hrs)?,?\s*$",
    re.IGNORECASE,
)
_OPENS = re.compile(
    r"(?:^|[.;:!?,()\[\]\"”]|\b[ap]\.?\s?m\b\.?|\b(?:hours|hrs))\s*$", re.IGNORECASE
)
_GOES_ON = re.compile(
    r"\s*\(\s*(?:est|approx|sic)\b"
    r"|\s*[,(]?\s*(?:(?:and/)?or\b|through\b|thru\b|until\b|till\b|onwards?\b|forward\b|\?|\+"
    r"|to\s+(?:the\s+)?(?:present|date|now)\b|and\s+(?:on|onwards?|after|before)\b(?!\s+[A-Z])"
    r"|(?:and\b|to\b|[-–—&/])\s*(?:the\s+)?\d{1,2}(?![\d:]|\s*[ap]\.?\s?m\b|\s+[a-z]))",
    re.IGNORECASE,
)


def _single_day(text: str, date: str) -> places._Day | str:
    """Where the paragraph writes that date, its one full calendar date; or why it is not that."""
    spans = [m.span() for m in re.finditer(span_pattern(date, text), text)]
    if not spans:
        return "date not written in the earlier paragraph"
    days = places._days(text)
    here = [d for d in days if any(s < d.e and d.s < e for s, e in spans)]
    full = next((d for d in here if d.key[-1] is not None and len(d.key) == 3), None)
    if full is None or not all(places._same(d.key, full.key) for d in days):
        return "not one calendar day"
    if not stated.on_calendar(text[full.s : full.e], *full.key):  # type: ignore[arg-type]
        return "not one calendar day"
    plain, rest, at = pointers._unquoted(text), "", 0
    for d in days:
        before = " ".join(plain[: d.s].split())
        bare = _OF_ITS_DAY.sub("", before)
        on = re.sub(r"\b(?:on(?:\s+the)?|in|during)\s*$", "", bare, flags=re.IGNORECASE)
        if _HEDGE.search(on) or (on == before and not _OPENS.search(on)):
            return "the date is an end of a period or an estimate"
        if _GOES_ON.match(plain, d.e):
            return "the date is an end of a period or an estimate"
        rest += re.sub(rf"\b{_WEEKDAY}(?:\s+{_PART})?\s*,?\s*$", " ", plain[at : d.s]) + " # "
        at = d.e
    if _could_move(rest + plain[at:]):
        return "the earlier paragraph tells of more than one day"
    return full


_LASTS = re.compile(r"\b(minute|hour)s?\s+(?:later|earlier|before|after|prior)\b", re.IGNORECASE)
_MORNING = re.compile(
    r"\b(?:morning|dawn|daybreak|sunrise|sunup|breakfast|first\s+light|(?:small|wee)\s+hours)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class _Hours:
    """When in the day a paragraph's words fall."""

    at: tuple[int, ...] | None  # minutes of the day; None when a time cannot be placed ("at 1:15")
    afternoon: bool
    evening: bool
    morning: bool
    lasts: frozenset[str]  # "minute" or "hour", of "ten minutes later"


def _hours(text: str) -> _Hours:
    clocks, plain = places._clocks(text), pointers._unquoted(text)
    at = None if clocks is None else tuple(c.at for c in clocks)
    return _Hours(
        at,
        any(t >= 12 * 60 for t in at or ()) or re.search(r"\bafternoon\b", plain, re.I) is not None,
        any(t >= 18 * 60 for t in at or ())
        or re.search(r"\b(?:night|evening)\b", plain, re.I) is not None,
        any(t < 12 * 60 for t in at or ()) or _MORNING.search(plain) is not None,
        frozenset(m.group(1).lower() for m in _LASTS.finditer(plain)),
    )


def _crosses(own: _Hours, told: Sequence[_Hours]) -> bool:
    """True when a time of the paragraph may fall on the day after what was told before it, or the
    day before: a morning after an afternoon or evening, an evening after the small hours, or a
    time nobody can place."""
    if own.at is None or any(t.at is None for t in told):
        return True
    then = [t for h in told for t in h.at or ()]
    if own.morning and any(h.afternoon or h.evening for h in told):
        return True
    if own.evening and min((*own.at, *then), default=12 * 60) < 6 * 60:
        return True
    if any(a >= 12 * 60 > b for a, b in zip(own.at, own.at[1:], strict=False)):
        return True
    if own.at or not own.lasts:
        return False
    # "twenty minutes later" with no time of its own
    near = any(t >= 22 * 60 or t < 2 * 60 for t in then) or (
        not then and any(h.evening for h in told)
    )
    return near or ("hour" in own.lasts and bool(then))


def _past_midnight(own: str, told: str) -> bool:
    return _crosses(_hours(own), [_hours(told)])


def check(answers: Sequence[_DayOut], doc: Sequence[GovDocParagraph]) -> dict[str, Place | str]:
    """By paragraph id: the dated sentence, or why the model's answer is not kept."""
    out: dict[str, Place | str] = {}
    read: dict[int, _Hours] = {}

    def told(first: int, last: int) -> list[_Hours]:
        """The dated paragraph and those after it: a night may pass between them."""
        for i in range(first, last):
            if i not in read:
                read[i] = _hours(doc[i].text)
        return [read[i] for i in range(first, last)]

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
        elif _could_move(own.text):
            out[own.id] = "the paragraph tells of another day"
        elif _crosses(_hours(own.text), told(a.source - 1, a.paragraph - 1)):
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
