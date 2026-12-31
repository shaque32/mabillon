"""What code found for quoted words, a line typed from an exhibit or a quote in the government's
document, in the words the four plain pages share (ui/restore_pages.py, ui/selection_pages.py,
ui/context_pages.py): placed on one message, close to one, in several, not found, or not looked
up; and what was sent around a quote and is left out.

The findings themselves come from core/selection/picks.py (Lookup) and core/selection/audit.py
(Passage), which the report's Selection section prints too, so the numbers agree.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from core.report.fmt import e, q
from core.report.selection import totals
from core.restore.fold import fold
from core.restore.match import WORD_RE, core_groups
from core.restore.store import FIDELITY_WORDS
from core.selection.audit import Mark, Passage, SelectionAudit, Unit, label_unsure
from core.selection.picks import Lookup
from ui import parts as k
from ui.around import marked, para, paragraph_link
from ui.records import CHUNK
from ui.talk import (
    Files,
    Spans,
    View,
    around,
    bounds,
    clock,
    day,
    number,
    sender,
    short,
    stored,
    upper,
    words,
)

State = Literal["placed", "close", "part", "several", "missing", "aside"]
NEVER = "Not found does not show that a message was never sent."
EDGES = " \t\r\n:;,.\"'“”„«»‘’"  # marks around words, left off when a sentence cites them
ROWS = 8  # quotes that need a look in view; more than two past these fold
EACH = 100  # messages with the same words listed on one page
MARKS = {
    ",": "a comma",
    ".": "a period",
    "...": "three dots",
    "?": "a question mark",
    "!": "an exclamation mark",
    ";": "a semicolon",
    ":": "a colon",
    "-": "a dash",
    "/": "a slash",
    "'": "an apostrophe",
}


def state(lk: Lookup) -> State:
    """placed: on one message (or its copies on two phones). close: the same words, with other
    punctuation or with other symbols or numbers. part: only the words after a colon or dash.
    several: in more messages than one. aside: not looked up, or not counted as a message."""
    if lk.places:
        return "placed"
    if lk.skipped:
        return "aside"
    if lk.part or (lk.cut_part and not lk.found):
        return "part"
    return "several" if lk.found else "close" if lk.loose or lk.near else "missing"


_WHY = {
    "a name in the case, not a quoted message": "a name in the case",
    "a single word, too short to place a message": "a single word",
    "no letters or digits to look up": "no letters or digits",
}


def why(lk: Lookup) -> str:
    """Why words were not looked up, as HTML, for the end of a sentence."""
    return _WHY.get(lk.skipped or "", e(lk.skipped or ""))


def missing(unit: Unit) -> bool:
    """A quote of the paragraph was looked for and is in no message."""
    return any(state(lk) == "missing" for lk in unit.lookups)


# ---------------------------------------------------------------- words that need a look


def _compared(typed: str, body: str) -> tuple[list[tuple[str, str]], Spans]:
    """The marks between words that differ, (typed, in the message), where a message holds the
    typed words in a run; and where they stand in the message."""
    there = fold(body)
    words = list(WORD_RE.finditer(there.text))
    for group in core_groups(typed):
        here = fold(typed[slice(*group[0])]).text
        mine = list(WORD_RE.finditer(here))
        n = len(mine)
        for i in range(len(words) - n + 1):
            run = words[i : i + n]
            if n and [m.group() for m in run] == [m.group() for m in mine]:
                pairs = [
                    (
                        here[mine[j].end() : mine[j + 1].start()].strip(),
                        there.text[run[j].end() : run[j + 1].start()].strip(),
                    )
                    for j in range(n - 1)
                ]
                span = there.span(run[0].start(), run[-1].end())
                return [p for p in pairs if p[0] != p[1]], (span,)
    return [], ()


def kinds(lk: Lookup) -> list[tuple[int, str]]:
    """How many messages hold a quote's words otherwise than it prints them, and what differs.
    Another symbol or number ("$500", "€500") is never called other punctuation."""
    each = ((lk.loose, "other punctuation"), (lk.near, "other symbols or numbers"))
    return [(n, what) for n, what in each if n]


def otherwise(lk: Lookup) -> str:
    """ ", 2 with other punctuation and 1 with other symbols or numbers", to follow a count of the
    messages that hold a quote's words; "" when all of them hold it as printed."""
    each = [f"{'all' if n == len(lk.hits) else f'{n:,}'} with {what}" for n, what in kinds(lk)]
    return f", {k.listed(each)}" if each else ""


def cut_short(lk: Lookup) -> str:
    """After a count of the messages that hold only a quote's words after a colon or dash: how
    many of them hold them with another number or symbol."""
    n, only = lk.cut_part, len(lk.hits) - lk.loose - lk.near
    each = "" if only == 1 else "all " if n == only else f"{n:,} "
    return f", {each}with other symbols or numbers" if n else ""


def apart(lk: Lookup, body: str, where: str) -> tuple[str, Spans]:
    """How a message with the same words as a quote differs from it, as HTML, and the words'
    place in the message. where: what the words are typed from, "exhibit" or "document"."""
    pairs, spans = _compared(lk.text, body)
    if len(pairs) == 1 and all(m in MARKS or not m for m in pairs[0]) and not lk.near:
        mine, phone = pairs[0]
        if mine and phone:
            return f"The phone has {MARKS[phone]} where the {where} has {MARKS[mine]}.", spans
        if phone:
            return f"The phone has {MARKS[phone]} where the {where} has none.", spans
        return f"The {where} has {MARKS[mine]} where the phone has none.", spans
    if spans and not pairs and not lk.near:  # a quotation mark that never closes
        said = "The marks before or after these words differ. The phone has"
        return f"{said} “{short(body)}”.", spans
    what = k.listed([what for _, what in kinds(lk)], "or") or "other punctuation"
    return f"The phone has {what}: “{short(body)}”.", spans


def to_check(files: Files, lk: Lookup, where: str, href: str = "") -> str:
    """What to look at by hand for words found but not placed, as HTML. href: a page that shows
    the message, or lists them."""
    n = len(lk.hits)
    part = state(lk) == "part"
    if n == 1 and not part:
        said, _ = apart(lk, files.messages(lk.hits)[0].line.body, where)
        return (f"<a href='{href}'>{said}</a>" if href else said) + _in_front(files, lk)
    many = k.count(n, "message")
    many = f"<a href='{href}'>{many}</a>" if href else many
    if part:
        only = n - lk.loose - lk.near
        if only == n:
            return f"Only the words after a colon or dash were found, in {many}{cut_short(lk)}."
        how = k.listed([what for _, what in kinds(lk)], "or")
        return (
            f"In {many}: all its words, with {how}, in {n - only:,}, and only the words after a "
            f"colon or dash in {only:,}{cut_short(lk)}. Find the right one by hand."
        )
    return f"In {many}{otherwise(lk)}. Find the right one by hand.{_in_front(files, lk)}"


def bare(text: str) -> str:
    """Words without the marks around them, for a sentence that cites them: "J.B.: " is "J.B."."""
    return text.lstrip(EDGES).rstrip(EDGES.replace(".", ""))


def _in_front(files: Files, lk: Lookup) -> str:
    """What an exhibit prints in front of words that some message holds without it, when it is
    more than a time and a name of the case (core/selection/audit.py label_unsure)."""
    if not label_unsure(files.conn, lk):
        return ""
    return " " + not_compared([bare(lk.before)], "in front of")


def not_compared(texts: Sequence[str], where: str) -> str:
    """What an exhibit prints beside words found, which may be part of what it quotes, as HTML.
    where: "beside", or "in front of" when all of it stands there."""
    named = k.listed(f"“{short(t)}”" for t in texts)
    if len(texts) == 1:
        return (
            f"{named} {where} these words was not compared. It may be a name or a time, or part of "
            "the message."
        )
    return (
        f"{named} {where} these words were not compared. They may be names or times, or part of "
        "the message."
    )


def check(files: Files, unit: Unit, lk: Lookup) -> str:
    """What to look at by hand for a paragraph's quote that is not placed, with the way to a
    message it may be."""
    if state(lk) == "missing":
        scan = " The page is a scan, so its words may be misread." if unit.ocr else ""
        return f"Not found.{scan}"
    return to_check(files, lk, "document", e(paragraph_link(unit, lk.hits[0])))


def look(rows: Sequence[tuple[str, ...]], noun: str, heads: tuple[str, ...]) -> str:
    """The quotes that need a look, under a heading that counts them: which one (left out on the
    page of a single paragraph), its words, what to check. All HTML. A long list folds after its
    first rows, so the messages stay near."""
    if not rows:
        return ""
    n = len(rows)
    title = f"{upper(number(n))} {noun}{' needs' if n == 1 else 's need'} a look"
    first = rows if n <= ROWS + 2 else rows[:ROWS]
    rest = rows[len(first) :]
    more = (
        f"<details><summary>The other {number(len(rest))} {noun}s</summary>"
        f"{_checks(rest, heads)}</details>"
        if rest
        else ""
    )
    return f"<h2>{title}</h2>{_checks(first, heads)}{more}"


def _checks(rows: Sequence[tuple[str, ...]], heads: tuple[str, ...]) -> str:
    out = []
    for *which, typed, what in rows:
        name = "".join(f"<td class='no'>{w}</td>" for w in which)
        out.append(f"<tr>{name}<td class='w'>{typed}</td><td>{what}</td></tr>")
    return f"<table class='pl-list'>{_heads(heads)}<tbody>{''.join(out)}</tbody></table>"


def _heads(names: Iterable[str]) -> str:
    """Column names for a screen reader: the rows speak for themselves."""
    return f"<thead class='vh'><tr>{''.join(f'<th>{h}</th>' for h in names)}</tr></thead>"


def each(files: Files, ids: Sequence[str], href: Callable[[str], str], here: str = "") -> str:
    """Messages that hold the same words, in time order, a row each: when it was sent, by whom and
    in which conversation, and what it says. href: the page of one. here: the one this page is
    already about."""
    some = _in_time(files, ids)[:EACH]
    rows = []
    for m in files.messages(some):
        at = f"{day(m.at)}, {clock(m.at)}" if m.at else "No usable time"
        name = at if m.id == here else f"<a href='{e(href(m.id))}'>{at}</a>"
        this = ", on this page" if m.id == here else ""
        rows.append(
            f"<tr><td>{name}{this}<br><span class='muted'>{sender(m)}, "
            f"{files.talk(m.id).where}</span></td><td class='w'>{words(m)}</td></tr>"
        )
    said = f"<p>The first {len(some):,} are here.</p>" if len(some) < len(ids) else ""
    table = f"<table class='pl-list'>{_heads(('Sent', 'Message'))}<tbody>{''.join(rows)}</tbody>"
    return f"{said}{table}</table>"


def _in_time(files: Files, ids: Sequence[str]) -> list[str]:
    """These messages in time order; those with no time last."""
    at: list[tuple[bool, str, str]] = []
    for i in range(0, len(ids), CHUNK):
        part = ids[i : i + CHUNK]
        at += [
            (ts is None, ts or "", rid)
            for rid, ts in files.conn.execute(
                "SELECT id, ts_utc FROM messages"  # noqa: S608 - bound values
                f" WHERE id IN ({','.join('?' * len(part))})",
                part,
            )
        ]
    return [rid for _, _, rid in sorted(at)]


def searched(sources: Sequence[tuple]) -> str:
    """Where quoted words were looked for, and where not. sources: rows of searched_sources()
    (core/restore/store.py)."""
    return (
        f"Searched: the text of {k.count(sum(s[4] for s in sources), 'message')} in "
        f"{k.listed(q(s[1]) for s in sources)}. Not searched: translations, attachments, call "
        "logs, contacts and images."
    )


def coverage(files: Files, sources: Sequence[tuple], under: Iterable[str]) -> str:
    """How much of a phone each file holds in which words were not found: its kind, its messages
    and their dates, and what a missing one may mean. under: the files whose limits the page
    gives with their rows."""
    out, told = "", set(under)
    for sid, name, fidelity, extraction, n, first, last in sources:
        span = f", {first[:10]} to {last[:10]} UTC" if first and last else ""
        out += (
            f"<p>{q(name)}: {e(FIDELITY_WORDS.get(fidelity, fidelity))}, "
            f"{e(extraction.replace('_', ' '))} extraction, {k.count(n, 'message')}{span}."
            f"{'' if sid in told else f' {bounds(files.all[sid])}'}</p>"
        )
    return out


# ---------------------------------------------------------------- what is left out around them


def count_left(audit: SelectionAudit, units: Sequence[Unit]) -> int:
    """Messages sent around the quotes of these paragraphs, or the lines of these exhibits, and
    left out, as the report counts them: one seen on two phones once."""
    return totals(units, audit.same).left_out


def no_time(passages: Iterable[Passage]) -> str:
    """The quoted messages that have no time: nothing was looked for around them, so no page says
    that nothing was found. "" when every one has a time. Plain text."""
    n = len({m for p in passages if p.untimed for m in p.picked_ids})
    if not n:
        return ""
    has, it = ("has", "it") if n == 1 else ("have", "them")
    return (
        f"{n:,} quoted message{'' if n == 1 else 's'} {has} no time, so what was sent around {it} "
        "is not known."
    )


def quoting(audit: SelectionAudit) -> list[Unit]:
    """The paragraphs with a quote placed on a message, each document's in turn: those that leave
    out the most messages first, then as the document has them. The order of the list on Quoted
    messages, and of the link from one paragraph to the next."""
    docs = [doc for doc, _ in audit.docs]
    units = [u for u in audit.of("document") if u.passages]
    return sorted(units, key=lambda u: (docs.index(u.doc or ""), -count_left(audit, [u])))


@dataclass(frozen=True)
class Voice:
    """How a page speaks of the quotes it is about, one or more, and of a message left out."""

    one: str
    many: str
    out: str
    kept: str
    reply: str
    alone: tuple[str, str]  # what no other message was found within an hour of


EXHIBIT = Voice(
    "it",
    "them",
    "left out",
    "in the exhibit",
    "The reply",
    ("it, in that conversation", "them, in that conversation"),
)
PARAGRAPH = Voice(
    "this quote",
    "these quotes",
    "not quoted in the document",
    "quoted in the document",
    "The reply to this message",
    ("this one, in this conversation", "these, in this conversation"),
)


def shown(passages: Iterable[Passage]) -> list[Passage]:
    """The exchanges a page draws. One that two files hold is drawn once, from the file that has
    every message of the other; from both when each has a message the other lacks."""
    held: dict[str, list[Passage]] = {}
    for p in passages:
        held.setdefault(p.copy_of or p.id, []).append(p)
    out: list[Passage] = []
    for first, *copies in held.values():
        more = [c for c in copies if c.only_here]
        fuller = max(
            (c for c in more if not c.only_there), key=lambda c: c.only_here, default=first
        )
        out += [fuller, *(c for c in more if c is not fuller)]
    return out


def once(passages: Iterable[Passage]) -> list[Passage]:
    """Each exchange once, from the first of the files it is drawn from: what is quoted in it is
    counted once."""
    out: dict[str, Passage] = {}
    for p in passages:
        out.setdefault(p.copy_of or p.id, p)
    return list(out.values())


def views(files: Files, passages: Sequence[Passage], split: bool = False) -> list[View]:
    """The exchanges in their conversations, one view a conversation, the rest of it folded
    around them. split: when they are from several conversations, one view an exchange, and
    nothing more of the conversations."""
    talks = {p.thread.id: files.talk(p.picked_ids[0]) for p in passages}
    if split and len(talks) > 1:
        return [
            around(talks[p.thread.id], [talks[p.thread.id].pos[r] for r in p.picked_ids], False)
            for p in passages
        ]
    return [
        around(t, [t.pos[r] for p in passages if p.thread.id == tid for r in p.picked_ids])
        for tid, t in talks.items()
    ]


def left_out(files: Files, passages: Sequence[Passage], total: int, v: Voice) -> str:
    """What was sent around the quotes and is left out, in a sentence. total: how many messages,
    a message and its copy on another phone counted once (core/report/selection.py totals)."""
    timed = [p for p in passages if not p.untimed]
    quoted = sum(len(p.picked_ids) for p in once(passages))
    if not timed:
        this, it = ("this message", "it") if quoted == 1 else ("these messages", "them")
        return f"The file gives {this} no usable time, so what was sent around {it} cannot be told."
    said = _left_out(files, timed, total, v, one=quoted == 1)
    if n := len(once(passages)) - len(once(timed)):
        said += (
            f" {upper(number(n))} message{'' if n == 1 else 's'} found "
            f"{'has' if n == 1 else 'have'} no usable time, so what was sent around "
            f"{'it' if n == 1 else 'them'} cannot be told."
        )
    return said


def _left_out(files: Files, passages: Sequence[Passage], total: int, v: Voice, one: bool) -> str:
    them = v.one if one else v.many
    if not total:
        if all(p.exchange == len(p.picked_ids) for p in passages):
            return f"No other message was found within an hour of {v.alone[not one]}."
        also = " or may be" if any(p.maybe for p in passages) else ""
        return f"Every message found around {them} is{also} {v.kept}."
    gone = f"is {v.out}" if total == 1 else f"are {v.out}"
    what = "message" if total == 1 else f"{number(total)} messages"
    p = passages[0]
    if len(passages) == 1 and p.left_out == total:
        first, last = (p.exchange_ids.index(p.picked_ids[i]) for i in (0, -1))
        if p.after == total and p.exchange_ids[last + 1 : last + 1 + total] == p.left_out_ids:
            if total == 1 and _answers(files, p):
                return f"{v.reply} {gone}."
            return f"The next {what} {gone}."
        if p.before == total and p.exchange_ids[first - total : first] == p.left_out_ids:
            return f"The {what} before {them} {gone}."
        if p.between == total:
            return f"The {what} sent between {them} {gone}."
    return f"{k.count(total, 'message')} sent around {them} {gone}."


def _answers(files: Files, p: Passage) -> bool:
    """The message after the last quoted one is the other party's, in a conversation of two."""
    quoted, after = files.messages([p.picked_ids[-1], p.left_out_ids[0]])
    ways = {quoted.line.direction, after.line.direction}
    return bool(files.talk(quoted.id).other) and ways == {"incoming", "outgoing"}


def copies(files: Files, unit: Unit | None, marks: Mapping[str, list[Mark]] | None = None) -> str:
    """The messages of a unit that another file holds too, with its values for them: the page
    draws a message once. marks: what picks a message, to say who else picks these."""
    if unit is None:
        return ""
    drawn = {p.id for p in shown(unit.passages)}
    also = [p for p in unit.passages if p.id not in drawn]
    ids = [rid for p in also for rid in p.picked_ids]
    if not ids:
        return ""
    names = k.listed(dict.fromkeys(q(p.thread.file_name) for p in also))
    these = "The same message is" if len(ids) == 1 else "The same messages are"
    return (
        f"<p>{these} also in {names}:</p>{stored(files, files.messages(ids), named=True)}"
        + para(marked(files, ids, marks or {}, ids, unit.id))
    )


def cited(text: str) -> str:
    """Quoted words in quotation marks, as HTML."""
    return f"“{q(text)}”"
