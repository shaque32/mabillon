"""ClaimExtractor: the local model proposes atomic claims; the expert edits the list.

Not on the alpha's critical path: the eval scores gold claims, and the expert can enter or
edit claims by hand. `mabillon claims propose` (core/claims/propose.py) runs it so the expert
starts from a proposed list. Fails closed per claim: a proposed claim is dropped unless it quotes a
span of the paragraph verbatim (line breaks aside, see span_in), every double-quoted span in its
text is in the paragraph as written (quotes_in), and every number in its text appears in the
paragraph as written. A paragraph whose whole output is unusable yields no
claims and a ClaimDrop, so the CLI can tell the expert that paragraph needs claims by hand.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr, ValidationError

from core.audit._llm_json import (
    PROMPTS_DIR,
    BadModelOutput,
    CallRecorder,
    JsonModel,
    digit_runs,
    fill_prompt,
    load_prompt,
    model_run_id,
    prompt_version,
    required_placeholders,
    run_json_call,
)
from core.audit._local_model import LocalModel, open_job_run
from core.claims import guard
from core.contracts import Claim, ClaimStatus, ClaimType, GovDocParagraph, ModelRun

PROMPT_FILE = "claims.md"
PLACEHOLDERS = frozenset({"paragraph"})
MAX_CLAIMS_PER_PARAGRAPH = 20
MAX_CLAIM_CHARS = 1500  # v1.1 keeps a message's quote with its parties, app and time

_TYPES = [t.value for t in ClaimType]


_CLAIM_QUOTE = re.compile(r"[\"“”]([^\"“”]+)[\"“”]")
_APOSTROPHES = str.maketrans(
    {"’": "'", "‘": "'", "ʼ": "'", "′": "'", "\u2010": "-", "\u2011": "-", "\u00ad": "-"}
)


def _plain(s: str) -> str:
    return " ".join(s.translate(_APOSTROPHES).split())


# a single-quoted span of three or more words; an apostrophe inside a word ("REYES's") is
# not a quote mark, so a mark counts only with no letter or digit on its outer side
# an apostrophe between two letters inside the span ("don’t") is part of a word, not a mark
_IN_QUOTE = r"(?:[^'‘’\n]|(?<=\w)['’](?=\w))"
_SINGLE_QUOTE = re.compile(
    rf"(?<![\w])['‘]({_IN_QUOTE}*?\s{_IN_QUOTE}*?\s{_IN_QUOTE}*?)['’](?![\w])"
)
_DOUBLE_MARKS = re.compile(r"[\"“”]")


# Characters that make a quote's edge part of a longer word in the paragraph (Claude duet
# reviews on #305: "no" in "not now", "I can" in "I can't", "negotiable" in "non-negotiable"):
# a word character or combining mark always; an apostrophe, hyphen or dash, period or slash
# only when a word character sits on its far side ("can't", "no-show", "well—known", "p.m",
# "and/or"). A quote matches only where neither side of it joins a word.
_JOINERS = frozenset("'`´-‒–—―./\\")


def _wordish(c: str) -> bool:
    return c.isalnum() or c == "_" or unicodedata.category(c).startswith("M")


def _joins(para: str, at: int, away: int) -> bool:
    """True if the paragraph character at `at` (just outside a quote) joins the quote's edge
    to a longer word; `away` is -1 on the left side, +1 on the right."""
    if not 0 <= at < len(para):
        return False
    c = para[at]
    if _wordish(c):
        return True
    far = at + away
    return c in _JOINERS and 0 <= far < len(para) and _wordish(para[far])


def _whole_at(para: str, start: int, length: int) -> bool:
    """True if para[start:start + length] stands as whole words: an edge of the quote that is
    a word character is not joined to a longer word on that side."""
    end = start + length
    head = _wordish(para[start]) and _joins(para, start - 1, -1)
    tail = _wordish(para[end - 1]) and _joins(para, end, +1)
    return not head and not tail


def quotes_in(text: str, paragraph: str) -> bool:
    """True if every quoted span in the claim appears in the paragraph character for character
    and as whole words, never as the inside of a longer word joined by an apostrophe, hyphen,
    dash, period or slash (`_whole_at`) (line breaks, spacing and
    apostrophe style aside, and the case of its first letter, which a claim opening on the
    quote capitalizes): a claim never quotes words the document did not write. Double quotes
    must pair up (an unclosed quote fails), and a single-quoted span of three or more words is
    checked too."""
    para = _plain(paragraph)

    def found(q: str) -> bool:
        return any(
            _whole_at(para, i, len(v))
            for v in dict.fromkeys((q, q[:1].swapcase() + q[1:]))
            for i in (m.start() for m in re.finditer(f"(?={re.escape(v)})", para))
        )

    if len(_DOUBLE_MARKS.findall(text)) % 2:
        return False
    spans = [m.group(1) for m in _CLAIM_QUOTE.finditer(text)]
    spans += [m.group(1) for m in _SINGLE_QUOTE.finditer(_CLAIM_QUOTE.sub(" ", text))]
    return all(found(_plain(q)) for q in spans)


_HANDLE = re.compile(r"@[\w.]*\w|\b[\w.+-]+@[\w-]+(?:\.\w+)+")
# any word in any script, with inner hyphens, apostrophes and dots ("O'Neil", "St.Clair");
# it is a name when it has an upper-case letter anywhere ("Émile", "Иван", "iMessage")
_WORD = re.compile(r"(?<![\w])[^\W\d_][\w-]*(?:[.'’][^\W\d_][\w-]*)*")
_SENTENCE_START = re.compile(r"(?:^|[.!?:;]\s+|\(\s*)$")
# words a claim may open a sentence with in capitals though its paragraph never writes them;
# any other word opening a sentence is checked like a name ("REYES sent ...")
_OPENERS = frozenset(
    "a an the this that these those it its he she they his her their there here on at in from "
    "to after before during between within over under by with without about approximately "
    "around nearly almost shortly later earlier each all both no none neither either some "
    "several one two three four five six seven eight nine ten of for when while once then also "
    "only every any".split()
)


# a device or item label with a short number ("Item 2", "Phone 1", "Exhibit 12"): the
# number is checked with its label, so "Item 2" is not matched by a paragraph's "Item 1 ... 2"
_LABELED_NUMBER = re.compile(
    r"(?<![\w-])((?i:phone|item|device|exhibit|handset|tablet|laptop|computer|sim|line|"
    r"target|subject|cell|mobile|telephone)s?)[\s-]*(\d{1,2})(?![\w]|[-.:/,]\d)"
)


def _label_written(label: str, mark: str, para: str) -> bool:
    """True if the casefolded paragraph writes the label and its letter or number together
    ("Phone C", "phone-C", "Item 2"), as whole words."""
    lab = re.escape(_plain(label).casefold())
    return (
        re.search(rf"(?<![\w-]){lab}[\s-]*{re.escape(mark.casefold())}(?![\w]|-\w)", para)
        is not None
    )


def names_not_in(text: str, paragraph: str) -> list[str]:
    """The names a claim writes that its paragraph does not: handles, email addresses,
    underscore accounts and file names (every account or file anchor the Accept all guard
    counts), and words with an upper-case letter in any script (people, accounts, apps, phones,
    months: "REYES", "Émile", "Иван", "iMessage"), also at the start of a sentence unless the
    word is a common opener ("On", "The", "After"). Both texts are NFKC-normalized, then
    compared case-insensitively with spacing folded; quoted words are left to quotes_in. A
    claim never names a party, account, app or file the document did not write (Grok review
    of #305, rounds 1 and 2: an invented name passed extraction and the Accept all guard)."""
    plain = _plain(unicodedata.normalize("NFKC", paragraph))
    para = plain.casefold()
    text = unicodedata.normalize("NFKC", text)
    rest = _SINGLE_QUOTE.sub(" ", _CLAIM_QUOTE.sub(" ", text))

    def written(word: str) -> bool:
        w = _plain(word).casefold()
        return re.search(rf"(?<![\w@]){re.escape(w)}(?![\w])", para) is not None

    out: list[str] = []
    # every token the Accept all guard counts as an account or file anchor (its own patterns,
    # so the two cannot drift apart: "northstar_ops", "dave_92"), plus dotted handles; a
    # document label with no lower-case letter ("TARGET_PHONE") is checked below as a name
    # (each checked token is blanked before the next pattern runs, so a file name's stem is
    # not read again as an account)
    for pat in (_HANDLE, guard._FILE, guard._ACCOUNT):
        for m in pat.finditer(rest):
            if not guard._labels_only(m.group(0)) and not written(m.group(0)):
                out.append(m.group(0))
        rest = pat.sub(lambda m: m.group(0) if guard._labels_only(m.group(0)) else " ", rest)
    for m in _LABELED_NUMBER.finditer(rest):
        if not _label_written(m.group(1), m.group(2), para):
            out.append(f"{m.group(1)} {m.group(2)}")
    for m in _WORD.finditer(rest):
        word = re.sub(r"['’]s$", "", m.group(0)).rstrip(".")
        if not any(ch.isupper() for ch in word):
            continue
        if len(word) == 1:
            # a one-letter label ("Phone C", "Item B") is checked with the word before it, so
            # a wrong letter is never matched by the article "a" or another phone's letter
            # (Claude duet review on 1c36772); "I" and a sentence-opening "A" are words
            if word == "I" or (word == "A" and _SENTENCE_START.search(rest[: m.start()])):
                continue
            before = re.search(r"([^\W\d_][\w'’-]*)[\s-]+$", rest[: m.start()])
            if before is None:
                if not re.search(rf"(?<!\w){word}(?!\w)", plain):
                    out.append(word)
            elif not _label_written(before.group(1), word, para):
                out.append(f"{before.group(1)} {word}")
            continue
        if word.casefold() in _OPENERS and _SENTENCE_START.search(rest[: m.start()]):
            continue
        if not written(word):
            out.append(word)
    return list(dict.fromkeys(out))


def span_in(span: str, paragraph: str) -> bool:
    """True if the span's words appear in the paragraph in order, character for character,
    with any run of whitespace in one matching any run in the other. A paragraph read from a PDF
    keeps the page's line breaks, and a model copying a span across one writes a space. The
    span only locates the claim; it is never stored or cited as evidence."""
    words = span.split()
    if not words:
        return False
    return re.search(r"\s+".join(map(re.escape, words)), paragraph) is not None


CLAIMS_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "maxItems": MAX_CLAIMS_PER_PARAGRAPH,
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "minLength": 1, "maxLength": MAX_CLAIM_CHARS},
                    "claim_type": {"type": "string", "enum": _TYPES},
                    "span": {"type": "string", "minLength": 1},
                },
                "required": ["text", "claim_type", "span"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["claims"],
    "additionalProperties": False,
}


class _ClaimOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: StrictStr = Field(min_length=1, max_length=MAX_CLAIM_CHARS)
    claim_type: Literal[
        "communication",
        "identity",
        "timing",
        "content_meaning",
        "count",
        "absence",
        "role",
        "event",
    ]
    span: StrictStr = Field(min_length=1)


class _ClaimsOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claims: list[dict[str, object]] = Field(max_length=MAX_CLAIMS_PER_PARAGRAPH)


def _validate_list(obj: dict[str, object]) -> list[dict[str, object]]:
    try:
        return _ClaimsOut.model_validate(obj).claims
    except ValidationError as e:
        raise BadModelOutput(f"wrong shape: {e.errors(include_url=False)}", None) from None


@dataclass(frozen=True)
class ClaimDrop:
    paragraph_id: str
    index: int | None  # position in the model's list; None if the whole output was dropped
    reason: str
    model_call_id: str | None  # the recorded call holding the raw output


class LocalClaimExtractor:
    """Implements core.contracts.ClaimExtractor on a local JsonModel."""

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
            raise ValueError(f"claims prompt lacks placeholders: {sorted(missing)}")
        self.prompt_version = prompt_version(self.template)
        self.drops: list[ClaimDrop] = []
        self.recorder = recorder if recorder is not None else CallRecorder()
        self.model_runs: tuple[ModelRun, ...] = ()  # set by create(); propose stores them

    def extract(self, paragraphs: list[GovDocParagraph]) -> list[Claim]:
        claims: list[Claim] = []
        for p in paragraphs:
            claims.extend(self.extract_paragraph(p))
        return claims

    def extract_paragraph(self, paragraph: GovDocParagraph) -> list[Claim]:
        if not paragraph.text.strip():
            return []
        run_id = model_run_id(self.model)
        if run_id is None:
            self.drops.append(ClaimDrop(paragraph.id, None, "model has no run id", None))
            return []
        prompt = fill_prompt(self.template, {"paragraph": paragraph.text})
        try:
            items, call = run_json_call(
                self.model,
                self.recorder,
                run_id,
                (paragraph.id,),
                prompt,
                CLAIMS_SCHEMA,
                _validate_list,
            )
        except BadModelOutput as e:
            call_id = e.call.id if e.call is not None else None
            self.drops.append(ClaimDrop(paragraph.id, None, e.reason, call_id))
            return []

        out: list[Claim] = []
        seen: set[str] = set()
        for i, item in enumerate(items):
            try:
                c = _ClaimOut.model_validate(item)
            except ValidationError as e:
                self.drops.append(
                    ClaimDrop(paragraph.id, i, f"wrong shape: {e.error_count()} errors", call.id)
                )
                continue
            text = c.text.strip()
            if not text:
                self.drops.append(ClaimDrop(paragraph.id, i, "empty claim text", call.id))
                continue
            if not span_in(c.span, paragraph.text):
                self.drops.append(
                    ClaimDrop(paragraph.id, i, "span not verbatim in paragraph", call.id)
                )
                continue
            if not quotes_in(text, paragraph.text):
                self.drops.append(
                    ClaimDrop(paragraph.id, i, "quote not verbatim in paragraph", call.id)
                )
                continue
            missing = names_not_in(text, paragraph.text)
            if missing:
                reason = f"name not in paragraph: {missing[:5]}"
                self.drops.append(ClaimDrop(paragraph.id, i, reason, call.id))
                continue
            invented = digit_runs(text) - digit_runs(paragraph.text)
            if invented:
                reason = f"numbers not in paragraph: {sorted(invented)}"
                self.drops.append(ClaimDrop(paragraph.id, i, reason, call.id))
                continue
            if text in seen:
                self.drops.append(ClaimDrop(paragraph.id, i, "duplicate claim", call.id))
                continue
            seen.add(text)
            out.append(
                Claim(
                    id=f"claim:{paragraph.id}:{len(out) + 1}",
                    paragraph_id=paragraph.id,
                    text=text,
                    claim_type=ClaimType(c.claim_type),
                    status=ClaimStatus.PROPOSED,
                    model_run_id=run_id,
                )
            )
        return out


def create(
    conn: sqlite3.Connection,
    *,
    model: LocalModel | None = None,
    reuse: bool = True,
    cloud: Any = None,
    cloud_model: Any = None,
) -> LocalClaimExtractor:
    """The product's claim extractor: the signed claims prompt and the case's model
    (core/audit/_local_model.py): the configured local model, or with `cloud` (or a stand-in
    `cloud_model`) the cloud model of a case that opted in. Raises if the signed prompt or the
    model config is missing. Its ModelRun is in `model_runs`; core/claims/propose.py stores it
    with the calls."""
    template = load_prompt(PROMPT_FILE)
    opened = open_job_run(
        conn,
        "claims",
        template,
        model=model,
        cloud=cloud,
        cloud_model=cloud_model,
        schema=CLAIMS_SCHEMA,
        reuse=reuse,
    )
    extractor = LocalClaimExtractor(opened.port, template=template, recorder=opened.recorder)
    extractor.model_runs = (opened.run,)
    return extractor
