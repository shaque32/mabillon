"""Claims from the whole document at once, for a case on the cloud model.

The paragraph reader (core/claims/extract.py) shows the model one paragraph at a time, and most of
what it missed in the test of 2026-12-30 needed a date, an app or a person from another one. Here
the model reads the document as a whole. One call writes its claims down; others, which did not
write them, check each claim, look for facts in no claim, and read each claim by itself; what they
change is checked again (`reading.py`). A day, person, phone, number or account that a claim takes
from another paragraph is hidden from the checker, who has to find the same one, or it does not
stay.

What a claim may say is still code's decision (`checked.py`): its quotes, names and numbers must
stand, letter for letter, in its paragraph or in the place it cites. Its places are stored with it,
and such a claim is never accepted together with others (core/claims/left_out.py). What the
document leaves open, what no claim says and what was set apart are listed for the examiner.

Two rows that hold one sentence between them, cut by the end of a page, are read as one
(`halves.py`); the claim is filed under the row with most of its words.

ON for a case on Claude Opus 5.6 (`MEASURED`), the one model it was tested on through the app, with
its signed prompts (core/audit/prompts/whole/). Arsh switched it on 2027-01-01 for claims offered as
suggestions. It has met the 95% bar in no test (docs/changelog/2026-12-30-whole-document-reader.md),
so the examiner reads the document too. In any other case the paragraph reader goes on as before.

Each request is written to the case's audit log before it is sent, and each answer is stored as
soon as it is there. When the cloud model stops part way, proposing again takes those answers from
the case."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from core.audit._llm_json import ModelUnavailable
from core.audit._local_model import OpenedRun, open_job_run
from core.claims.propose import (
    PROPOSE_ACTION,
    PROPOSER,
    _cut_ends_of,
    _store_calls,
    has_claims,
)
from core.claims.safe_type import TYPE_RULES_VERSION
from core.claims.whole import requests
from core.claims.whole.answer import loads
from core.claims.whole.document import Doc
from core.claims.whole.halves import Whole, joined
from core.claims.whole.reading import CHECK, WRITE, Reading, read
from core.claims.whole.requests import parts_of
from core.claims.whole.schemas import SCHEMAS
from core.contracts import Claim, ClaimStatus, ClaimType, GovDocParagraph, ModelCallOutcome
from core.pipeline import claim_digest
from core.review import audit_log

# No setting turns it off or on.
ON = True
# The models whose reading was measured through the app. A case on another one is read by paragraph.
MEASURED = frozenset({"claude-opus-5-6"})
READER_VERSION = "1.0.0"
PURPOSE = "claims"
# The longest answers are the first list's: up to 27,300 characters for nine pages in the runs of
# 2026-12-30, about 9,000 tokens, and the model's thinking counts too.
MAX_TOKENS = 32_000
TIMEOUT_SECONDS = 900.0
# what the examiner is told while a round is out, by the kind of its requests
STAGES = {
    "write": "Writing down the document's claims",
    "facts": "Checking each claim against the document",
    "gaps": "Looking for facts in no claim",
    "alone": "Reading each claim by itself",
    "check": "Checking what was changed",
}


class Stopped(Exception):
    """The examiner stopped the proposal. The answers so far are stored."""


@dataclass
class DocumentResult:
    govdoc_id: str
    claims: list[Claim] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # paragraphs that already had claims
    ask: int = 0  # places the examiner has to look at
    unread: int = 0  # paragraphs of which no answer could be read


class WholeReader:
    """The case's cloud model, with one model run for each of the five prompts."""

    def __init__(self, conn: sqlite3.Connection, runs: dict[str, OpenedRun]) -> None:
        self._conn = conn
        self._runs = runs

    def ask(
        self,
        govdoc_id: str,
        requests_: dict[str, str],
        stopped: Callable[[], bool] = lambda: False,
        stage: Callable[[str], None] = lambda _: None,
    ) -> dict[str, str | None]:
        """The raw answers to the requests of one round; None where there is none."""
        out: dict[str, str | None] = {}
        for name, prompt in requests_.items():
            if stopped():
                raise Stopped
            kind = name.split("-")[1]
            stage(STAGES[kind])
            opened, raw, error = self._runs[kind], None, None
            outcome = ModelCallOutcome.OK
            try:
                raw = opened.port.generate(prompt, SCHEMAS[kind])
            except ModelUnavailable:
                raise
            except Exception as e:  # noqa: BLE001 - as in _llm_json.call_model: no answer
                outcome, error = (
                    ModelCallOutcome.ERROR,
                    f"model call failed: {type(e).__name__}: {e}",
                )
            if raw is not None and not loads(raw):
                outcome, error = ModelCallOutcome.INVALID_OUTPUT, "no JSON that can be read"
            subject = (govdoc_id, name)
            call = opened.recorder.record(opened.run.id, subject, prompt, raw, outcome, error)
            with self._conn:
                _store_calls(self._conn, [opened.run], [call])
            out[name] = raw
        return out

    @property
    def run_id(self) -> str:
        """The run of the first list, which a claim is stored under."""
        return self._runs["write"].run.id


def signed() -> bool:
    return all((requests.PROMPTS / f"{f}.md").is_file() for f in requests.FILES)


def create(
    conn: sqlite3.Connection, *, reuse: bool = True, cloud: Any = None, cloud_model: Any = None
) -> WholeReader | None:
    """None in a case on the local model or on a cloud model it was not measured on, without its
    signed prompts, or switched off."""
    model = cloud_model.name if cloud_model is not None else getattr(cloud, "model", None)
    if not ON or model not in MEASURED or not signed():
        return None
    return WholeReader(
        conn,
        {
            kind: open_job_run(
                conn,
                PURPOSE,
                requests.template(kind),
                cloud=cloud,
                cloud_model=cloud_model,
                schema=schema,
                reuse=reuse,
                code_version=READER_VERSION,
                timeout=TIMEOUT_SECONDS,
                max_tokens=MAX_TOKENS,
                drop_too_large=True,
            )
            for kind, schema in SCHEMAS.items()
        },
    )


def entries(conn: sqlite3.Connection, paragraphs: Sequence[GovDocParagraph]) -> list[Whole]:
    """What the reader is shown of a document, in order."""
    return joined([p for p in paragraphs if p.text.strip()], _cut_ends_of(conn, paragraphs))


def as_doc(shown: Sequence[Whole]) -> Doc:
    return Doc(
        {
            "paragraphs": [
                {"i": i, "label": w.rows[0].label, "page": w.rows[0].page, "text": w.text}
                for i, w in enumerate(shown, 1)
            ]
        }
    )


def _places(w: Whole, words: str) -> list[dict[str, Any]]:
    return [{"paragraph_id": r.id, "span": [s, e]} for r, s, e in w.places(words)]


def _home(w: Whole, span: str) -> GovDocParagraph:
    """The row that holds most of the claim's words."""
    at = w.places(span)
    return max(at, key=lambda x: x[2] - x[1])[0] if at else w.rows[0]


_AT = re.compile(r"\bP(\d+)(?:\.\d+)?\b|(?<=” \()(\d+)\.\d+(?=\))")


def _in_words(shown: Sequence[Whole], said: str) -> str:
    """What a reader or the program says of the document, for the examiner, who does not see the
    numbers of its entries: "P20.9" is "paragraph 14". The document's own words stay as they are."""

    def named(m: re.Match[str]) -> str:
        i = int(m[1] or m[2])
        if not 0 < i <= len(shown):
            return m[0]
        r = shown[i - 1].rows[0]
        return f"paragraph {r.label}" if r.label else f"page {r.page}"

    out = []
    for k, part in enumerate(re.split(r"(“[^”]*”)", said)):
        if k % 2 == 0:  # the look behind needs the quotation's end
            part = _AT.sub(named, "”" + part)[1:]
            part = re.sub(r"\b([Tt])he entry\b", r"\1he paragraph", part)
        out.append(part)
    return re.sub(r"(paragraph \S+|page \d+)(?:,? and \1\b|, \1\b)+", r"\1", "".join(out))


def _closed(fact: str) -> str:
    """The fact with the bracket it opens closed: "Ellery (the Defendant)"."""
    return fact + ")" * (fact.count("(") - fact.count(")"))


def _marks(shown: Sequence[Whole], x: dict[str, Any]) -> list[str]:
    """What the readers and the program left to look at in a claim."""
    once = [b["fact"] for b in x["borrowed"] if not b["agreed"] and b["fact"]]
    return [_in_words(shown, m) for m in x["marks"]] + [
        f"only one reading gave “{f}”" for f in once
    ]


def to_read(
    conn: sqlite3.Connection, every: Sequence[GovDocParagraph]
) -> list[list[GovDocParagraph]]:
    """The documents a proposal reads: those with a paragraph that has no claim, unless a reading
    has said of all its paragraphs where they went."""
    from core.claims.left_out import _latest  # noqa: PLC0415 - it reads this package's entries

    latest, docs = _latest(conn) or {}, {}
    for p in every:
        docs.setdefault(p.govdoc_id, []).append(p)

    def settled(p: GovDocParagraph) -> bool:
        doc = latest[p.id].whole if p.id in latest else None
        return has_claims(conn, p.id) or doc is not None and p.id not in doc["unread"]

    return [ps for ps in docs.values() if any(p.text.strip() and not settled(p) for p in ps)]


def expected_calls(doc: Doc) -> int:
    """About how many calls the document takes, for the bar on the screen: the first list, two
    readings of it by others, each claim by itself, and mostly three rounds of what was changed."""
    return len(parts_of(doc, WRITE)) + 5 * len(parts_of(doc, CHECK)) + 2


def propose_document(
    conn: sqlite3.Connection,
    reader: WholeReader,
    paragraphs: Sequence[GovDocParagraph],
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    stopped: Callable[[], bool] = lambda: False,
    tell: Callable[[str, int, int], None] = lambda *_: None,
) -> DocumentResult:
    """Read one document and store the claims of its paragraphs that have none yet, with one entry
    in the audit log that says where every line of it went. `tell` hears of each call before it is
    made: what it is for, how many went before it, and about how many there will be."""
    shown = entries(conn, paragraphs)
    doc_id, doc = paragraphs[0].govdoc_id, as_doc(shown)
    made, about = 0, expected_calls(doc)

    def stage(what: str) -> None:
        nonlocal made
        tell(what, made, max(about, made + 1))
        made += 1

    got = read(doc, lambda rs: reader.ask(doc_id, rs, stopped, stage))
    return _store(conn, reader.run_id, doc_id, shown, got, clock())


def _store(
    conn: sqlite3.Connection,
    run_id: str,
    doc_id: str,
    shown: Sequence[Whole],
    got: Reading,
    now: datetime,
) -> DocumentResult:
    rows = [r for w in shown for r in w.rows]
    result = DocumentResult(doc_id, skipped=[r.id for r in rows if has_claims(conn, r.id)])
    had, count = set(result.skipped), dict.fromkeys((r.id for r in rows), 0)
    told, retyped = [], []
    for x in got.claims:
        w = shown[x["paragraph"] - 1]
        home = _home(w, x["span"])
        if home.id in had:
            continue
        count[home.id] += 1
        claim = Claim(
            id=f"claim:{home.id}:{count[home.id]}",
            paragraph_id=home.id,
            text=x["text"],
            claim_type=ClaimType(x["type"]),
            status=ClaimStatus.PROPOSED,
            model_run_id=run_id,
        )
        result.claims.append(claim)
        own = _places(w, x["span"])
        borrowed = [
            {**at, "gives": b["gives"], "fact": _closed(b["fact"]), "agreed": b["agreed"]}
            for b in x["borrowed"]
            for at in _places(shown[b["paragraph"] - 1], b["words"])
        ]
        rest = [
            {**at, "gives": "rest", "fact": "", "agreed": True}
            for at in own
            if at["paragraph_id"] != home.id
        ]
        told.append(
            {
                "claim_id": claim.id,
                "paragraph_id": home.id,
                "text": claim.text,
                "span": next((a["span"] for a in own if a["paragraph_id"] == home.id), None),
                "from": [*rest, *borrowed],
                "marks": _marks(shown, x),
            }
        )
        if x["moved"]:
            was, words = x["moved"]
            retyped.append({"claim_id": claim.id, "from": was, "to": x["type"], "words": words})

    def lines(items: Iterable[dict[str, Any]], what: str) -> list[dict[str, Any]]:
        out = []
        for x in items:
            home = _home(shown[x["paragraph"] - 1], x["words"])
            if home.id not in had:
                why = _in_words(shown, x[what])
                out.append({"paragraph_id": home.id, "words": x["words"], what: why})
        return out

    unread = {x["paragraph"] for x in got.ask if x["what"].startswith("unread: ")}
    ask, apart = lines(got.ask, "what"), lines(got.apart, "why")
    result.ask, result.unread = len(ask), len(unread)
    with conn:
        for c in result.claims:
            conn.execute(
                "INSERT INTO claims (id, paragraph_id, text, claim_type, status, model_run_id)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (c.id, c.paragraph_id, c.text, c.claim_type.value, c.status.value, c.model_run_id),
            )
        audit_log.append(
            conn,
            now,
            PROPOSER,
            PROPOSE_ACTION,
            {
                "model_run_id": run_id,
                "claims": [c.id for c in result.claims],
                "claim_sha256": {c.id: claim_digest(conn, c.id) for c in result.claims},
                "paragraphs": [r.id for r in rows if r.id not in had],
                "skipped_paragraphs": result.skipped,
                "cut_sentences": [],  # none is held back: its halves are read together
                "drops": [
                    {
                        "paragraph_id": shown[x["paragraph"] - 1].rows[0].id,
                        "index": n,
                        "reason": "; ".join(x["dropped"]),
                    }
                    for n, x in enumerate(got.dropped)
                ],
                "retyped": retyped,
                "quote_ends": [],
                "type_rules_version": TYPE_RULES_VERSION,
                "whole_document": {
                    "govdoc_id": doc_id,
                    "reader_version": READER_VERSION,
                    "claims": told,
                    "ask": ask,
                    "apart": apart,
                    "unread": [r.id for i in sorted(unread) for r in shown[i - 1].rows],
                },
            },
        )
    return result
