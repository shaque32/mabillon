"""`mabillon claims propose`: the local model proposes claims, the expert edits the list.

Proposals go in as status 'proposed' with the model run that made them. Nothing here accepts
a claim: the expert accepts, edits or removes each one (core/review/actions.py). A paragraph
that already has a claim of any status (the expert's own, or an earlier proposal, even a
removed one) is skipped, so proposing again never duplicates or revives a claim.

A sentence the reader found cut (core/ingest/govdoc.cut_ends) is not sent to the model: half of
"none of the messages was sent" says the opposite of the whole. One that lacks only its full stop,
with the next number, a table or a heading right after it, is sent (`_lacks_only_its_stop`). The
rest of its paragraph is sent, and the audit-log entry says where the sentence stands, for the
expert to read by hand.

What is proposed is stored in one transaction: the claims and one audit-log entry naming them,
the drops (their model calls are stored too), and each claim whose type
code changed (core/claims/safe_type.py) with the model's type and the words that caused it.
When the prompt takes one, the entry also says where the earlier place sent beside each paragraph
stands (core/claims/places.py); its words are in the document and in the logged prompt.

One thing is stored before that: each model call with its run, as soon as it is answered, the call
that names the days of undated paragraphs (core/claims/days.py) and each paragraph's own. When the
cloud model stops part way, proposing again reuses those answers instead of sending and paying for
them again. The days code did not keep are in the entry.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from core.claims.days import DAY_RULES_VERSION, DocumentJob
from core.claims.extract import ClaimDrop, LocalClaimExtractor, QuoteEnd, Retype
from core.claims.links import LINK_RULES_VERSION
from core.claims.places import PLACE_RULES_VERSION
from core.claims.safe_type import TYPE_RULES_VERSION, defined_labels
from core.contracts import Claim, ClaimStatus, GovDocParagraph, ModelCall, ModelRun, canonical_json
from core.ingest.govdoc import (
    _TITLE_END,
    _UNFINISHED,
    CutEnds,
    _BodyPara,
    cut_ends,
    ends_in_abbreviation,
    in_the_text,
    whole_paragraphs,
)
from core.pipeline import claim_digest
from core.review import audit_log
from core.timeline.stated import sentences

PROPOSE_ACTION = "claims.proposed"
PROPOSER = "system:claim-extractor"
JOB_VERSIONS = {"day": DAY_RULES_VERSION, "link": LINK_RULES_VERSION}

Clock = Callable[[], datetime]


@dataclass(frozen=True)
class CutSentence:
    """A sentence of which the paragraph holds only a part: text[start:end] of the paragraph read
    whole."""

    paragraph_id: str
    start: int
    end: int


@dataclass
class ProposeResult:
    model_run_id: str | None
    claims: list[Claim] = field(default_factory=list)
    drops: list[ClaimDrop] = field(default_factory=list)
    retypes: list[Retype] = field(default_factory=list)
    quote_ends: list[QuoteEnd] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # paragraphs that already had claims
    cut: list[CutSentence] = field(default_factory=list)  # half sentences the model was not sent
    days_failed: bool = False  # the call for these paragraphs' days failed (core/claims/days.py)
    days_too_long: bool = False  # it failed because their document is too long for it
    links_failed: bool = False  # the call for what they point back to failed (core/claims/links.py)


# Abbreviations that _stop_in_doubt cannot tell by their letters: parts of a document, streets,
# offices, states and days as printed, and the words that shorten in lower case.
_CUT_SHORT = frozenset(
    "Acad Agcy Agts Am Apr Ariz Assoc Asst App Apps Art Arts Att Attach Attn Atty Aug Ave Bldg"
    " Bur Cal Calif Chap Cir Civ Cl Colo Com Comm Conn Cos Cust Dec Def Del Dep Dept Dets Dir"
    " Dist Div Doc Ed Est Ex Exec Exh Exhs Ext Exs Feb Fed Fig Figs Fla Fri Ga Gov Ill Inc Ind"
    " Inst Inv Invest Jan Jul Jun Kan La Lic Mar Mass Me Mem Messrs Mich Minn Misc Miss Mo Mon"
    " Mont Mot Neb Nev Nov Oct Off Okla Op Ops Ore Pa Par Para Paras Pen Pol Pres Proc Reg Regs"
    " Rep Req Res Resp Rte Sat Sec Secs Sen Sep Sept Ste Sun Sup Supp Tab Tel Tenn Ter Thu Thur"
    " Thurs Treas Tue Tues Univ Va Veh Ver Vol Vols Wash Wed Wis Wyo Yds al approx apt art"
    " attach av ave avg chap cir dept dist enc encl esp est etc ex excl exh ext fig figs gov"
    " ibid id incl inst int lic max mem min mins misc mos op orig oz par para paras pos prox rec"
    " ref reg rep req sec secs seq ste sup supp tel temp univ veh ver viz vol vols yds".split()
)
_LAST_WORD = re.compile(r"(?<![^\W\d_])([^\W\d_]+(?:['’][^\W\d_]{1,2})?)\.[\"'”’)\]]*\s*$")
_DEP_T = re.compile(r"[A-Z]\w*(?<!n)['’](?:t|l|n|y|rs?)")  # "Dep't", "Int'l", not "didn't"
_VOWEL = re.compile(r"[aeiouy]|[^\x00-\x7f]", re.IGNORECASE)
# '4 only after', 'B-2', 'IV', '§ 5': what follows 'Ex.', but 'A' and 'I' may open a sentence
_NUMBER_NEXT = re.compile(
    r"[\"“'‘(\[]*(?:\d|[§¶#]|(?![AI]\s+[a-z])[A-Z](?![^\W\d_])|[IVXLC]{2,}\b)"
)


def _stop_in_doubt(before: str, after: str) -> bool:
    """The full stop between two pieces of a paragraph may be an abbreviation's: a known one, a
    word with no vowel ('Blvd.', but not 'SMS.'), a short word with a number or a letter after it
    ('Annx. B'), or one with too little before it for a sentence ('10.', 'The Encyc.')."""
    if ends_in_abbreviation(before) or len(before.split()) <= 2:
        return True
    m = _LAST_WORD.search(before)
    if m is None:
        return False
    word = m[1]
    capitals = len(word) > 1 and word.isupper()
    return bool(
        word in _CUT_SHORT
        or (capitals and word.title() in _CUT_SHORT)
        or _DEP_T.fullmatch(word)
        or (not capitals and not _VOWEL.search(word))
        or (len(word) <= 5 and _NUMBER_NEXT.match(after))
    )


def _open_quotes(text: str, cut: CutEnds) -> list[tuple[int, int]]:
    """Where a quotation runs over the paragraph's cut end or cut start. sentences() keeps a whole
    quotation in one sentence, and cannot know one that lacks its other mark: 'DOE wrote "Come
    now. Bring it' is one half of a sentence, not a sentence and a half."""
    opened: int | None = None
    closed: int | None = None
    for i, c in enumerate(text):
        if c not in '"“”':
            continue
        before, after = text[i - 1 : i], text[i + 1 : i + 2]
        if c == "“" or (c == '"' and (not before or before in " \t\n([—–-") and after.strip()):
            opened = i if opened is None else opened
        elif c == '"' and before.isdigit() and opened is None:
            continue  # inches
        elif opened is not None:
            opened = None
        elif closed is None:
            closed = i
    out = []
    if cut.opens and closed is not None:
        out.append((-1, closed))
    if cut.ends and opened is not None:
        out.append((opened, len(text)))
    return out


def load_paragraphs(
    conn: sqlite3.Connection, ids: Sequence[str] | None = None
) -> list[GovDocParagraph]:
    """Every government-document paragraph in document order, or just `ids`. A paragraph that
    runs across a page break comes back once, whole: the id, page and span of its first part,
    the text of all its parts. Any part's id names it."""
    whole = whole_paragraphs(conn)
    paras = [w.first.model_copy(update={"text": w.text}) for w in whole]
    if ids is None:
        return paras
    owner = {pid: w.first.id for w in whole for pid in w.part_ids}
    unknown = [i for i in ids if i not in owner]
    if unknown:
        raise ValueError(f"no such paragraph: {', '.join(unknown)}")
    wanted = {owner[i] for i in ids}
    return [p for p in paras if p.id in wanted]


def without_cut_sentences(
    paragraph: GovDocParagraph, cut: CutEnds
) -> tuple[GovDocParagraph, list[CutSentence]]:
    """The paragraph (read whole) without the sentence it opens or ends in the middle of, and
    those sentences. What is left is still the document's own words, in one piece; it is empty
    when nothing but the cut sentence and a printed number was there."""
    text = paragraph.text
    if not (cut.opens or cut.ends):
        return paragraph, []
    # a stop after "Det.", "Ex." or "10." may end no sentence, so what stands before it goes too
    held = _open_quotes(text, cut)
    spans: list[tuple[int, int]] = []
    for s, e in sentences(text):
        if spans and (
            _stop_in_doubt(text[slice(*spans[-1])], text[s:e]) or any(a < s <= b for a, b in held)
        ):
            s = spans.pop()[0]
        spans.append((s, e))
    out: list[CutSentence] = []
    if cut.opens and spans:
        out.append(CutSentence(paragraph.id, *spans.pop(0)))
    if cut.ends and spans:
        out.append(CutSentence(paragraph.id, *spans.pop()))
    if not out:
        return paragraph, []
    kept = text[spans[0][0] : spans[-1][1]] if spans else ""
    return paragraph.model_copy(update={"text": kept}), out


def _blanked(paragraph: GovDocParagraph, cut: Sequence[CutSentence]) -> GovDocParagraph:
    """The paragraph with those sentences as spaces, so that every other word keeps its place."""
    text = paragraph.text
    for c in cut:
        text = text[: c.start] + " " * (c.end - c.start) + text[c.end :]
    return paragraph.model_copy(update={"text": text}) if cut else paragraph


_A_TITLE = re.compile(
    r"\s*(?:(?:Table|TABLE|Figure|FIGURE|Exhibit|EXHIBIT|Appendix|APPENDIX|Attachment|ATTACHMENT)"
    r"\s+(?:\d+|[A-Z])(?=\s*$|\s*[.:(\u2013\u2014-]|\s+[A-Z])"
    r"|(?:[A-Z]|[IVXLC]+|\d{1,2})[.)]\s+[A-Z]\w)"
)
_IN_A_TITLE = frozenset("a an and at between by for from in of on or the to with".split())


def _is_title(b: _BodyPara) -> bool:
    """A table's name or a heading, which goes on with no sentence: "Table 1. Calls", "B. The
    Second Phone", "CONCLUSION", "Messages With Diaz"."""
    line = b.first.strip().split("\n", 1)[0]
    if b.label is not None:
        return False
    if _A_TITLE.match(line) or (line.isupper() and len(line) < 120):
        return True
    words = re.findall(r"[^\W\d_][\w'’-]*", line)
    if len(words) < 2 or len(line) >= 80 or b.first_page != b.last_page:
        return False
    if "\n" in b.first.strip() or re.search(r"[.,;:?!]$", line):
        return False
    return words[0][0].isupper() and all(w[0].isupper() or w in _IN_A_TITLE for w in words)


def _lacks_only_its_stop(a: _BodyPara, b: _BodyPara | None) -> bool:
    """The paragraph ends with no full stop and nothing is missing: the next number, a table or a
    heading follows on the same page, or the document ends there, and its last word, quotes and
    marks leave no sentence open."""
    if b is not None:
        numbers = [x.label or "" for x in (a, b)]
        counts_on = all(re.fullmatch(r"\d{1,4}", n) for n in numbers) and (
            int(numbers[1]) == int(numbers[0]) + 1
        )
        if a.last_page != b.first_page or b.first.lstrip()[:1].islower():
            return False
        if not (counts_on or _is_title(b)):
            return False
    text = a.last.rstrip()
    return (
        re.search(r"[^\W_][)\]\"”%]*$", text) is not None
        and not (_UNFINISHED.search(text) or _TITLE_END.search(text) or ends_in_abbreviation(text))
        and not _open_quotes(text, CutEnds(ends=True))
    )


def _cut_ends_of(
    conn: sqlite3.Connection, paragraphs: Sequence[GovDocParagraph]
) -> dict[str, CutEnds]:
    cuts = {}
    for d in {p.govdoc_id for p in paragraphs}:
        cuts[d] = cut_ends(conn, d)
        body = in_the_text(conn, d)
        for a, b in zip(body, [*body[1:], None], strict=False):  # none has no pairs
            if a.para_no in cuts[d] and _lacks_only_its_stop(a, b):
                cuts[d][a.para_no] = replace(cuts[d][a.para_no], ends=False)
            if b is not None and b.para_no in cuts[d] and _is_title(b):
                cuts[d][b.para_no] = replace(cuts[d][b.para_no], opens=False)
    return {p.id: cuts[p.govdoc_id].get(p.para_no, CutEnds()) for p in paragraphs}


def has_claims(conn: sqlite3.Connection, paragraph_id: str) -> bool:
    """Claims on any part of the paragraph (a case from before paragraphs were read whole may
    hold claims on a part after a page break)."""
    row = conn.execute(
        "SELECT 1 FROM claims c JOIN govdoc_paragraphs a ON a.id = c.paragraph_id"
        " JOIN govdoc_paragraphs b ON b.govdoc_id = a.govdoc_id AND b.para_no = a.para_no"
        " WHERE b.id = ? LIMIT 1",
        (paragraph_id,),
    )
    return row.fetchone() is not None


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class WholeDocument:
    """What every paragraph's proposal reads of all of them. Worked out once for a job: done again
    for each paragraph, 1,000 pages were not through after six minutes, the model's time aside."""

    labels: frozenset[str]
    cuts: dict[str, CutEnds]
    read: list[GovDocParagraph]


def whole_document(conn: sqlite3.Connection) -> WholeDocument:
    doc = load_paragraphs(conn)
    cuts = _cut_ends_of(conn, doc)
    # the earlier place is never looked for in half a sentence either
    read = [_blanked(p, without_cut_sentences(p, cuts[p.id])[1]) for p in doc]
    # from every paragraph, not only the ones read now: a label is defined once, for them all
    return WholeDocument(defined_labels(p.text for p in doc), cuts, read)


def _store_calls(
    conn: sqlite3.Connection, runs: Iterable[ModelRun], calls: Iterable[ModelCall]
) -> None:
    """Store what is not stored yet of these runs and calls, in the caller's transaction."""
    for m in runs:
        conn.execute(
            "INSERT OR IGNORE INTO model_runs (id, pipeline_run_id, purpose, model_name,"
            " model_sha256, prompt_version, prompt_sha256, params_json, seed,"
            " started_at_utc) VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                m.id,
                m.purpose,
                m.model_name,
                m.model_sha256,
                m.prompt_version,
                m.prompt_sha256,
                canonical_json(m.params),
                m.seed,
                _iso(m.started_at_utc),
            ),
        )
    for call in calls:
        conn.execute(
            "INSERT OR IGNORE INTO model_calls (id, model_run_id, seq, subject_json, prompt,"
            " raw_output, outcome, error, at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                call.id,
                call.model_run_id,
                call.seq,
                canonical_json(list(call.subject_ids)),
                call.prompt,
                call.raw_output,
                call.outcome.value,
                call.error,
                _iso(call.at_utc),
            ),
        )


def _ask_of_whole(
    conn: sqlite3.Connection, job: DocumentJob, own: GovDocParagraph, doc: list[GovDocParagraph]
) -> None:
    """Put the job's one call for this document now, if it is still to come, and store it at once.
    The extractor then finds the answer already there."""
    before = len(job.recorder.calls)
    job.places(own, doc)
    if new := job.recorder.calls[before:]:
        with conn:
            _store_calls(conn, job.model_runs, new)


def propose_claims(
    conn: sqlite3.Connection,
    extractor: LocalClaimExtractor,
    paragraphs: Sequence[GovDocParagraph],
    clock: Clock | None = None,
    whole: WholeDocument | None = None,
) -> ProposeResult:
    """Run the extractor on each paragraph that has no claims yet and store what it proposes."""
    now = (clock or (lambda: datetime.now(UTC)))()
    runs = getattr(extractor, "model_runs", ())
    result = ProposeResult(model_run_id=runs[0].id if runs else None)
    todo: list[GovDocParagraph] = []
    for p in paragraphs:
        if has_claims(conn, p.id):
            result.skipped.append(p.id)
        else:
            todo.append(p)
    # the calls that read the whole document, each run without the other (days.py, links.py)
    jobs = {
        k: j for k in ("day", "link") if (j := getattr(extractor, f"{k}_finder", None)) is not None
    }
    not_kept = {k: len(j.drops) for k, j in jobs.items()}
    before, typed = len(extractor.drops), len(getattr(extractor, "retypes", ()))
    ended = len(getattr(extractor, "quote_ends", ()))
    whole = whole or whole_document(conn)
    extractor.labels = whole.labels
    stored = len(extractor.recorder.calls)
    for p in todo:
        readable, cut = without_cut_sentences(p, whole.cuts[p.id])
        result.cut.extend(cut)
        if readable.text.strip():
            for j in jobs.values():
                _ask_of_whole(conn, j, readable, whole.read)
            result.claims.extend(extractor.extract_paragraph(readable, whole.read))
            with conn:
                _store_calls(conn, runs, extractor.recorder.calls[stored:])
            stored = len(extractor.recorder.calls)
    sent = [(p.id, x) for p in todo for x in extractor.places.get(p.id, ())]
    result.drops = extractor.drops[before:]
    docs = {p.govdoc_id for p in todo}
    failed = {k for k, j in jobs.items() if j.failed & docs}
    result.days_too_long = "day" in jobs and bool(jobs["day"].too_long & docs)
    result.days_failed, result.links_failed = "day" in failed, "link" in failed
    result.retypes = list(getattr(extractor, "retypes", ()))[typed:]
    result.quote_ends = list(getattr(extractor, "quote_ends", ()))[ended:]

    with conn:
        _store_calls(
            conn,
            (*runs, *(m for j in jobs.values() for m in j.model_runs)),
            (
                *extractor.recorder.calls[stored:],
                *(c for j in jobs.values() for c in j.recorder.calls),
            ),
        )
        for c in result.claims:
            if c.status != ClaimStatus.PROPOSED:
                raise ValueError(f"{c.id}: an extractor only proposes claims")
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
                "model_run_id": result.model_run_id,
                "claims": [c.id for c in result.claims],
                # Each stored row's SHA-256, so core/bundle/verify.py can tell a later edit made
                # outside Mabillon from the expert's logged changes (claim.status).
                "claim_sha256": {c.id: claim_digest(conn, c.id) for c in result.claims},
                "paragraphs": [p.id for p in todo],
                "skipped_paragraphs": result.skipped,
                "cut_sentences": [
                    {"paragraph_id": c.paragraph_id, "start": c.start, "end": c.end}
                    for c in result.cut
                ],
                "drops": [
                    {"paragraph_id": d.paragraph_id, "index": d.index, "reason": d.reason}
                    for d in result.drops
                ],
                "retyped": [
                    {
                        "claim_id": r.claim_id,
                        "from": r.was.value,
                        "to": r.now.value,
                        "words": r.words,
                    }
                    for r in result.retypes
                ],
                "quote_ends": [
                    {
                        "paragraph_id": x.paragraph_id,
                        "text": x.text,
                        "model_text": x.model_text,
                        "quotes": list(x.quotes),
                    }
                    for x in result.quote_ends
                ],
                "type_rules_version": TYPE_RULES_VERSION,
                **(
                    {
                        "places": [
                            {
                                "paragraph_id": pid,
                                "from": x.paragraph_id,
                                "kind": x.kind,
                                "name": x.name,
                                "spans": [list(s) for s in x.spans],
                                "day": x.day,
                                **({"said": x.said} if x.said else {}),
                            }
                            for pid, x in sent
                        ],
                        "place_rules_version": PLACE_RULES_VERSION,
                    }
                    if sent
                    else {}
                ),
                **{
                    f"{k}s_not_kept": [
                        {"paragraph_id": d.paragraph_id, "reason": d.reason}
                        for d in j.drops[not_kept[k] :]
                    ]
                    for k, j in jobs.items()
                },
                **{f"{k}_rules_version": JOB_VERSIONS[k] for k in jobs},
            },
        )
    return result
