"""One exhibit (/exhibit) and one of its lines (/exhibit/match): what code found in the phone
records for the words typed in from a government exhibit, and what was sent around them.

Both are plain pages: one sentence with the finding, the messages, and at the end what can be done
and what is kept for the record. ui/talk.py draws the conversations and ui/quotes.py words the
findings, the same way as on Quoted messages (ui/selection_pages.py). The counts are the ones the
report's Selection section prints (core/selection/audit.py).

Correcting, searching again and removing an exhibit go through core/restore/store.py, which writes
the audit log.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cached_property

from core.contracts import ExcerptSplit, Exhibit, ExhibitExcerpt, ExhibitMatch, MatchMethod
from core.report.fmt import e, q, typed, value
from core.report.letter import needs_request
from core.report.restore import found_sentence, same_sentence
from core.restore.fold import differences, has_cyrillic
from core.restore.match import MATCHER_VERSION, WORD_RE, Index, omitted, texts_of
from core.restore.match import around as rest_of
from core.restore.store import (
    MAX_EXHIBIT_CHARS,
    MAX_LABEL_CHARS,
    Tally,
    imported_since,
    load_excerpt,
    load_excerpts,
    load_exhibit,
    load_match,
    load_matches,
    searched_sources,
    stale_reason,
    tally,
)
from core.review.status import claim_states
from core.selection.audit import SelectionAudit, Unit, reworded, selection_audit
from core.selection.picks import Lookup, Place, exhibit_lookups, one_message
from ui import parts as k
from ui import quotes
from ui.around import marked, para, pauses, related
from ui.pages import Page, link, name_form
from ui.talk import (
    Files,
    Msg,
    Shown,
    Spans,
    Talk,
    View,
    account,
    around,
    browser_title,
    card,
    drawn,
    joined,
    number,
    observed,
    short,
    stored,
    untimed,
    upper,
    when,
)

CHECK = "Mabillon compared the words only. Check the sender and the time against the exhibit."
LEFT = "<b>Left out</b>"
ASIDE = "only a name, a time or one word beside them"  # a line that is no message
SHORT_TEXT = 200  # typed text up to this long reads as a sentence: “…” and “…”


# ---------------------------------------------------------------- one exhibit, read once


@dataclass(frozen=True)
class Quoted:
    """One message typed in from the exhibit, a line of it, and what code found for it now."""

    excerpt: ExhibitExcerpt
    lookup: Lookup
    matches: Mapping[str, ExhibitMatch]  # message id -> the match stored for it

    @property
    def seq(self) -> int:
        return self.excerpt.seq

    @cached_property
    def hits(self) -> frozenset[str]:
        return frozenset(self.lookup.hits)

    @property
    def state(self) -> quotes.State:
        return quotes.state(self.lookup)

    @cached_property
    def as_typed(self) -> Lookup:
        """Its lookup, with the line as it was typed in: a name or a time printed above a message
        ends with its line, and the lookup keeps the words without line breaks."""
        return replace(self.lookup, text=self.excerpt.text)

    @cached_property
    def beside(self) -> list[str]:
        """What the exhibit prints beside the words found: a name, a time."""
        return next(filter(None, (_beside(self, m) for m in self.matches.values())), [])

    def spans(self, m: Msg) -> Spans:
        """The words of the line in one of the messages they were found in."""
        for p in self.lookup.places:
            if p.record_id == m.id:
                return p.spans
        if m.id in self.matches:
            return self.matches[m.id].spans
        return quotes.apart(self.as_typed, m.line.body, "exhibit")[1]

    def page(self, record_id: str) -> str:
        """The page of this line in one of its messages; the message's own page when the last
        search stored no match for it (its words are in it with other marks or symbols, or it is
        past the most a search keeps)."""
        m = self.matches.get(record_id)
        return link("/exhibit/match", id=m.id) if m else link("/selection/context", id=record_id)


def _audited(conn: sqlite3.Connection, ex: Exhibit) -> SelectionAudit:
    """The case's selection audit. core/selection/audit.py raises where a quoted message has a
    date at the very edge of the calendar, which some tools write for no date: then only where
    the exhibit's words are, and nothing of what was sent around them."""
    try:
        return selection_audit(conn)
    except OverflowError:
        lookups = tuple(exhibit_lookups(conn, ex.id, Index.from_db(conn)))
        return SelectionAudit((Unit("exhibit", ex.id, ex.label, lookups=lookups),), (), "")


class _Read:
    """An exhibit and what its two pages tell of it."""

    def __init__(self, conn: sqlite3.Connection, ex: Exhibit) -> None:
        self.conn, self.ex, self.files = conn, ex, Files(conn)
        self.noun = "line" if ex.split is ExcerptSplit.LINE else "message"
        self.audit = _audited(conn, ex)
        self.unit = next((u for u in self.audit.of("exhibit") if u.id == ex.id), None)
        looked = {lk.seq: lk for lk in self.unit.lookups} if self.unit else {}
        self.lines = [
            Quoted(x, looked[x.seq], {m.record_id: m for m in load_matches(conn, x.id)})
            for x in load_excerpts(conn, ex.id)
            if x.seq in looked
        ]
        self.counted = [x for x in self.lines if x.state != "aside"]
        self.placed = [x for x in self.counted if x.state == "placed"]
        self.passages = quotes.shown(self.unit.passages) if self.unit else []

    @cached_property
    def tally(self) -> Tally:
        """What the last search stored, as the report and the request letter count it."""
        return tally(self.conn, self.ex.id)

    def unsure(self, x: Quoted) -> bool:
        """Words of the line were found, and the exhibit prints more beside them than a time and a
        name of the case: they may be part of the message (Tally.unsure)."""
        return x.excerpt.id in self.tally.unsure and bool(x.beside)

    @property
    def left_out(self) -> int:
        """Messages sent around the ones found and not typed in, as the report counts them."""
        return quotes.count_left(self.audit, [self.unit]) if self.unit else 0

    def name(self, x: Quoted) -> str:
        return f"{self.noun.capitalize()} {x.seq}"

    def in_part(self, x: Quoted, m: Msg) -> bool:
        """The message holds more words than the line."""
        body, spans = m.line.body, x.spans(m)
        if not spans:
            return False
        rest = (*rest_of(body, spans), *omitted(body, spans))
        return any(WORD_RE.search(t) for t in rest)

    def shown(self, msgs: Iterable[Msg], only: Quoted | None = None) -> Shown:
        """The notes and the marked words of these messages: every line's, each note a link to
        that line's own page; or (only) one line's words, on its page."""
        notes: dict[str, str] = {}
        marks: dict[str, Spans] = {}
        left = {rid for p in self.passages for rid in p.left_out_ids}
        for m in msgs:
            here = [x for x in self.counted if m.id in x.hits]
            # words from a line that is not counted are in it, so it is not called left out
            here = here or [x for x in self.lines if m.id in x.hits]
            if here:
                notes[m.id] = "<br>".join(self._note(x, m, only is None) for x in here)
            elif m.id in left:
                notes[m.id] = LEFT
            if only is not None:
                here = [only] if m.id in only.hits or m.id in only.matches else []
            marks[m.id] = joined(s for x in here for s in x.spans(m))
        return Shown(notes, marks)

    def _note(self, x: Quoted, m: Msg, linked: bool) -> str:
        if x.state == "placed":
            words = self.name(x) + (", in part" if linked and self.in_part(x, m) else "")
        elif x.state == "close" and len(x.hits) == 1:
            words = f"{self.name(x)}, close"
        else:
            words = f"Perhaps {self.name(x).lower()}"
        if linked and m.id in x.matches:
            return f"<a href='{e(x.page(m.id))}'>{words}</a>"
        return words


# ---------------------------------------------------------------- one exhibit


def exhibit_page(
    conn: sqlite3.Connection, page: Page, ex_id: str, typed_in: Mapping[str, str] | None = None
) -> str | None:
    """typed_in: a correction that was refused, to show as it was typed."""
    ex = load_exhibit(conn, ex_id)
    if ex is None:
        return None
    r = _Read(conn, ex)
    views = quotes.views(r.files, r.passages, split=True) if r.tally.searched else []
    msgs = drawn(views) or r.files.messages([_place(x).record_id for x in r.placed])
    body = (
        "<div class='pl pg-exhibit'><p class='pl-back'><a href='/exhibits'>Exhibits</a></p>"
        f"<h1>{q(ex.label)}</h1>"
        + (_found(r, page, views, msgs) if r.tally.searched else _unsearched(r, page))
        + k.closing(
            _cited_in(r),
            _ask(r),
            _change(r, page, typed_in),
            k.ending("For the record", _record(r, msgs)),
        )
        + "</div>"
    )
    return page.wrap(browser_title(ex.label, "One exhibit"), body)


def _unsearched(r: _Read, page: Page) -> str:
    """An exhibit typed in while the case held no message: what is missing, and its text."""
    if searched_sources(r.conn):
        why = "No message was in the case when this exhibit was last searched."
        again = _again("Phone messages have been added since.", r, page)
    else:
        why = (
            "The case holds no phone messages. Import a phone report, then search again: "
            "<a href='/setup'>Set up and run</a>."
        )
        again = ""
    return k.plain("Not searched yet.", why) + again


def _found(r: _Read, page: Page, views: Sequence[View], msgs: Sequence[Msg]) -> str:
    """The finding, the lines to look at by hand, then the messages."""
    together = one_message((x.seq, x.lookup.places) for x in r.placed)
    say = " ".join((found_words(r), *(same_sentence(seqs, r.noun) for seqs in together)))
    if r.passages:
        say += f" {quotes.left_out(r.files, r.passages, r.left_out, quotes.EXHIBIT)}"
    elif msgs:  # _audited()
        say += " A date among these messages cannot be read, so what was sent around them is not"
        say += " counted."
    seen = {m.id for m in msgs}
    rows = [
        (r.name(x), short(x.excerpt.text), what)
        for x in r.counted
        if (what := _to_check(r, x, seen))
    ]
    missing = any(x.state == "missing" for x in r.counted)
    return (
        k.plain(say, _aside(r))
        + _stale(r, page)
        + quotes.look(rows, r.noun, (r.noun.capitalize(), "As typed in", "What to check"))
        + (f"<p class='pl-note'>{quotes.NEVER}</p>" if missing else "")
        + (_messages(r, views, msgs) + f"<p class='pl-note'>{CHECK}</p>" if msgs else "")
    )


def _messages(r: _Read, views: Sequence[View], msgs: Sequence[Msg]) -> str:
    if views:
        return card(views, r.shown(msgs))
    lines = {_place(x).record_id: x for x in r.placed}
    return quotes.each(r.files, list(lines), lambda rid: lines[rid].page(rid))


def found_words(r: _Read) -> str:
    """How many of the lines typed in are in the phone records, for none, one and many."""
    n, got, noun = len(r.counted), len(r.placed), r.noun
    if not n:
        every = f"Every {noun} typed in" if len(r.lines) > 1 else f"The one {noun} typed in"
        return f"{every} is {ASIDE}, so there is no message to find."
    if not got:
        return _none_placed(r)
    if got < n:
        return f"{got} of its {n} {noun}s {'is' if got == 1 else 'are'} in the phone records."
    who = f"Its one {noun}" if n == 1 else f"Both {noun}s" if n == 2 else f"All {n} {noun}s"
    part = sum(r.in_part(x, _first(r, x)) for x in r.placed)
    spelled = sum(p.method is MatchMethod.TRANSLITERATION for p in map(_place, r.placed))
    if not part and not spelled:
        if any(map(r.unsure, r.placed)):  # said of each line that needs a look
            return f"{who} {'is' if n == 1 else 'are'} in the phone records."
        return f"{who} {'matches' if n == 1 else 'match'} the phone records word for word."
    if n == 1:
        how = "is part of a longer message" if part else "is"
        return f"{who} {how} in the phone records{', in other letters' if spelled else ''}."
    but = []
    if part:
        one = part == 1
        but.append(
            f"{number(part)} {'quotes' if one else 'quote'} only part of "
            f"{'its message' if one else 'their messages'}"
        )
    if spelled:
        but.append(f"{number(spelled)} {'is' if spelled == 1 else 'are'} in other letters")
    return f"{who} are in the phone records. {upper(k.listed(but))}."


def _place(x: Quoted) -> Place:
    return x.lookup.places[0]


def _first(r: _Read, x: Quoted) -> Msg:
    return r.files.messages([_place(x).record_id])[0]


def _none_placed(r: _Read) -> str:
    n, states = len(r.counted), {x.state for x in r.counted}
    if n == 1:
        lk = r.counted[0].lookup
        hits = len(lk.hits)
        if not hits:
            return f"Its one {r.noun} was not found in the phone records."
        only = "" if lk.found else f" only with {k.listed((w for _, w in quotes.kinds(lk)), 'or')}"
        if hits == 1:
            return f"Its one {r.noun} is in the phone records{only}."
        return (
            f"Its one {r.noun} is in {hits:,} messages{only}, so Mabillon cannot tell which one it "
            "means."
        )
    none = f"Neither {r.noun}" if n == 2 else f"None of its {n} {r.noun}s"
    if states == {"missing"}:
        return f"{none} was found in the phone records."
    return f"{none} is tied to one message in the phone records."


def _aside(r: _Read) -> str:
    """The lines not counted, by their numbers."""
    aside = [str(x.seq) for x in r.lines if x.state == "aside"]
    if not aside or not r.counted:
        return ""
    if len(aside) == 1:
        return f"{upper(r.noun)} {aside[0]} is {ASIDE}, so it is not counted."
    return f"{upper(r.noun)}s {k.listed(aside)} are each {ASIDE}, so they are not counted."


def _to_check(r: _Read, x: Quoted, seen: set[str]) -> str:
    """What to look at by hand for a line; "" for one placed on a message with nothing beside it
    that may be part of the message."""
    beside = quotes.not_compared(x.beside, "beside") if r.unsure(x) else ""
    if x.state == "placed":
        return beside
    if x.state == "missing":
        return "Not found. Check the typing first."
    first = next((i for i in x.lookup.hits if i in x.matches), "")
    if len(x.hits) == 1:
        first = "" if x.lookup.hits[0] in seen else x.lookup.hits[0]
    said = quotes.to_check(r.files, x.as_typed, "exhibit", e(x.page(first)) if first else "")
    return said if x.lookup.before or not beside else f"{said} {beside}"


# ---------------------------------------------------------------- what can be done with it


def _search(r: _Read, page: Page) -> str:
    return page.form(
        "/exhibit/rematch",
        f"<input type='hidden' name='id' value='{e(r.ex.id)}'>"
        "<button type='submit'>Search again</button>",
        cls="exh-go",
        back=link("/exhibit", id=r.ex.id),
    )


def _stale(r: _Read, page: Page) -> str:
    """Why the exhibit should be searched again, with the button; "" when what is stored for it
    is current. The page itself counts what the files hold now."""
    if not stale_reason(r.conn, r.ex.id):
        return ""
    then = {s for x in r.lines for s in x.excerpt.source_ids}
    later = imported_since(r.conn, r.ex.id)
    new = [q(s[1]) for s in searched_sources(r.conn) if s[0] not in then or s[0] in later]
    if any(x.excerpt.matcher_version != MATCHER_VERSION for x in r.lines):
        since = "by an older version of Mabillon"
    elif new:
        files = k.listed(new) if len(new) < 5 else f"{len(new)} phone files"
        since = f"before {files} {'was' if len(new) == 1 else 'were'} added"
    else:
        since = "before a phone file was removed"
    return _again(
        f"This exhibit was last searched {since}. The report gives no count for it until you "
        "search again.",
        r,
        page,
    )


def _again(why: str, r: _Read, page: Page) -> str:
    """A notice that the last search is not up to date, with the button that searches again."""
    return f"<div class='exh-old'>{k.note(f'<p>{why}</p>{_search(r, page)}', 'you')}</div>"


def _cited_in(r: _Read) -> str:
    """The paragraph the exhibit was typed in for, and the claims taken from it."""
    parts = r.conn.execute(
        "SELECT p.id, p.label, p.para_no, g.title FROM govdoc_paragraphs p"
        " JOIN govdocs g ON g.id = p.govdoc_id JOIN govdoc_paragraphs c"
        " ON c.govdoc_id = p.govdoc_id AND c.para_no = p.para_no WHERE c.id = ?",
        (r.ex.paragraph_id,),
    ).fetchall()
    if not parts:
        return ""
    _, label, number_, title = parts[0]
    ids = {p[0] for p in parts}  # a paragraph across a page break is stored once a page
    of = f" of {q(title)}" if len(r.audit.docs) > 1 else ""
    claims = [
        f"<a href='{e(link('/claim', id=st.claim.id))}'>{e(st.name)}</a>"
        for st in claim_states(r.conn)
        if st.claim.paragraph_id in ids
    ]
    for_ = f", for claim{'' if len(claims) == 1 else 's'} {', '.join(claims)}" if claims else ""
    return f"<p><span>Cited in paragraph {value(label or f'#{number_}')}{of}{for_}</span></p>"


def _ask(r: _Read) -> str:
    """The way to the request letter, when words were not found, or only with other symbols or
    numbers, which the letter counts as not located too, and a file may hold less than the phone
    did."""
    files = needs_request(r.conn)
    not_located = (
        x.state == "missing" or x.state == "close" and not x.lookup.loose for x in r.counted
    )
    if not files or not any(not_located):
        return ""
    full = "full extraction" if len(files) == 1 else "full extractions"
    return f"<p><a href='/request-letter'>Ask for the {full}</a></p>"


def _change(r: _Read, page: Page, typed_in: Mapping[str, str] | None) -> str:
    """Correct, search again or remove, in one fold: open when a correction came back."""
    n = len(r.lines) or 1
    what = f"the one {r.noun}" if n == 1 else f"both {r.noun}s" if n == 2 else f"all {n} {r.noun}s"
    body = (
        name_form(page, link("/exhibit", id=r.ex.id))
        + _correct(r, page, typed_in)
        + f"<div class='exh-do'>{_search(r, page)}<p>Looks for {what} in the files imported now."
        "</p></div><div class='exh-do'>"
        + page.form(
            "/exhibit/remove",
            f"<input type='hidden' name='id' value='{e(r.ex.id)}'>"
            "<button type='submit'>Remove this exhibit</button>",
            cls="exh-go",
            back="/exhibits",
        )
        + "<p>Takes it out of the report too. The audit log keeps its name and hash, not its "
        "text.</p></div>"
    )
    fold = k.ending("Correct, search again or remove", body, id="exh-change")
    return fold.replace("<details ", "<details open ", 1) if typed_in else fold


def _correct(r: _Read, page: Page, typed_in: Mapping[str, str] | None) -> str:
    """The form that puts right what was typed in, folded under its own words."""
    now = typed_in or {"label": r.ex.label, "text": r.ex.text}
    why = ""
    if typed_in and page.flash and page.flash[1]:
        said = k.refused(f"Not saved: {e(page.flash[0].removeprefix('Not recorded: '))}")
        why = f"<div class='exh-why'>{said}</div>"
    how = (
        "One message on each line."
        if r.ex.split is ExcerptSplit.LINE
        else "An empty line between one message and the next."
    )
    form = page.form(
        "/exhibit/correct",
        f"<input type='hidden' name='id' value='{e(r.ex.id)}'>"
        + why
        + k.field(
            "exh-label",
            "Name of the exhibit",
            f"<input type='text' class='wide' id='exh-label' name='label' required "
            f"maxlength='{MAX_LABEL_CHARS}' value='{e(now['label'])}'>",
        )
        + k.field(
            "exh-text",
            "Messages",
            f"<textarea id='exh-text' name='text' rows='8' required "
            f"maxlength='{MAX_EXHIBIT_CHARS}'>\n{e(now['text'])}</textarea>",
            help=f"{how} Leave out names and times.",
        )
        + "<button type='submit' class='primary'>Save and search again</button>",
        cls="exh-form",
        back=link("/exhibit", id=r.ex.id),
    )
    return (
        f"<details class='exh-fix'{' open' if typed_in else ''}><summary><span>Correct the text"
        "</span> fixes a typing mistake or adds a missing line. Mabillon searches again when you "
        f"save.</summary>{form}</details>"
    )


# ---------------------------------------------------------------- what is kept for the record


def _record(r: _Read, msgs: Sequence[Msg]) -> str:
    """What was typed in and by whom, how it was looked up, and every value the files hold for
    the messages drawn."""
    out = _typed_in(r)
    if not r.tally.searched:
        return out
    sources = searched_sources(r.conn)
    out += _looked_up(r, sources, MATCHER_VERSION)
    if any(x.state == "missing" for x in r.counted):
        out += quotes.coverage(r.files, sources, {m.line.source_id for m in msgs})
    out += _not_alike(r) + quotes.copies(r.files, r.unit)
    counts_apart = r.tally.found != len(r.placed) or r.tally.quoted != len(r.counted)
    if counts_apart and not stale_reason(r.conn, r.ex.id):  # else the report gives no count
        other = len(reworded(r.conn, r.ex.id))
        out += (
            "<p>The report's Context Restore section counts what the last search stored: "
            f"{found_sentence(r.tally, r.ex.split, other)}</p>"
        )
    out += "<p>Nothing here changes a verdict.</p>"
    # and a message that is not drawn, which one line may be with other marks or symbols
    drawn_ = {m.id for m in msgs}
    close = [x.lookup.hits[0] for x in r.counted if x.state == "close" and len(x.hits) == 1]
    msgs = [*msgs, *r.files.messages([i for i in dict.fromkeys(close) if i not in drawn_])]
    return out + (observed(r.files, msgs) + stored(r.files, msgs) if msgs else "")


def _typed_in(r: _Read) -> str:
    ex = r.ex
    texts = [x.excerpt.text for x in r.lines]
    if texts and len(texts) < 4 and len(ex.text) <= SHORT_TEXT and "\n" not in "".join(texts):
        said = f"<p>As typed in: {k.listed(quotes.cited(t) for t in texts)}.</p>"
    else:
        said = f"<p>As typed in:</p><blockquote class='pl-doc'>{q(ex.text)}</blockquote>"
    each = "one message on each line" if r.noun == "line" else "an empty line between messages"
    return (
        f"{said}<p>Typed in by {typed(ex.added_by.removeprefix('expert:'))}, "
        f"{e(k.clock(ex.added_at_utc))} ({e(k.utc(ex.added_at_utc))}), {each}. SHA-256 of the "
        f"text <span class='mono'>{e(ex.sha256)}</span></p>"
    )


def _looked_up(r: _Read, sources: Sequence[tuple], version: str) -> str:
    """How the words were looked for, and in which files (searched_sources())."""
    found = "found" if any(x.hits for x in r.counted) else "looked up"
    return para(
        f"The exhibit's words were {found} by code, no AI (derived, matcher {e(version)}).",
        quotes.searched(sources),
    )


def _not_alike(r: _Read) -> str:
    """How lines differ from the messages they are placed on, and what they print besides."""
    out = []
    for x in r.placed:
        said = _differs(x, _first(r, x))
        out += [f"{r.name(x)}: {said}"] if said else []
    if not out:
        return ""
    return (
        "<p>A match may differ in letter case, spacing, line breaks, quote marks, dashes and "
        "Cyrillic or Latin letters, and in the marks before and after the words. "
        f"{' '.join(out)}</p>"
    )


def _differs(x: Quoted, m: Msg) -> str:
    """How one line and its message differ, in sentences: "letter case differs.", what the exhibit
    prints beside the words, and what it leaves out from the middle of them."""
    match = x.matches.get(m.id)
    if match is None:
        return ""
    out = []
    if names := _apart(x, match, m.line.body):
        out.append(f"{k.listed(names)} {'differs' if len(names) == 1 else 'differ'}.")
    if beside := _beside(x, match):
        were = "was" if len(beside) == 1 else "were"
        out.append(f"{k.listed(map(quotes.cited, beside))} {were} not compared.")
    if gaps := [g.strip() for g in omitted(m.line.body, match.spans) if g.strip()]:
        are = "is" if len(gaps) == 1 else "are"
        out.append(f"{k.listed(map(quotes.cited, gaps))} {are} left out from the middle.")
    return " ".join(out)


def _apart(x: Quoted, m: ExhibitMatch, body: str) -> list[str]:
    """What differs between the words of a line and those of its message."""
    if m.method is MatchMethod.EXACT:
        return []
    pairs = zip(m.excerpt_spans, m.spans, strict=True)
    return list(
        dict.fromkeys(
            name
            for (a, b), (c, d) in pairs
            for name in differences(x.excerpt.text[a:b], body[c:d], m.method.value)
        )
    )


def _beside(x: Quoted, m: ExhibitMatch) -> list[str]:
    """What the exhibit prints before and after the words compared: a name, a time."""
    typed_ = x.excerpt.text
    ends = typed_[: m.excerpt_spans[0][0]], typed_[m.excerpt_spans[-1][1] :]
    return [quotes.bare(t) for t in ends if WORD_RE.search(t)]


# ---------------------------------------------------------------- one line of an exhibit


def match_page(conn: sqlite3.Connection, page: Page, match_id: str) -> str | None:
    m = load_match(conn, match_id)
    excerpt = load_excerpt(conn, m.excerpt_id) if m else None
    ex = load_exhibit(conn, excerpt.exhibit_id) if excerpt else None
    if m is None or excerpt is None or ex is None:
        return None
    r = _Read(conn, ex)
    x = next(x for x in r.lines if x.seq == excerpt.seq)
    talk = r.files.talk(m.record_id)
    (msg,) = r.files.messages([m.record_id])
    # with the exhibit's other lines sent close together with this one
    lo, hi = talk.together(talk.pos[msg.id])
    placed = (talk.pos.get(p.record_id, -1) for y in r.placed for p in y.lookup.places)
    view = around(talk, {talk.pos[msg.id], *(i for i in placed if lo <= i <= hi)})
    msgs = drawn([view])
    a, b = m.excerpt_spans[0][0], m.excerpt_spans[-1][1]
    words = " ".join(excerpt.text[a:b].split())
    body = (
        f"<div class='pl pg-match'><p class='pl-back'><a href='{e(link('/exhibit', id=ex.id))}'>"
        f"{q(ex.label)}</a></p><h1>“{short(words)}”</h1>"
        + k.plain(_said(r, x, m, talk, msg), _printed_beside(r, x, m))
        + card([view], r.shown(msgs, x))
        + f"<p class='pl-note'>{CHECK}</p>"
        + k.closing(
            _next(r, x),
            _places(r, x, msg),
            k.ending("For the record", _match_record(r, x, m, view, msgs, words)),
        )
        + "</div>"
    )
    return page.wrap(browser_title(f"{words}, in its conversation", "One line of an exhibit"), body)


def _said(r: _Read, x: Quoted, m: ExhibitMatch, talk: Talk, msg: Msg) -> str:
    """Which line this is, and who sent the same words and when."""
    body, at = msg.line.body, when(r.files, msg)
    out = [f"{r.name(x)} of {len(r.lines)}."]
    before, after = rest_of(body, m.spans)
    gaps = [g for g in omitted(body, m.spans) if WORD_RE.search(g)]
    ends = [bool(WORD_RE.search(t)) for t in (before, after)]
    letters = ""
    if m.method is MatchMethod.TRANSLITERATION:
        cyrillic = has_cyrillic("".join(body[c:d] for c, d in m.spans))
        letters = f"in {'Cyrillic' if cyrillic else 'Latin'} letters"
    two = len(texts_of(body)) > 1
    if two:  # what was sent is not known, so nobody "sent the same words"
        out.append(
            f"The record of a message {_passive(talk, msg)}{at} holds two different texts, and "
            "which one was sent is not known."
        )
    if any(ends) or gaps:
        which = "some of the" if gaps or all(ends) else "the last" if ends[0] else "the first"
        whose = "one of them" if two else f"a message {_passive(talk, msg)}{at}"
        out.append(f"These are only {which} words of {whose}.")
        if gaps:
            left = k.listed(quotes.cited(g.strip(quotes.EDGES)) for g in gaps)
            out.append(f"The exhibit leaves out {left} from it.")
        if letters:
            out.append(f"The phone has them {letters}.")
    else:
        case = "apart from letter case" if "letter case" in _apart(x, m, body) else ""
        how = " and ".join(filter(None, (letters, case)))
        if two:
            out.append(f"One of them is the same words{f', {how}' if how else ''}.")
        else:
            said = _active(talk, msg, f"the same words, {how}," if how else "the same words")
            out.append(f"{said if at else said.rstrip(',')}{at}.")
    if msg.line.direction not in ("incoming", "outgoing"):
        out.append("Which way it went is not known.")
    if msg.at is None:
        out.append(untimed(msg))
    out.append(_doubt(x, msg))
    return " ".join(filter(None, out))


def _doubt(x: Quoted, msg: Msg) -> str:
    """Why this message may not be the one the line means; "" when the line is placed on it."""
    if x.state == "aside":
        return f"The words typed in are {ASIDE}, so they are not counted."
    if msg.id not in x.hits:  # stored by an older search
        return (
            "The last search found the words here. A search now would not, so search the exhibit "
            "again."
        )
    if x.state == "placed":
        return ""
    if (n := len(x.hits)) == 1:
        return quotes.apart(x.as_typed, msg.line.body, "exhibit")[0]
    return (
        f"The words are in {n:,} messages. See the other{'' if n == 2 else 's'}, then judge which "
        "one the exhibit means."
    )


def _active(talk: Talk, msg: Msg, what: str) -> str:
    """ "This phone sent the same words", "5551234 sent this phone the same words"."""
    who = account(msg.line, msg.app)
    if msg.sent:
        return f"This phone sent {what}"
    if msg.line.direction == "incoming":
        if not who:
            return f"This phone received {what}"
        return f"{who} sent {f'this phone {what}' if talk.other else f'a group {what}'}"
    return f"{who} sent {what}" if who else f"A message holds {what}"


def _passive(talk: Talk, msg: Msg) -> str:
    """ "sent from this phone", "5551234 sent this phone"."""
    who = account(msg.line, msg.app)
    if msg.sent:
        return "sent from this phone"
    if msg.line.direction == "incoming" and not who:
        return "this phone received"
    if msg.line.direction == "incoming":
        return f"{who} sent {'this phone' if talk.other else 'a group'}"
    return f"{who} sent" if who else "in the file"


def _printed_beside(r: _Read, x: Quoted, m: ExhibitMatch) -> str:
    """The name or time the exhibit prints with the words, which code does not compare."""
    beside = _beside(x, m)
    if not beside:
        return ""
    if r.unsure(x):
        return quotes.not_compared(beside, "beside")
    return (
        f"The {r.noun} also has {k.listed(f'“{short(t)}”' for t in beside)} beside these words, "
        "which Mabillon did not compare."
    )


def _next(r: _Read, x: Quoted) -> str:
    """The way to the exhibit's next line; from the last one, back to the one before it."""
    ways = [y for y in r.counted if y.matches]
    later = next((y for y in ways if y.seq > x.seq), None)
    y = later or next((y for y in reversed(ways) if y.seq < x.seq), None)
    if y is None:
        return ""
    m = next(iter(y.matches.values()))
    words = short(y.excerpt.text[m.excerpt_spans[0][0] : m.excerpt_spans[-1][1]], 60)
    return (
        f"<p><span>{'Next' if later else 'Before'}: <a href='{e(link('/exhibit/match', id=m.id))}'>"
        f"{r.noun} {y.seq}, “{words}”</a></span></p>"
    )


def _places(r: _Read, x: Quoted, msg: Msg) -> str:
    """Every message a line may mean, when code cannot tell which."""
    if x.state == "placed" or len(x.hits) < 2:
        return ""
    title = f"All {len(x.hits):,} messages with these words" if len(x.hits) > 2 else "Both messages"
    return k.ending(title, quotes.each(r.files, x.lookup.hits, x.page, msg.id), id="exh-each")


def _match_record(
    r: _Read, x: Quoted, m: ExhibitMatch, view: View, msgs: Sequence[Msg], words: str
) -> str:
    talk = view.talk
    (msg,) = r.files.messages([m.record_id])
    whole = " ".join(x.excerpt.text.split())
    out = f"<p>As typed in: {quotes.cited(whole)}.</p>" if q(whole) != short(words) else ""
    out += _looked_up(r, searched_sources(r.conn), x.excerpt.matcher_version)
    if m.method is MatchMethod.EXACT and not r.in_part(x, msg):
        out += "<p>The words match the message character for character.</p>"
    elif said := _differs(x, msg):
        out += f"<p>{upper(said)}</p>"
    a, b = talk.together(talk.pos[m.record_id])
    run = talk.ids[a : b + 1]
    lo, hi = view.runs[0][0], view.runs[-1][1]
    times = [t for t in (talk.times[i] for i in range(lo, hi + 1)) if t]
    return (
        out
        + para(marked(r.files, run, r.audit.marks(), (m.record_id,), r.ex.id))
        + para(pauses(talk, a, b))
        + related(talk, *((times[0], times[-1]) if times else (None, None)))
        + observed(r.files, msgs)
        + stored(r.files, msgs, view.calls)
    )
