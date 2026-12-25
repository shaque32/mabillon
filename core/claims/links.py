"""What a paragraph points back to: a model names the earlier sentence, code checks it.

"VOSS's number called again" and '"tickts" means pills' say neither the number nor the message: an
earlier sentence does. A claim is read alone, so the case's model reads the document once more and
names, for each paragraph, the words that point back and the one earlier sentence they mean.

Code keeps an answer only when
- the words are the paragraph's own, and the sentence stands word for word in an earlier paragraph
  of the same document;
- it is no belief, when it says who or what somebody or something is ("I believe the number is used
  by ROSS" explains no name: it is a claim of its own); and
- the same words were not given two different sentences, unless they speak of several things
  ("both phones", "the messages described in paragraphs 8 and 9"), and the model did not say that
  more than one sentence could be meant.
Everything else is dropped, and the claim then says no more than its paragraph does.

The sentences go to the claim model beside the paragraph (core/claims/places.py). A claim may take
a name, a number, an app or the words of a message from them; it may take a date only from a
sentence that tells of a record, and only when the claim is about that record. A record's sentence
that writes no date brings the one that gives its own paragraph's day. Whatever a claim takes, the
claim page shows with the paragraph it stands in, and Accept all leaves the claim to the examiner.

OFF IN THE APP, with no setting that turns it on. On its last unseen test (2026-12-24) 1 of 267
links was wrong, and the bar was 0. Only the eval runs it, with a prompt of its own, to see what it
does on the product's model. When the call fails, the document goes on without links and the end of
the proposal says so. It is apart from the days (core/claims/days.py), which run without it.
"""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError

from core.audit._llm_json import BadModelOutput
from core.claims import days, places, pointers
from core.claims.extract import span_in, span_pattern
from core.claims.places import Place
from core.contracts import GovDocParagraph

LINK_RULES_VERSION = "1.0.0"
PURPOSE = "claim links"
MAX_LINKS = 800
MAX_EACH = 8  # links kept for one paragraph
MAX_STATEMENTS = 3  # sentences one link may bring

LINKS_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "links": {
            "type": "array",
            "maxItems": MAX_LINKS,
            "items": {
                "type": "object",
                "properties": {
                    "paragraph": {"type": "integer"},
                    "words": {"type": "string", "minLength": 1, "maxLength": 200},
                    "what": {"type": "string", "enum": ["name", "record", "more_than_one"]},
                    "from": {"type": "integer"},
                    "sentence": {"type": "string", "maxLength": 1200},
                },
                "required": ["paragraph", "words", "what", "from", "sentence"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["links"],
    "additionalProperties": False,
}


class _LinkOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    paragraph: StrictInt
    words: StrictStr = Field(min_length=1, max_length=200)
    what: Literal["name", "record", "more_than_one"]
    source: StrictInt = Field(alias="from")
    sentence: StrictStr = Field(max_length=1200)


class _LinksOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    links: list[_LinkOut] = Field(max_length=MAX_LINKS)


# words that mean several things at once may have a sentence for each, and so may a cited paragraph
_SEVERAL = re.compile(
    r"\b(?:both|either|neither|each|and|these|those)\b|\bparagraphs?\s+\d", re.IGNORECASE
)
_BELIEF = re.compile(
    r"\b(?:believes?|suspects?|concludes?|appears?|apparently|likely|probably|consistent with)\b",
    re.IGNORECASE,
)


def _folded(words: str) -> str:
    return " ".join(words.split()).casefold()


def _own_day(p: GovDocParagraph, spans: Sequence[places.Span]) -> list[places.Span]:
    """The sentence that gives the day of a record told of without one: the paragraph's only date,
    written before it as a single day, with nothing that moves on to another day."""
    sent = "\n".join(p.text[s:e] for s, e in spans)
    if places._days(sent) or days._MOVES_ON.search(pointers._unquoted(p.text)):
        return []
    found = places._days(p.text)
    one = places._one(found)
    if one is None or min(d.s for d in found) > spans[0][0]:
        return []
    if isinstance(days._single_day(p.text, p.text[one.s : one.e]), str):
        return []
    span = places._statement(p.text, one.s)
    return [] if days._past_midnight(sent, p.text[slice(*span)]) else [span]


def _rows(text: str, at: places.Span) -> list[places.Span]:
    """The lines of a table those words stand in, after its line of column names; none for prose."""
    lines = [m.span() for m in re.finditer(r"[^\n]+", text)]
    hit = [(s, e) for s, e in lines if s < at[1] and at[0] < e]
    if len(lines) < 2 or not all(
        re.search(r"\S[ \t]{2,}\S", text[s:e]) for s, e in (lines[0], *hit)
    ):
        return []
    return sorted({lines[0], *hit})


def _sentence(source: GovDocParagraph, a: _LinkOut) -> Place | str:
    m = re.search(span_pattern(a.sentence, source.text), source.text) if a.sentence else None
    if m is None:
        return "sentence not verbatim in the earlier paragraph"
    if source.label is None and (rows := _rows(source.text, m.span())):
        return places._place("record" if a.what == "record" else "name", source, rows, said=a.words)
    spans = [(s, e) for s, e in places._parts(source.text) if s < m.end() and m.start() < e]
    if len(spans) > MAX_STATEMENTS:
        return "more than one sentence's worth"
    if a.what == "name" and any(
        _BELIEF.search(pointers._unquoted(source.text)[s:e]) for s, e in spans
    ):
        return "the sentence is a belief"
    if a.what == "record":
        spans = sorted({*spans, *_own_day(source, spans)})
    return places._place("record" if a.what == "record" else "name", source, spans, said=a.words)


def check(
    answers: Sequence[_LinkOut], doc: Sequence[GovDocParagraph]
) -> list[tuple[str, Place | str]]:
    out: list[tuple[str, Place | str]] = []
    # the same words said to mean two sentences: neither is certain
    meant: dict[tuple[int, str], set[tuple[int, str]]] = {}
    for a in answers:
        meant.setdefault((a.paragraph, _folded(a.words)), set()).add(
            (a.source, _folded(a.sentence))
        )
    kept: Counter[int] = Counter()
    done: set[tuple[int, str, object]] = set()
    for a in answers:
        if not 1 <= a.paragraph <= len(doc):
            continue
        own, key = doc[a.paragraph - 1], (a.paragraph, _folded(a.words))
        several = a.what != "more_than_one" and _SEVERAL.search(a.words) is not None
        once = (*key, (a.source, _folded(a.sentence)) if several else None)
        if once in done:
            continue
        done.add(once)
        got: Place | str
        if a.what == "more_than_one" or (len(meant[key]) > 1 and not several):
            got = "more than one earlier sentence could be meant"
        elif not 1 <= a.source < a.paragraph:
            got = "not an earlier paragraph"
        elif not span_in(a.words, own.text):
            got = "words not verbatim in paragraph"
        elif kept[a.paragraph] >= MAX_EACH:
            got = f"more than {MAX_EACH} for one paragraph"
        else:
            got = _sentence(doc[a.source - 1], a)
        kept[a.paragraph] += isinstance(got, Place)
        out.append((own.id, got))
    return out


class LinkFinder(days.DocumentJob[_LinkOut]):
    schema = LINKS_SCHEMA

    def needed(self, doc: Sequence[GovDocParagraph]) -> bool:
        return len(doc) > 1

    def read(self, obj: dict[str, Any]) -> list[_LinkOut]:
        try:
            return _LinksOut.model_validate(obj).links
        except ValidationError as e:
            raise BadModelOutput(f"wrong shape: {e.errors(include_url=False)}", None) from None

    def kept(
        self, answers: Sequence[_LinkOut], doc: Sequence[GovDocParagraph]
    ) -> list[tuple[str, Place | str]]:
        return check(answers, doc)


def create(conn: sqlite3.Connection, template: str, **on: Any) -> LinkFinder | None:
    """For the eval, which brings its own prompt; nothing in the app calls this."""
    return days.opened(conn, LinkFinder, PURPOSE, template, **on)
