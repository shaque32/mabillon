"""Selection audit: a draft request for the full extraction when only curated reports were supplied.

An examiner-curated report holds only what the examiner chose to include. When a case's evidence
sources are curated reports (or of unknown coverage), Mabillon drafts a request, for counsel to
review and send, for each phone's full extraction and the extraction summary. The draft is built
from the imported sources only: file names, SHA-256 hashes, tool and version, extraction type and
dates as each report states them. Bracketed fields are for counsel to fill in. It is a draft,
not legal advice, and Mabillon never sends it anywhere.
"""

from __future__ import annotations

import html
import sqlite3
from dataclasses import dataclass

from core.report.fmt import q
from core.restore.store import load_exhibits, stale_reason, tally
from core.selection.audit import reworded

# 1.1.0: the draft names the product Mabillon (formerly Baker). Nothing else changed.
# 1.2.0: says only what the case shows. The files listed are part of the evidence produced, not
# all of it; only a curated report is said to hold what an examiner chose; a file that does not
# state its coverage is said to not state it; the request leaves out what was already produced;
# an exhibit's names and times are not counted as messages, and counsel is told of an
# exhibit still to be searched, which is not counted, and of a line whose words are in a message
# with other punctuation, which is not listed as not located.
LETTER_VERSION = "1.2.0"


@dataclass(frozen=True)
class SourceLine:
    id: str
    file_name: str
    fidelity: str
    extraction_type: str
    sha256: str
    tool: str
    extracted_at_utc: str | None
    device: str | None
    messages: int


def _evidence_sources(conn: sqlite3.Connection) -> list[SourceLine]:
    rows = conn.execute(
        "SELECT s.id, s.file_name, s.fidelity, s.extraction_type, s.sha256,"
        " trim(coalesce(s.tool_name, '') || ' ' || coalesce(s.tool_version, '')),"
        " s.extracted_at_utc, (SELECT group_concat(d.label, '; ') FROM devices d"
        " WHERE d.source_id = s.id), (SELECT COUNT(*) FROM messages m WHERE m.source_id = s.id)"
        " FROM sources s WHERE s.kind != 'govdoc' ORDER BY s.id"
    )
    return [SourceLine(*r) for r in rows]


def needs_request(conn: sqlite3.Connection) -> list[SourceLine]:
    """The evidence sources a full extraction is requested for: every curated report and every
    source of unknown coverage. Empty when every source is a full extraction (or none exist)."""
    return [s for s in _evidence_sources(conn) if s.fidelity != "full_extraction"]


def has_evidence(conn: sqlite3.Connection) -> bool:
    """Whether any phone file is in the case."""
    return bool(_evidence_sources(conn))


def _exhibits_not_found(
    conn: sqlite3.Connection,
) -> tuple[list[tuple[str, int, int]], int, int]:
    """(exhibit label, quoted messages not found, quoted messages) for each exhibit with a miss,
    how many quoted messages are not misses because a message holds the same words with other
    punctuation, and how many exhibits have no current search, which says nothing of a miss."""
    missing, other, due = [], 0, 0
    for ex in load_exhibits(conn):
        if stale_reason(conn, ex.id) or not (t := tally(conn, ex.id)).searched:
            due += 1
        elif t.missing:
            same = len(reworded(conn, ex.id))
            other += same
            if t.missing > same:
                missing.append((ex.label, t.missing - same, t.quoted))
    return missing, other, due


def _items(ns: list[int], total: int) -> str:
    """Which listed files a sentence is about: "It" and "Each" for all, else "Items 1, 3"."""
    if total == 1:
        return "It"
    if len(ns) == total:
        return "Each"
    return f"Item{'' if len(ns) == 1 else 's'} {', '.join(map(str, ns))}"


def _what_was_produced(srcs: list[SourceLine]) -> str:
    """What the listed files are, as far as each file and its format say."""
    curated = [n for n, s in enumerate(srcs, start=1) if s.fidelity == "curated_report"]
    unstated = [n for n in range(1, len(srcs) + 1) if n not in curated]
    listed = "file" if len(srcs) == 1 else "files"
    said = f"The phone evidence produced in discovery so far includes the {listed} listed below."
    if curated:
        who = _items(curated, len(srcs))
        said += (
            f" {who} are examiner-generated reports."
            if who.startswith("Items")
            else f" {who} is an examiner-generated report."
        ) + (
            " A report of this kind contains only the records the examiner chose to include, so it "
            "does not show the full contents of the extraction it was generated from."
        )
    if unstated:
        who = _items(unstated, len(srcs))
        does = "do" if who.startswith("Items") else "does"
        said += f" {who} {does} not state whether everything in the extraction is included."
    return said


def _as_reported(extraction_type: str) -> str:
    if extraction_type == "unknown":
        return "[not stated in the report]"
    return extraction_type.replace("_", " ")


def request_letter(conn: sqlite3.Connection) -> str | None:
    """The draft as plain text, or None when no source needs it."""
    srcs = needs_request(conn)
    if not srcs:
        return None
    full = [s for s in _evidence_sources(conn) if s.fidelity == "full_extraction"]
    lines = [
        "DRAFT FOR COUNSEL'S REVIEW. Generated by Mabillon from the imported sources. Not legal "
        "advice. Check every detail against the discovery before sending.",
        "",
        "[Date]",
        "",
        "[Name], [Title]",
        "[Office of the prosecuting attorney]",
        "[Address]",
        "",
        "Re: [Case caption], [Case number]. Request for complete phone extractions and "
        "extraction documentation",
        "",
        "Dear [Name]:",
        "",
        _what_was_produced(srcs) + " To review that evidence completely, the defense requests "
        "the following for each device listed, except what has already been produced:",
        "",
        "1. The complete forensic extraction in its native format (for example the full "
        "extraction package or image produced by the acquisition tool, and any reader package "
        "made from it), with its hash values.",
        "2. The extraction summary or acquisition report: acquisition method and extraction type, "
        "tool name and version, date and time of acquisition, the examiner, and the hash "
        "verification results.",
        "3. A description of how the report was produced from the extraction: the filters, "
        "search terms, categories, date ranges, tags or bookmarks used to select records, and "
        "the time zone and display settings applied.",
        "4. The examiner's notes and any processing logs for the extraction and the report.",
        "",
        "Files this request covers:",
        "",
    ]
    for n, s in enumerate(srcs, start=1):
        coverage = (
            "examiner-curated report"
            if s.fidelity == "curated_report"
            else "coverage not stated in the file"
        )
        lines += [
            f"  {n}. {s.file_name} ({coverage})",
            f"     Device: {s.device or '[not stated in the report]'}",
            f"     Extraction type as reported: {_as_reported(s.extraction_type)}",
            f"     Tool as reported: {s.tool or '[not stated in the report]'}",
            f"     Extraction date as reported: {s.extracted_at_utc or '[not stated]'}"
            + (" (UTC)" if s.extracted_at_utc else ""),
            f"     SHA-256 of the file received: {s.sha256}",
        ]
    missing, other, due = _exhibits_not_found(conn)
    if missing:
        lines += [
            "",
            "In addition, some messages quoted in the government's exhibits could not be "
            "located in the phone records produced so far, so the defense cannot review them in "
            "context:",
            "",
        ]
        lines += [
            f"  - {label}: {m} of {n} quoted message{'' if n == 1 else 's'} not located"
            for label, m, n in missing
        ]
        lines += [
            "",
            "Please produce the native records for those messages with their surrounding "
            "conversations, or identify where they appear in the material already produced.",
        ]
    if other:
        lines += [
            "",
            f"[Before sending: {other} quoted message{' is' if other == 1 else 's are'} not listed "
            "as not located. The phone records do not hold "
            f"{'it' if other == 1 else 'them'} word for word, but a message holds the same words "
            "with different punctuation. The exhibit's page shows which.]",
        ]
    if due:  # no names: the Exhibits page marks each one
        lines += [
            "",
            f"[Before sending: this draft does not say whether the messages in {due} "
            f"exhibit{'' if due == 1 else 's'} were located. The files in the case, or Mabillon's "
            "search, changed after the last search, or the case held no message to search. The "
            f"Exhibits page marks {'it' if due == 1 else 'each one'}.]",
        ]
    if full:
        lines += [
            "",
            "A full extraction was already produced for: "
            + "; ".join(s.file_name for s in full)
            + ". This request covers the other sources only.",
        ]
    lines += [
        "",
        "Please let me know when these materials will be available, or contact me to arrange "
        "a time to inspect them.",
        "",
        "Sincerely,",
        "",
        "[Name]",
        "[Counsel for the defendant]",
        "",
        f"(Mabillon request draft {LETTER_VERSION})",
    ]
    return "\n".join(lines)


def letter_body(conn: sqlite3.Connection) -> str:
    """The draft request, or a line saying none is needed (the report's Selection audit section
    ends with it, core/report/selection.py)."""
    out: list[str] = []
    text = request_letter(conn)
    srcs = needs_request(conn)
    if text is None:
        out.append(
            "<p>Every evidence source in this case is recorded as a full extraction, so no "
            "request for one is drafted.</p>"
            if _evidence_sources(conn)
            else "<p class='muted'>No evidence source is imported.</p>"
        )
        return "".join(out)
    names = ", ".join(q(s.file_name) for s in srcs)
    out.append(
        f"<p>Not recorded as a full extraction: {names}. Records an examiner "
        "left out of a curated report were not available to Mabillon, so a finding here can change "
        "once the full extraction is reviewed. Below is a draft request for the full "
        "extraction and the extraction summary, for counsel to review. It is not legal advice "
        "and Mabillon does not send it.</p>"
        f"<pre class='letter'>{html.escape(text)}</pre>"
    )
    return "".join(out)
