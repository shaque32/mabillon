"""Context Restore in HTML: one section per exhibit, shared by the report and the review screen.

Everything quoted (exhibit text, message text, sender text as printed) goes through q(), so the
forbidden-word check can tell it from the tool's own words. A highlighted span is its own q()
element inside <mark>, because a cited span never contains markup.

Display rules:
- A match shows how it was found (exact, tolerant, transliteration), what the tolerant step set
  aside, the words the exhibit added that were not compared (a printed time or sender), the words
  it left out (an ellipsis), and whether the message goes on past the quoted words.
- The match is tier derived (code found and verified it). Messages are observed. The phone's
  local time is derived from UTC and the phone's zone.
- A quoted message that was not found says what was searched and each source's coverage, and
  never that the message does not exist.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

from core.contracts import ExcerptSplit, Exhibit, ExhibitExcerpt, ExhibitMatch, MatchMethod
from core.ingest import forwarded
from core.report.fmt import e, q, value
from core.restore.fold import differences
from core.restore.match import MAX_MATCHES, around, omitted, texts_of
from core.restore.store import (
    FIDELITY_WORDS,
    Tally,
    load_excerpts,
    load_exhibits,
    load_matches,
    searched_sources,
    stale_reason,
    tally,
)
from core.restore.view import ContextView, Line, match_view
from core.selection.audit import held_otherwise, label_unsure, stored_as_one
from core.selection.picks import Lookup

REWORDED_SHOWN = 3  # messages printed for a line whose words they hold with other punctuation
REPORT_CONTEXT_MAX_MATCHES = 3  # excerpts with more matches list them without full context

# related_threads (core/restore/view.py) lists none: what that rules out, and what it does not.
NO_RELATED = (
    "<p class='muted'>No related thread found. On this phone, that is a thread sharing an "
    "identifier other than the phone's own; anywhere else, one sharing at least two. A thread "
    "elsewhere that shares only one is not listed.</p>"
)

CSS = """
mark { background: #fbf1cf; color: inherit; padding: 0 2px; border-radius: 3px;
  border-bottom: 2px solid var(--await); }
tr.target td { font-weight: bold; background: var(--warn); }
.ctx td { font-size: 12px; } .ctx td.t { white-space: nowrap; }
.exhibit { border: 1px solid var(--line); border-radius: 8px;
  background: var(--card); padding: 6px 20px 14px; margin: 18px 0; }
.nf { color: var(--await); font-weight: bold; }
.piece { font: 12.5px var(--mono); border: 1px solid var(--line);
  background: var(--panel); padding: 0 4px; white-space: pre-wrap; }
pre.letter { white-space: pre-wrap; border: 1px solid var(--line); background: var(--panel);
  padding: 12px; font: 13px/1.45 var(--mono); }
.item { border: 1px solid var(--line); padding: 8px 12px; margin: 10px 0; }
pre.exhibit-text { white-space: pre-wrap; font: 13px/1.45 var(--mono);
  background: var(--panel); padding: 8px; border: 1px solid var(--line); }
"""

METHOD_WORDS = {
    MatchMethod.EXACT: "Exact match: character for character",
    MatchMethod.TOLERANT: "Tolerant match",
    MatchMethod.TRANSLITERATION: "Transliteration match (Cyrillic and Latin spelling)",
}


def shown(text: str) -> str:
    """A piece of cited text set off in its own box, so spaces and punctuation stay visible."""
    return f"<span class='piece'>{q(text)}</span>"


def highlighted(text: str, spans: tuple[tuple[int, int], ...]) -> str:
    """The full text, the matched spans marked."""
    out, pos = [], 0
    for a, b in spans:
        if a > pos:
            out.append(q(text[pos:a]))
        out.append(f"<mark>{q(text[a:b])}</mark>")
        pos = b
    if pos < len(text):
        out.append(q(text[pos:]))
    return "".join(out)


def body_of(conn: sqlite3.Connection, record_id: str) -> str:
    r = conn.execute("SELECT body FROM messages WHERE id = ?", (record_id,)).fetchone()
    return r[0] if r else ""


def match_notes(
    excerpt: ExhibitExcerpt, m: ExhibitMatch, body: str, unsure: bool = False
) -> list[str]:
    """Plain statements about how the exhibit's words relate to the message, all from code.
    unsure: what the exhibit prints beside them may be part of the message (Tally.unsure)."""
    notes = [METHOD_WORDS[m.method] + "."]
    if m.method is not MatchMethod.EXACT:
        diffs: list[str] = []
        for (a, b), (c, d) in zip(m.excerpt_spans, m.spans, strict=True):
            for dname in differences(excerpt.text[a:b], body[c:d], m.method.value):
                if dname not in diffs:
                    diffs.append(dname)
        if diffs:
            notes.append("The exhibit and the message differ in: " + ", ".join(diffs) + ".")
    before = excerpt.text[: m.excerpt_spans[0][0]].strip()
    after = excerpt.text[m.excerpt_spans[-1][1] :].strip()
    if before or after:
        parts = ([f"before the quoted words {shown(before)}"] if before else []) + (
            [f"after them {shown(after)}"] if after else []
        )
        notes.append(
            "Exhibit text set aside, not compared"
            + (
                ""
                if unsure
                else " (a label, time or punctuation the exhibit prints around the message)"
            )
            + ": "
            + "; ".join(parts)
            + "."
        )
        if unsure:
            notes.append(
                "<strong>The match does not cover that text.</strong> Mabillon cannot tell whether "
                "it is a name or time printed beside the message or part of what the exhibit "
                "quotes."
            )
    gaps = [g for g in omitted(body, m.spans) if g.strip()]
    if gaps:
        notes.append(
            "<strong>The exhibit leaves out words from this message:</strong> "
            + "; ".join(shown(g.strip()) for g in gaps)
            + "."
        )
    if any(t.strip() for t in around(body, m.spans)):
        notes.append("<strong>The exhibit quotes only part of this message.</strong>")
    if len(texts_of(body)) > 1:
        notes.append(
            "<strong>This record holds two texts, apart by a line with ‖.</strong> The exhibit "
            "quotes one of them. Open the record in the tool that made the export to see both."
        )
    return notes


def not_found_text(conn: sqlite3.Connection, excerpt: ExhibitExcerpt) -> str:
    if not excerpt.source_ids:
        return f"<p><span class='nf'>Not searched.</span> {e(excerpt.searched)}</p>"
    curated = [
        s[1]
        for s in searched_sources(conn)
        if s[0] in excerpt.source_ids and s[2] != "full_extraction"
    ]
    out = (
        "<p><span class='nf'>Not found in the messages searched.</span> This does not show "
        "that the message was never sent or received. "
    )
    if curated:
        out += (
            "; ".join(value(name) for name in curated)
            + (" is" if len(curated) == 1 else " are")
            + " not a full extraction: messages left out of a curated report were not available "
            "to search. See the draft request for the full extraction (Selection audit). "
        )
    return out + f"</p><p class='muted'>{e(excerpt.searched)}</p>"


def reworded_text(conn: sqlite3.Connection, lk: Lookup) -> str:
    """A line not found word for word, whose words are in a message with other punctuation."""
    n = len(lk.reworded)
    out = [
        "<p><span class='nf'>Not found word for word.</span> The same words with different "
        f"punctuation are in {n:,} message{'' if n == 1 else 's'}, so this line is not counted as "
        f"found.{_not_compared(conn, lk)}</p><ul class='notes'>"
    ]
    return "".join(out) + _listed(conn, lk.reworded) + "</ul>"


def _not_compared(conn: sqlite3.Connection, lk: Lookup) -> str:
    if not label_unsure(conn, lk):
        return ""
    return (
        f" In at least one, {shown(lk.before)} in front of the words was not compared: "
        "Mabillon cannot tell whether it is part of what the exhibit quotes."
    )


def other_symbols_text(conn: sqlite3.Connection, lk: Lookup) -> str:
    """After "Not found": the messages holding the line's words with another symbol or number."""
    ids = tuple(rid for rid in lk.hits if rid not in lk.reworded)
    return (
        "<p>The same words with other symbols or numbers are in "
        f"{len(ids):,} message{'' if len(ids) == 1 else 's'}.{_not_compared(conn, lk)} Check this "
        f"line against the exhibit.</p><ul class='notes'>{_listed(conn, ids)}</ul>"
    )


def _listed(conn: sqlite3.Connection, ids: tuple[str, ...]) -> str:
    out = []
    for rid in ids[:REWORDED_SHOWN]:
        source, locator, body = conn.execute(
            "SELECT source_id, locator, body FROM messages WHERE id = ?", (rid,)
        ).fetchone()
        out.append(
            f"<li><span class='mono'>{e(source)} {e(locator)}</span> (observed): {shown(body)}</li>"
        )
    if len(ids) > REWORDED_SHOWN:
        out.append(f"<li>{len(ids) - REWORDED_SHOWN:,} more.</li>")
    return "".join(out)


def context_table(lines: tuple[Line, ...] | list[Line]) -> str:
    out = [
        "<table class='ctx'><thead><tr><th>UTC (observed)</th><th>Phone's local time "
        "(derived)</th><th>As printed</th><th>Sender</th><th>Direction</th><th>Message</th>"
        "<th>Tier</th><th>Source</th></tr></thead>"
    ]
    for ln in lines:
        who = q(ln.sender) + (f"<br>shown as {q(ln.shown_as)}" if ln.shown_as else "")
        cls = " class='target'" if ln.is_target else ""
        label = forwarded.copy_label(ln.locator)
        body = q(ln.body) + (f"<br><strong class='warn'>{e(label)}</strong>" if label else "")
        out.append(
            f"<tr{cls}><td class='t'>{e(ln.utc)}</td><td class='t'>{e(ln.local)}</td>"
            f"<td>{q(ln.raw or 'not given')}{e(ln.raw_note)}</td><td>{who}</td>"
            f"<td>{e(ln.direction)}</td>"
            f"<td>{body}</td><td>{e(ln.tier.value)}</td>"
            f"<td class='mono'>{e(ln.source_id)} {e(ln.locator)}</td></tr>"
        )
    out.append("</table>")
    return "".join(out)


def view_block(view: ContextView) -> str:
    t = view.thread
    out = [
        f"<p>Conversation: {q(t.app)} thread {q(t.title or '(untitled)')} on {q(t.device)} in "
        f"{q(t.file_name)}, {t.messages:,} messages"
        + (f", {e(t.first_utc)} to {e(t.last_utc)} UTC" if t.first_utc else "")
        + f". Showing {len(view.lines)}"
        + (
            f"; {view.before:,} earlier and {view.after:,} later not shown"
            if view.before or view.after
            else ""
        )
        + ".</p>",
        context_table(view.lines),
    ]
    if view.related:
        out.append(
            "<h4>Related threads between the same participants</h4><p class='muted'>Matched by "
            "identifier as the sources show it (phone numbers by their digits), plus identity "
            "links an expert confirmed. Messages from the same period as the conversation "
            "above.</p>"
        )
        for r in view.related:
            rt = r.thread
            out.append(
                f"<p><strong>{q(rt.app)} thread {q(rt.title or '(untitled)')}</strong> on "
                f"{q(rt.device)} in {q(rt.file_name)} ({rt.messages:,} messages). Shares "
                + ", ".join(q(s.split(":", 1)[1]) for s in r.shared)
                + ".</p>"
            )
            if r.nearest:
                out.append(
                    "<p class='muted'>No message in this thread falls in the same period. "
                    + ("The nearest before and after:" if r.lines else "")
                    + "</p>"
                )
            if r.lines:
                out.append(context_table(r.lines))
            if r.more:
                out.append(f"<p class='muted'>{r.more:,} more messages in the period.</p>")
    else:
        out.append(NO_RELATED)
    return "".join(out)


def same_sentence(seqs: tuple[int, ...], noun: str) -> str:
    """That these quoted messages of an exhibit are one message (picks.py one_message)."""
    each = [str(n) for n in seqs]
    return (
        f"{noun.capitalize()}s {', '.join(each[:-1])} and {each[-1]} were found in one and "
        "the same message in the phone records."
    )


def found_sentence(t: Tally, split: ExcerptSplit, other_marks: int = 0) -> str:
    """How many of an exhibit's quoted messages were found, how many are in a message only with
    other punctuation, and how many parts of it are not counted as quoted messages."""
    if not t.searched:
        return "Not searched yet: no message was in the case when this exhibit was last searched."
    said = (
        f"{t.found} of {t.quoted} quoted message{'' if t.quoted == 1 else 's'} found in the "
        "extraction."
        if t.quoted
        else "No quoted message to look for."
    )
    if other_marks:
        said += (
            f" For {other_marks} more, a message holds the same words with different punctuation; "
            f"{'it is' if other_marks == 1 else 'they are'} not counted as found."
        )
    if n := len(t.aside):
        part = "line" if split is ExcerptSplit.LINE else "paragraph"
        said += (
            f" {n} {part} is not counted: it is only a name, a time, or one word printed beside "
            "them."
            if n == 1
            else f" {n} {part}s are not counted: each is only a name, a time, or one word printed "
            "beside them."
        )
    if n := len(t.unsure):
        said += (
            f" In {n} of those found, the exhibit prints words or a time beside the message that "
            "the match does not cover."
        )
    return said


def exhibit_section(
    conn: sqlite3.Connection,
    ex: Exhibit,
    match_link: Callable[[ExhibitMatch], str] | None = None,
    full_context: bool = True,
) -> str:
    """One exhibit: header, each quoted message with its matches or what was searched.

    match_link (the review screen) links each match to its own context page; the report has
    none and prints the context inline instead, for excerpts with few matches.
    """
    out = [f"<div class='exhibit' id='{e(ex.id)}'>"]
    out.append(
        f"<h3>{q(ex.label)}</h3><p class='muted'>Pasted by {e(ex.added_by)} on "
        f"{e(ex.added_at_utc.strftime('%Y-%m-%d %H:%M:%S UTC'))}; SHA-256 of the pasted text "
        f"<span class='mono'>{e(ex.sha256)}</span>; one quoted message per "
        f"{'line' if ex.split.value == 'line' else 'paragraph'}.</p>"
    )
    counted = tally(conn, ex.id)
    stale = stale_reason(conn, ex.id)
    held = held_otherwise(conn, ex.id)
    other = {k: lk for k, lk in held.items() if lk.loose}
    if not stale:  # an old count would read as the result of the search that is due
        said = [found_sentence(counted, ex.split, len(other))]
        said += [same_sentence(seqs, "quoted message") for seqs in stored_as_one(conn, ex.id)]
        out.append(f"<p>{' '.join(said)}</p>")
    else:
        out.append(f"<div class='banner'><strong>Search again.</strong> {e(stale)}</div>")
    for x in load_excerpts(conn, ex.id):
        matches = load_matches(conn, x.id)
        aside = counted.searched and x.id in counted.aside
        heading = f"Part {x.seq}, not counted" if aside else f"Quoted message {x.seq}"
        out.append(f"<h4>{heading}</h4><blockquote>{q(x.text)}</blockquote>")
        if aside and not matches:
            out.append(
                "<p class='muted'>Only a name, a time, or one word printed beside them: too "
                "little to say whether a message is in the records.</p>"
            )
            continue
        if not matches:
            lk = other.get(x.id)
            out.append(reworded_text(conn, lk) if lk else not_found_text(conn, x))
            if not lk and x.id in held:
                out.append(other_symbols_text(conn, held[x.id]))
            continue
        if len(matches) > 1:
            if len(matches) >= MAX_MATCHES:  # x.searched says when more were found
                out.append(
                    f"<p>{len(matches)} messages holding it are shown; check which one the exhibit "
                    f"means.</p><p class='muted'>{e(x.searched)}</p>"
                )
            else:
                out.append(
                    f"<p>Found in {len(matches)} messages. Each is shown; check which one the "
                    "exhibit means.</p>"
                )
        for m in matches:
            body = body_of(conn, m.record_id)
            src = conn.execute(
                "SELECT file_name, fidelity FROM sources WHERE id = ?", (m.ref.source_id,)
            ).fetchone()
            where = f"{q(src[0])} ({e(FIDELITY_WORDS.get(src[1], src[1]))})" if src else ""
            link = f" <a href='{e(match_link(m))}'>Open in context</a>" if match_link else ""
            out.append(
                f"<div class='item'><p>{where} <span class='mono'>{e(m.ref.locator)} "
                f"{e(m.record_id)}</span> · tier derived (found and verified by code, matcher "
                f"{e(m.matcher_version)}){link}</p>"
                f"<blockquote>{highlighted(body, m.spans)}</blockquote><ul>"
                + "".join(f"<li>{n}</li>" for n in match_notes(x, m, body, x.id in counted.unsure))
                + "</ul>"
            )
            if full_context and match_link is None and len(matches) <= REPORT_CONTEXT_MAX_MATCHES:
                out.append(view_block(match_view(conn, m)))
            out.append("</div>")
        if full_context and match_link is None and len(matches) > REPORT_CONTEXT_MAX_MATCHES:
            out.append(
                "<p class='muted'>Too many matches to print each conversation here; open them "
                "on the review screen.</p>"
            )
    out.append("</div>")
    return "".join(out)


def restore_section(conn: sqlite3.Connection) -> str:
    """The report's Context Restore section: every exhibit the expert pasted."""
    exhibits = load_exhibits(conn)
    out = [
        "<h2 id='context-restore'>Context Restore</h2><p>Messages the government quotes in its "
        "exhibits, found in the extraction and shown in their own conversations. Code finds and "
        "verifies every match; no model decides one. Context can weaken or strengthen the "
        "government's reading.</p>"
    ]
    if not exhibits:
        out.append("<p class='muted'>No exhibit was added to this case.</p>")
        return "".join(out)
    out += [exhibit_section(conn, ex) for ex in exhibits]
    return "".join(out)
