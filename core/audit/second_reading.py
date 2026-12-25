"""The second reading: the last step of the claim search (core/audit/claim_search.py), for an
answer that passed code's checks. Off, as the claim search is.

Code cannot read every wording. A claim that somebody called "on a whim", or that "the caller
was his accountant", says more than a call log does in words no list holds. So the same model reads
the answer once more, in a call of its own that carries nothing of the first conversation, with
one job: find what in each part the cited records do not themselves say.

It can only turn an answer down. A part it doubts becomes "open"; a part it does not doubt keeps
the first reader's finding. It never makes a part shown, and never changes a part's words, records,
searches or reason, or a verdict. Only parts marked shown or differs are read; an answer without
one makes no call. A reply code cannot use gets one more try. After a second one every such part
becomes "open", and the reason says so.

The prompt holds the claim, what the document says around it, the phones and people of the case,
the parts, and every record and search they rest on as code prints them now. It all stands
between lines with a marker of its own, made from the first search's marker and these very texts,
so no text in them can hold it and a replay makes the same one.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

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
from core.audit.claim_answer import ClaimAnswer, Part, SearchUsed, _marked_in, _words
from core.audit.invariants import FORBIDDEN_WORDS
from core.audit.record_search import RecordSearch
from core.contracts import ModelCall

VERSION = "0.1.0"
PURPOSE = "claim_second_reading"
ACTION = "claim_search.second_reading"  # one audit-log entry for each call
PROMPT_FILE = "claim_second_reading.md"  # the signed copy, once there is one
DRAFT_PROMPT = Path(__file__).parents[2] / "docs" / "prompts" / "claim_second_reading_v1.md"
PLACEHOLDERS = frozenset(
    {"marker", "claim", "document", "case", "parts", "records", "searches", "turn"}
)
READ = frozenset({"shown", "differs"})  # the findings a second reading can turn down
ABOUT = ("who", "what", "when", "how many", "reach", "whole")
TRIES = 2
MAX_LISTED = 12  # people, contacts or members a search prints whole; a longer list, only its head
MAX_RECORD = 4_000  # characters of one printed record; a longer one prints as a list cuts it

NOT_USABLE = "the second reading gave no reply code could use, so this part was not read twice"
NOT_KEPT = "(its reason is not kept: it quotes words that are not in what it read)"
NOT_SAID = "(its reason is not kept: it uses a word Mabillon never uses)"


@dataclass(frozen=True)
class PartRead:
    """What the second reading says of one part. `unread` is code's word for a part that no
    usable reply covers."""

    part: int  # its number in the answer, from 1
    says: Literal["holds", "doubt", "unread"]
    about: str | None
    why: str

    def payload(self) -> dict[str, Any]:
        return {"part": self.part, "says": self.says, "about": self.about, "why": self.why}


@dataclass
class Try:
    n: int
    kind: Literal["read", "unusable"]
    call: ModelCall | None
    prompt_sha256: str
    reasons: list[str] = field(default_factory=list)  # why the reply was not used


@dataclass
class Reading:
    """The second reading of one answer. `parts` is empty until it has ended."""

    marker: str
    first: ClaimAnswer  # the answer as the first reader gave it
    asked: tuple[int, ...]
    blocks: dict[str, str]  # what every prompt of this reading holds, by placeholder
    tries: list[Try] = field(default_factory=list)
    parts: dict[int, PartRead] = field(default_factory=dict)

    def standing(self) -> ClaimAnswer:
        """The answer with every part that was not found to hold turned to open. Nothing else
        of a part changes, and no finding but open is ever given."""
        out = []
        for n, p in enumerate(self.first.parts, 1):
            said = self.parts.get(n)
            holds = n not in self.asked or (said is not None and said.says == "holds")
            out.append(p if holds else p.model_copy(update={"finding": "open", "confirm": None}))
        return ClaimAnswer(parts=out)

    def payload(self, n: int) -> dict[str, Any] | None:
        """What the answer's entry says of part n: the first finding and what became of it."""
        said = self.parts.get(n)
        if said is None:
            return None
        first = self.first.parts[n - 1].finding
        return {"first": first, "says": said.says, "about": said.about, "why": said.why}


# ---------------------------------------------------------------- the prompt


def _record(records: RecordSearch, parts: Sequence[Part], record_id: str) -> str:
    line = records.line(record_id)
    if len(line) <= MAX_RECORD:
        return line
    quoted = [r.quote for p in parts for r in p.records if r.id == record_id and r.quote]
    quoted = [json.dumps(q[:MAX_RECORD], ensure_ascii=False) for q in dict.fromkeys(quoted)]
    said = " and ".join(quoted) or "nothing"
    return f"{line[:MAX_RECORD]} [cut here]\n  the first reader quoted from it: {said}"


def _before(records: RecordSearch, record_id: str) -> str:
    """The message before a cited one in its chat: what a "yes" or a "replied" answers."""
    if not record_id.startswith("msg:"):
        return ""
    near = records.around(record_id, 1).splitlines()
    at = next((n for n, x in enumerate(near) if x.startswith("> ")), 0)
    return near[at - 1].strip()[:MAX_RECORD] if at else ""


def blocks(
    records: RecordSearch, claim: str, document: str, answer: ClaimAnswer, asked: Sequence[int]
) -> dict[str, str]:
    """What the prompt says of one answer, by placeholder: each record and search once, with the
    parts that rest on it, because most parts of a claim rest on the same few records."""
    parts: list[str] = []
    cites: dict[str, tuple[list[Part], list[int]]] = {}
    uses: dict[Any, tuple[SearchUsed, list[int]]] = {}
    for n, p in enumerate(answer.parts, 1):
        words = json.dumps(p.words, ensure_ascii=False)
        if n not in asked:
            parts.append(f"Part {n} ({p.finding}, not yours to read): {words}")
            continue
        parts.append(f"Part {n}, marked {p.finding}: {words}\n  The first reader's reason: {p.why}")
        for r in p.records:
            by, ns = cites.setdefault(r.id, ([], []))
            by.append(p)
            ns.append(n)
        for s in p.searches:
            key = s.search, tuple(sorted(s.filters.items()))
            uses.setdefault(key, (s, []))[1].append(n)

    def of(ns: list[int]) -> str:
        ns = list(dict.fromkeys(ns))
        return f"part{'' if len(ns) == 1 else 's'} {', '.join(map(str, ns))}"

    out = []
    for i, (by, ns) in cites.items():
        text = f"Cited by {of(ns)}:\n{_record(records, by, i)}"
        before = _before(records, i)
        if before and before.split(" | ", 1)[0] not in cites:
            text += f"\n  The message before it in that chat, cited by no part: {before}"
        writer = records.another_writer(i)
        if writer:
            text += (
                "\n  Not long before it, this was sent from the same phone or account, so somebody"
                f" else may have been using it: {records.line(writer)[:MAX_RECORD]}"
            )
        out.append(text)
    ran = []
    for s, ns in uses.values():
        found = records.run(s.search, s.filters)
        # a message or a call is cited by its id; who is in a list of people can only be read there
        short = s.search not in ("messages", "calls") and found.total <= MAX_LISTED
        ran.append(
            f"Used by {of(ns)}: {s.search} {json.dumps(s.filters, ensure_ascii=False)}\n"
            f"{found.text if short else found.head}"
        )
    return {
        "claim": claim,
        "document": document,
        "case": records.overview(brief=True),
        "parts": "\n".join(parts),
        "records": "\n\n".join(out) or "(none cited)",
        "searches": "\n\n".join(ran) or "(none)",
    }


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _marker(first: str, held: Mapping[str, str]) -> str:
    """This reading's marker: a hash over the first search's random one and every text the prompt
    holds. A message's writer knows neither, and the first reader, who saw the first marker and
    wrote some of these texts, cannot write a text that holds its own hash."""
    text = "\n".join((first, *(held[k] for k in sorted(held))))
    n = 0
    while any((m := _sha(f"second reading {n}\n{text}")[:32]) in t for t in held.values()):
        n += 1
    return m


def _turn(asked: Sequence[int], again: bool) -> str:
    """Code's own words only: the reason a reply was not usable may hold a word of the reply."""
    out = f"Reply for part{'' if len(asked) == 1 else 's'} {', '.join(map(str, asked))}."
    if again:
        out += (
            " Your last reply could not be used. Send one JSON object of the shape above and"
            " nothing around it, with each of these parts once and no other."
        )
    return out


# ---------------------------------------------------------------- the reply


def reply_schema() -> dict[str, Any]:
    """The shape of a reply, for the decoder. `read_reply` checks the same shape again."""
    part = {
        "part": {"type": "integer"},
        "says": {"type": "string", "enum": ["holds", "doubt"]},
        "about": {"anyOf": [{"type": "null"}, {"type": "string", "enum": list(ABOUT)}]},
        "why": {"type": "string"},
    }
    item = {
        "type": "object",
        "properties": part,
        "required": list(part),
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {"parts": {"type": "array", "items": item}},
        "required": ["parts"],
        "additionalProperties": False,
    }


_QUOTED = re.compile(r"[\"“]([^\"“”]+)[\"”]")


def _kept(why: str, held: str) -> str:
    """The reason as code stores it: without it when it quotes words that nothing it read holds,
    or says a word Mabillon never says. What the reading says of the part stands either way."""
    words = f" {_words(held)} "
    for q in _QUOTED.findall(why):
        if f" {_words(q)} " not in words and not _marked_in(q, held.splitlines()):
            return NOT_KEPT
    return NOT_SAID if FORBIDDEN_WORDS.search(_QUOTED.sub(" ", why)) else why


def read_reply(obj: Mapping[str, Any], asked: Sequence[int], held: str) -> dict[int, PartRead]:
    """What a reply says of each part asked. BadModelOutput unless it says one thing of each of
    them, once, and nothing of any other."""

    def bad(what: str) -> BadModelOutput:
        return BadModelOutput(f"wrong shape: {what}", None)

    if set(obj) != {"parts"} or not isinstance(obj["parts"], list):
        raise bad('a reply is {"parts": [...]}')
    out: dict[int, PartRead] = {}
    for x in obj["parts"]:
        if not isinstance(x, dict) or not {"part", "says", "why"} <= set(x):
            raise bad('each part has "part", "says", "about" and "why"')
        if set(x) - {"part", "says", "about", "why"}:
            raise bad("a part has a key that is not asked for")
        n, says, about, why = x["part"], x["says"], x.get("about"), x["why"]
        if type(n) is not int or n not in asked:
            raise bad("a part that was not asked about")
        if n in out:
            raise bad(f"part {n} is there twice")
        if says not in ("holds", "doubt") or (about is not None and about not in ABOUT):
            raise bad(f"part {n} says neither holds nor doubt, or is about nothing known")
        if not isinstance(why, str) or (says == "doubt" and (about is None or not why.strip())):
            raise bad(f"part {n} is doubted without a reason")
        try:
            why.encode()
        except UnicodeEncodeError:
            raise bad(f"the reason of part {n} holds half of a character pair") from None
        out[n] = PartRead(n, says, about, _kept(why.strip(), held))
    missing = [n for n in asked if n not in out]
    if missing:
        raise bad(f"nothing is said of part {missing[0]}")
    return out


# ---------------------------------------------------------------- the step


class SecondReader:
    """The step, on its own model run. It writes nothing: `ClaimSearch.run` stores and logs."""

    def __init__(
        self,
        model: JsonModel,
        *,
        template: str | None = None,
        prompts_dir: Path = PROMPTS_DIR,
        recorder: CallRecorder | None = None,
    ) -> None:
        self.model = model
        self.template = template if template is not None else load_prompt(PROMPT_FILE, prompts_dir)
        missing = PLACEHOLDERS - required_placeholders(self.template)
        if missing:
            raise ValueError(f"second reading prompt lacks placeholders: {sorted(missing)}")
        self.prompt_version = prompt_version(self.template)
        self.recorder = recorder if recorder is not None else CallRecorder()

    def start(
        self, records: RecordSearch, claim: str, document: str, answer: ClaimAnswer, marker: str
    ) -> Reading | None:
        """The reading of an answer, before its first call; None when no part needs one."""
        asked = tuple(n for n, p in enumerate(answer.parts, 1) if p.finding in READ)
        if not asked:
            return None
        held = blocks(records, claim, document, answer, asked)
        return Reading(_marker(marker, held), answer, asked, held)

    def prompt(self, reading: Reading, again: bool = False) -> str:
        turn = _turn(reading.asked, again)
        return fill_prompt(
            self.template, {**reading.blocks, "marker": reading.marker, "turn": turn}
        )

    def read(
        self,
        reading: Reading,
        subject: str,
        on_try: Callable[[Try], None] | None = None,
    ) -> None:
        """Ask, once more after a reply code cannot use, then fail closed."""
        held = "\n".join(reading.blocks.values())
        for n in range(1, TRIES + 1):
            prompt = self.prompt(reading, n > 1)
            got, call = self._ask(subject, prompt, lambda obj: read_reply(obj, reading.asked, held))
            this = Try(n, "unusable", call, _sha(prompt))
            reading.tries.append(this)
            if isinstance(got, dict):
                this.kind = "read"
                reading.parts = got
            else:
                this.reasons = [got]
                if n == TRIES:
                    reading.parts = {
                        i: PartRead(i, "unread", None, NOT_USABLE) for i in reading.asked
                    }
            if on_try is not None:
                on_try(this)
            if reading.parts:
                return

    def _ask(
        self, subject: str, prompt: str, read: Callable[[dict[str, Any]], dict[int, PartRead]]
    ) -> tuple[dict[int, PartRead] | str, ModelCall | None]:
        run_id = model_run_id(self.model)
        if run_id is None:
            return "model has no run id", None
        try:
            return run_json_call(
                self.model, self.recorder, run_id, (subject,), prompt, reply_schema(), read
            )
        except BadModelOutput as err:
            return err.reason, err.call


class StoredReader(SecondReader):
    """The step with stored replies (raw text, outcome, error) in place of a model. `ran_out` is
    what it raises when they end before the reading does."""

    def __init__(
        self, replies: Sequence[tuple[str, str, str | None]], ran_out: type[Exception]
    ) -> None:
        template = " ".join(f"{{{p}}}" for p in sorted(PLACEHOLDERS))
        super().__init__(None, template=template)  # type: ignore[arg-type]
        self._replies = iter(replies)
        self._ran_out = ran_out

    def _ask(
        self, subject: str, prompt: str, read: Callable[[dict[str, Any]], dict[int, PartRead]]
    ) -> tuple[dict[int, PartRead] | str, ModelCall | None]:
        reply = next(self._replies, None)
        if reply is None:
            raise self._ran_out
        try:
            return read_stored(*reply, read), None
        except BadModelOutput as err:
            return err.reason, None


def entry(reading: Reading, t: Try) -> dict[str, Any]:
    """What a log entry says of one call that follows from the answer, the records and the reply
    alone, so a replay gives it again."""
    return {
        "marker": reading.marker,
        "try": t.n,
        "reply": t.kind,
        "reasons": t.reasons,
        "asked": list(reading.asked),
        "read": [reading.parts[n].payload() for n in reading.asked] if t.kind == "read" else [],
    }


def missing_from_prompt(reading: Reading, prompt: str) -> list[str]:
    """What a stored prompt should hold and does not, block by block, each between its marker
    lines."""
    m = reading.marker
    return [
        k
        for k, text in reading.blocks.items()
        if f"[data {m}]\n{text}\n[end of data {m}]" not in prompt
    ]


def draft_prompt() -> str:
    """The unsigned draft, for development runs and tests. The app loads only the signed copy."""
    return prompt_body(DRAFT_PROMPT.read_text(encoding="utf-8"))
