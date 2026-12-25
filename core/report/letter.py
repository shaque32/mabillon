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
from dataclasses import dataclass, field

from core.report.fmt import q
from core.restore.store import load_exhibits, stale_reason, tally
from core.selection.audit import label_unsure, reworded

# 1.1.0: the draft names the product Mabillon (formerly Baker). Nothing else changed.
# 1.2.0: says only what the case shows. The files listed are part of the evidence produced, not
# all of it; only a curated report is said to hold what an examiner chose; a file that does not
# state its coverage is said to not state it; the request leaves out what was already produced;
# an exhibit's names and times are not counted as messages, and counsel is told of an
# exhibit still to be searched, which is not counted, and of a line whose words are in a message
# with other punctuation, or beside words that were not compared, which is not listed as not
# located.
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


@dataclass
class _Quoted:
    """What the case's exhibits quote, as far as the request must speak of it."""

    # exhibit label, quoted messages not found, quoted messages: each exhibit with a miss
    missing: list[tuple[str, int, int]] = field(default_factory=list)
    other: int = 0  # not misses, because a message holds the same words with other punctuation
    # exhibit label, quoted messages found, or found with other punctuation, beside words or a
    # time that were not compared and may be part of the message
    unsure: list[tuple[str, int]] = field(default_factory=list)
    # exhibit label, parts not counted as quoted messages (Tally.aside): one may still be a message
    aside: list[tuple[str, int]] = field(default_factory=list)
    due: int = 0  # exhibits with no current search, which says nothing of a miss


def _quoted(conn: sqlite3.Connection) -> _Quoted:
    out = _Quoted()
    for ex in load_exhibits(conn):
        if stale_reason(conn, ex.id) or not (t := tally(conn, ex.id)).searched:
            out.due += 1
            continue
        same = reworded(conn, ex.id).values()
        apart = sum(label_unsure(conn, lk) for lk in same)
        out.other += len(same) - apart
        if t.missing > len(same):
            out.missing.append((ex.label, t.missing - len(same), t.quoted))
        if t.aside:
            out.aside.append((ex.label, len(t.aside)))
        if n := len(t.unsure) + apart:
            out.unsure.append((ex.label, n))
    return out


def _by_exhibit(counts: list[tuple[str, int]]) -> tuple[int, str]:
    """The total, and "Exhibit 4: 1; Exhibit 7: 2"."""
    return sum(k for _label, k in counts), "; ".join(f"{label}: {k}" for label, k in counts)


def _aside_note(aside: list[tuple[str, int]]) -> str:
    n, where = _by_exhibit(aside)
    one = n == 1
    return (
        f"[Before sending: {n} part{' of an exhibit is' if one else 's of the exhibits are'} not "
        f"counted as {'a quoted message' if one else 'quoted messages'} ({where}), because "
        f"{'it' if one else 'each'} is only a name, a time, or one word printed beside them. If "
        f"{'it' if one else 'one'} is a message itself and the phone records do not show it, ask "
        f"for it too. The exhibit's page marks {'it' if one else 'them'}.]"
    )


def _unsure_note(unsure: list[tuple[str, int]]) -> str:
    n, where = _by_exhibit(unsure)
    it = "it" if n == 1 else "them"
    return (
        f"[Before sending: {n} quoted message{' is' if n == 1 else 's are'} not listed as not "
        f"located ({where}), but the exhibit prints words or a time beside {it} that Mabillon did "
        "not compare with the phone records. If those are part of the message, ask for it too. The "
        "exhibit's page shows them.]"
    )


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
    quoted = _quoted(conn)
    other, due = quoted.other, quoted.due
    if quoted.missing:
        lines += [
            "",
            "In addition, some messages quoted in the government's exhibits could not be "
            "located in the phone records produced so far, so the defense cannot review them in "
            "context:",
            "",
        ]
        lines += [
            f"  - {label}: {m} of {n} quoted message{'' if n == 1 else 's'} not located"
            for label, m, n in quoted.missing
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
    if quoted.unsure:
        lines += ["", _unsure_note(quoted.unsure)]
    if quoted.aside:
        lines += ["", _aside_note(quoted.aside)]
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
