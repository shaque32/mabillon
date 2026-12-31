"""Quoted messages (/selection): what the government's document quotes from the phones, and what
was sent around it and is not quoted.

A plain page: one sentence with the finding, a row for each paragraph that quotes a message, the
quotes that need a look, and at the end what is kept for the record. A quote leads to the page of
its paragraph (ui/context_pages.py). ui/quotes.py words what was found; the counts are those of
core/selection/audit.py, which the report's Selection section prints too.

Pure functions of the case database, like ui/pages.py. Nothing here writes to the case, no model
is involved, and nothing changes a verdict.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable

from core.report.fmt import e, q, value
from core.report.letter import needs_request
from core.report.selection import anchor, totals
from core.restore.store import load_excerpts, load_exhibits, searched_sources
from core.review.status import claim_states
from core.selection.audit import SelectionAudit, Unit, selection_audit
from core.selection.paired import PairedCheck, paired_check
from ui import larger, quotes
from ui import parts as k
from ui.around import numbered, para, paragraph, paragraph_link
from ui.pages import Page, link
from ui.talk import Files, number, short, upper

TABS = (("/selection", "Quoted messages"), ("/exhibits", "Exhibits"))
EXHIBITS = 3  # exhibits with a row of their own at the end of Quoted messages; more fold
NAMED = 3  # quotes a sentence names one by one; more are counted
CURATED = "whoever made {it} chose which records went in"
UNTESTED = "export format is untested: check results against the source tool"


def selection_page(conn: sqlite3.Connection, page: Page) -> str:
    audit, files = selection_audit(conn), Files(conn)
    states = claim_states(conn)
    paired = paired_check(conn, states, audit)
    several = len(audit.docs) > 1
    if several and audit.sources:
        say = (
            f"The case holds {number(len(audit.docs))} government documents. Each is counted on "
            "its own."
        )
    else:
        say = _found(audit, audit.of("document"), not several)
    units = quotes.quoting(audit)
    body = (
        "<div class='pl pg-selection'><h1>Quoted messages</h1>"
        + k.tabs("Related pages", TABS, "/selection")
        + k.plain(say)
        + "".join(_document(files, audit, d, title, several) for d, title in audit.docs)
        + (_around_means(audit) if units else "")
        + larger.section(files, paired)
        + k.closing(
            _exhibits(conn, audit),
            _skipped(audit),
            _tagged(files, audit),
            k.ending("For the record", _record(conn, files, audit, paired))
            if audit.docs or audit.sources
            else "",
        )
        + "</div>"
    )
    return page.wrap("Quoted messages", body)


# ---------------------------------------------------------------- the quotes of a document


def _found(audit: SelectionAudit, units: list[Unit], alone: bool = True) -> str:
    """What the quotes of a document come to, for none, one and many. alone: the case holds no
    other document; else the sentence stands under this one's title."""
    setup = "<a href='/setup'>Set up and run</a>"
    if not audit.docs:
        return f"The case holds no government document yet. Import it in {setup}."
    if not audit.sources:
        whose = "the document's" if alone else "the documents'"
        return (
            f"The case holds no phone report yet, so {whose} quotes are not looked for. Import one "
            f"in {setup}."
        )
    the, its, inside = (
        ("The document", "the government's quotes", "in its document")
        if alone
        else ("It", "its quotes", "in it")
    )
    looked = [lk for u in units for lk in u.lookups if not lk.skipped]
    if not looked:
        some = any(u.lookups for u in units)
        only = "only names, single words and blacked-out text" if some else "no words"
        return f"{the} puts {only} in quotation marks, so there is no message to find."
    if not any(lk.places for lk in looked):
        n, whose = len(looked), "The document's" if alone else "Its"
        missing = all(quotes.state(lk) == "missing" for lk in looked)
        if n == 1:
            what = "was not found in the phone records" if missing else "is not tied to one message"
            return f"{whose} one quote {what}."
        what = "was found in the phone records" if missing else "is tied to one message"
        return f"None of {whose[:1].lower()}{whose[1:]} {n} quotes {what}."
    passages = [p for u in units for p in u.passages]
    unknown = quotes.no_time(passages)
    if unknown and all(p.untimed for p in passages):
        return unknown
    after = f" {unknown}" if unknown else ""
    left = quotes.count_left(audit, units)
    if left:
        return (
            f"{k.count(left, 'message')} sent around {its} {'is' if left == 1 else 'are'} not "
            f"quoted {inside}.{after}"
        )
    if all(p.exchange == len(p.picked_ids) for p in passages):
        return f"No other message was found within an hour of {its}.{after}"
    also = " or may be" if any(p.maybe for p in passages) else ""
    return f"Every message found around {its} is{also} quoted {inside}.{after}"


def _document(files: Files, audit: SelectionAudit, doc: str, title: str, several: bool) -> str:
    """One document's paragraphs with a quote placed on a message, then its quotes that need a
    look. several: the case has more than one, so its title and finding stand over them."""
    every = [u for u in audit.of("document") if u.doc == doc]
    units = [u for u in quotes.quoting(audit) if u.doc == doc]
    out = f"<h2>{q(title)}</h2>" if several else ""
    if not audit.sources:
        return out + _waiting(every)
    out += f"<p>{_found(audit, every, alone=False)}</p>" if several else ""
    if units:
        out += (
            "<div class='pl-card'><table class='pl-list'><thead><tr><th>Paragraph</th>"
            "<th>It quotes</th><th class='r'>Not quoted</th></tr></thead><tbody>"
            + "".join(_paragraph_row(audit, u) for u in units)
            + "</tbody></table></div>"
            + _two_texts(units)
        )
    rows = [
        (f"Paragraph {value(numbered(u))}", f"“{short(lk.text)}”", quotes.check(files, u, lk))
        for u in every
        for lk in u.lookups
        if quotes.state(lk) not in ("placed", "aside")
    ]
    out += quotes.look(rows, "quote", ("Paragraph", "It quotes", "What to check"))
    if any(map(quotes.missing, every)):
        out += f"<p class='pl-note'>{quotes.NEVER}</p>"
    return out


def _waiting(units: Iterable[Unit]) -> str:
    """What a document quotes, while the case holds no phone report to look for it in."""
    rows = [
        f"<tr id='{e(anchor(u.id))}'><td class='no'>{value(numbered(u))}</td><td class='w'>"
        + "<br>".join(f"“{short(lk.text)}”" for lk in u.lookups if not lk.skipped)
        + "</td></tr>"
        for u in units
        if not all(lk.skipped for lk in u.lookups)
    ]
    if not rows:
        return ""
    return (
        "<div class='pl-card'><table class='pl-list'><thead><tr><th>Paragraph</th>"
        f"<th>It quotes</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
    )


def _paragraph_row(audit: SelectionAudit, u: Unit) -> str:
    left = quotes.count_left(audit, [u])
    links = "<br>".join(
        f"<a href='{e(paragraph_link(u, lk.places[0].record_id))}'>“{short(lk.text)}”</a>"
        for lk in u.lookups
        if lk.places
    )
    return (
        f"<tr id='{e(anchor(u.id))}'><td class='no'>{value(numbered(u))}</td>"
        f"<td class='w'>{links}</td>"
        f"<td class='r{'' if left else ' no'}'>{f'{left:,}' if left else 'None'}</td></tr>"
    )


def _two_texts(units: Iterable[Unit]) -> str:
    """The quotes found in a record that holds two different texts, named right under the table:
    what was sent is not known there."""
    torn, said = set(), {}
    for u in units:
        torn |= {r.line.record_id for p in u.passages for r in p.rows if r.line and r.two_texts}
        for lk in u.lookups:
            if any(p.record_id in torn for p in lk.places):
                said[lk.text] = quotes.cited(lk.text)
    if not said:
        return ""
    these = k.listed(said.values()) if len(said) <= NAMED else f"{len(said)} of these quotes"
    return (
        f"<p class='pl-note'>{these} {'is' if len(said) == 1 else 'are each'} in a record that "
        "holds two different texts. Which one was sent is not known.</p>"
    )


def _around_means(audit: SelectionAudit) -> str:
    """What the count takes in, and what it cannot show."""
    n = len(audit.sources)
    names = "phone file" if n == 1 else f"{number(n)} phone files"
    whole = all(s.fidelity == "full_extraction" for s in audit.sources)
    limit = "." if whole else f", and the {names} may not hold every message."
    one = len(audit.docs) == 1
    return (
        "<p class='pl-note'>Around a quote means in the same conversation, with no pause longer "
        f"than an hour. {'The' if one else 'A'} document may still describe a message it does not "
        f"quote{limit}</p>"
    )


# ---------------------------------------------------------------- the end of Quoted messages


def _exhibits(conn: sqlite3.Connection, audit: SelectionAudit) -> str:
    """What each exhibit leaves out, a link each; many of them in one fold."""
    units = {u.id: u for u in audit.of("exhibit")}
    rows, leaving = [], 0
    for ex in load_exhibits(conn):
        u = units.get(ex.id)
        searched = audit.sources and any(x.source_ids for x in load_excerpts(conn, ex.id))
        if u is None or not searched:
            said = "is not searched yet"
        elif not u.placed:
            looked = [quotes.state(lk) for lk in u.lookups if not lk.skipped]
            said = "is not found in the phone records"
            if not looked:
                said = "holds no message to look for"
            elif any(s != "missing" for s in looked):
                said = "is not tied to one message"
        else:
            left = quotes.count_left(audit, [u])
            leaving += bool(left)
            some = k.count(left, "message") if left else "no message found around it"
            said = f"leaves out {some}"
        rows.append(f"<p><a href='{e(link('/exhibit', id=ex.id))}'>{q(ex.label)} {said}</a></p>")
    if len(rows) <= EXHIBITS:
        return "".join(rows)
    title = f"{len(rows)} exhibits, {leaving or 'none'} of them leaving out messages"
    return k.ending(title, "".join(rows))


def _skipped(audit: SelectionAudit) -> str:
    """The quotes code does not look up, each with its reason."""
    rows = [
        (u, lk) for u in audit.of("document") for lk in u.lookups if quotes.state(lk) == "aside"
    ]
    if not rows:
        return ""
    out = []
    for u, lk in rows:
        why = upper(quotes.why(lk))
        if n := len(lk.hits):
            href = e(paragraph_link(u, lk.hits[0]))
            why += (
                f". <a href='{href}'>{k.count(n, 'message')}</a> {'is' if n == 1 else 'are'} just "
                f"that, and {'it' if n == 1 else 'one of them'} may be the one quoted"
            )
        name = upper(paragraph(u)) if u.title else f"Paragraph {value(numbered(u))}"
        out.append(
            f"<tr><td class='no'>{name}</td><td class='w'>“{short(lk.text)}”</td>"
            f"<td>{why}.</td></tr>"
        )
    return k.ending(
        f"{k.count(len(rows), 'quote')} not looked up",
        "<p>Names, single words and blacked-out text in quotation marks. They are not messages, "
        "so there is nothing to find.</p><table class='pl-list'><thead class='vh'><tr>"
        "<th>Paragraph</th><th>It quotes</th><th>Why</th></tr></thead>"
        f"<tbody>{''.join(out)}</tbody></table>",
        id="sel-skipped",
    )


def _tagged(files: Files, audit: SelectionAudit) -> str:
    """The messages a phone report marks with a tag that no document quotes; all of them while
    the case holds no document."""
    unit = next(iter(audit.of("tags")), None)
    quoted = {p.record_id for u in audit.of("document") for lk in u.lookups for p in lk.places}
    ids = [r for p in (unit.passages if unit else ()) for r in p.picked_ids if r not in quoted]
    if unit is None or not ids:
        return ""
    left, them = quotes.count_left(audit, [unit]), "it" if len(ids) == 1 else "them"
    beside = (
        f"Of the messages sent around {them}, {left:,} {'has' if left == 1 else 'have'} no tag."
        if left
        else f"Every message found around {them} has a tag."
    )
    title = k.count(len(ids), "tagged message")
    if audit.docs:
        title += f" not quoted in {'the' if len(audit.docs) == 1 else 'any'} document"
    return k.ending(
        title,
        f"<p>Whoever made the phone report marked {them} with a tag. "
        f"{beside}</p>" + quotes.each(files, ids, lambda rid: link("/selection/context", id=rid)),
        id=anchor(unit.id),
    )


def _record(
    conn: sqlite3.Connection, files: Files, audit: SelectionAudit, paired: PairedCheck
) -> str:
    out = "".join(_counted(audit, doc, title) for doc, title in audit.docs)
    if audit.sources and any(not lk.skipped for u in audit.of("document") for lk in u.lookups):
        out += para(quotes.searched(searched_sources(conn)))
    out += _tags(audit)
    if audit.sources and any(u.lookups for u in audit.of("document")):
        out += (
            "<p>A quote is tied to a message only when code can tell which one it is: one message, "
            "or the same one in two files, sent at most 2 minutes apart. A message counts as not "
            "quoted when no quote of the document is found in it, so check the quotes that need a "
            "look before relying on a count.</p>"
        )
    out += _limits(conn, files)
    if audit.sources:
        out += larger.record(files, paired)
    return out + "<p>The report prints every exchange. Nothing here changes a verdict.</p>"


def _counted(audit: SelectionAudit, doc: str, title: str) -> str:
    """How many quotes a document holds, how many are tied to a message, and how many of the
    messages it leaves out sit between two it quotes."""
    units = [u for u in audit.of("document") if u.doc == doc]
    name = "The document" if len(audit.docs) == 1 else q(title)
    lks = [lk for u in units for lk in u.lookups]
    if not lks:
        return f"<p>{name} puts no words in quotation marks.</p>"
    said = [
        f"{name} puts {k.count(len(lks), 'set')} of words in quotation marks, in "
        f"{k.count(len(units), 'paragraph')}."
    ]
    if audit.sources:
        placed = sum(1 for lk in lks if lk.places)
        said.append(
            f"{placed} {'matches one message' if placed == 1 else 'match one message each'}, "
            "found by code, no AI (derived)."
            if placed
            else "None is tied to one message; code looked, no AI (derived)."
        )
        t = totals(units, audit.same)
        if t.between:
            said.append(
                f"{t.between} of the {k.count(t.left_out, 'message')} "
                f"{'sits' if t.between == 1 else 'sit'} between two quoted ones."
            )
    if any(u.ocr for u in units):
        said.append("Its words were read by a program (OCR), so a quote may differ from the page.")
    return para(*said)


def _tags(audit: SelectionAudit) -> str:
    n = len(audit.tagged_ids)
    if not n:
        return "<p>No message in the phone files carries a tag.</p>" if audit.sources else ""
    each = [f"{s.tagged:,} in {q(s.file_name)}" for s in audit.sources if s.tagged]
    files = "The phone files mark" if len(audit.sources) > 1 else "The phone file marks"
    where = f", {k.listed(each)}" if len(audit.sources) > 1 else ""
    got = audit.tagged_quoted
    it = "the document" if len(audit.docs) < 2 else "at least one of the documents"
    if not audit.docs:
        said = ""
    elif got == n:
        said = (
            f"{'It is' if n == 1 else 'Both are' if n == 2 else f'All {n:,} are'} quoted in {it}."
        )
    else:
        said = (
            f"{f'{got:,}' if got else 'None'} of them {'is' if got < 2 else 'are'} quoted in {it}."
        )
    return para(f"{files} {k.count(n, 'message')} with a tag{where}.", said)


def _limits(conn: sqlite3.Connection, files: Files) -> str:
    """What the phone files can show, each one's kind and whether its format was tested."""
    every = list(files.all.values())
    if not every:
        return ""
    one, both = len(every) == 1, len(every) == 2
    if all(f.fidelity == "curated_report" for f in every):
        if one:
            said = f"{q(every[0].name)} is a curated report: {CURATED.format(it='it')}."
        else:
            who = "Both files" if both else f"All {len(every)} files"
            said = f"{who} are curated reports: {CURATED.format(it='them')}."
    else:
        said = " ".join(f.coverage for f in every)
    untested = [f for f in every if not f.tested]
    if len(untested) == len(every):
        said += f" {'Its' if one else 'Their'} {UNTESTED}."
    elif untested:
        said += f" For {k.listed(q(f.name) for f in untested)}, the {UNTESTED}."
    asked = needs_request(conn)
    ask = (
        "<a href='/request-letter'>Ask for the full "
        f"{'extraction' if len(asked) == 1 else 'extractions'}</a>"
        if asked
        else ""
    )
    return para(said, ask)
