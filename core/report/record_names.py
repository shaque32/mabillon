"""A record's own name that holds a word Mabillon never prints, kept out of its sentences.

Mabillon never says guilty, innocent, leader or deleted (core/audit/invariants.check_report_text).
A record may: Telegram names a closed account "Deleted Account", a file is called "deleted.zip", an
examiner is called Leader. In a cited span, a cell or a row, where a page prints a record's value,
that is the record's. In a sentence of Mabillon's nobody could tell, so there such a name is never
repeated: the sentence says "[account name 1]", and the names are listed under it, each as a
record's value with its record. "Sent by telegram 5551234 (Deleted Account)" prints as "sent by
telegram 5551234 ([account name 1])".

This runs before the word check, which knows no names: a word this leaves standing refuses the page.
So a name can only take one of the words out of a sentence. It never lets one through, whatever a
record, an examiner or a case is called (Claude duet on PR 380).

- A name that could not be words of Mabillon's (`telling`: "Deleted Account", "deleted.zip") is
  replaced wherever it stands.
- A name of ordinary words ("the leader") or of the word alone ("Leader") is replaced only in the
  places where Mabillon prints names (`_BESIDE`, `_TYPED`, beside an app or a number), so a sentence
  that says "he is the leader" of its own is still refused. The examiner's name is mostly marked
  as a name where the line is written (`typed`), and `_TYPED` holds the plain sentences.
- A quote in one of Mabillon's own lines ("the whole message reads '...'") becomes a cited span, but
  only where Mabillon writes such a quote (`_LEADS`, `_FOLLOWS`) and only when a message, a
  translation, a paragraph or a claim holds it word for word.
- A record's id ("msg:item1:Deleted Items!4") and the place it was read from become cited spans:
  they are printed by the thousand, and an id is no word of a sentence. A tooltip, where no span
  can stand, says "(see the record)".

Read only for a page that holds one of the words, so other pages cost nothing and do not change.
"""

from __future__ import annotations

import ast
import html
import re
import sqlite3
from collections import Counter
from collections.abc import Iterable, Iterator

from core.audit.invariants import (
    EXPERT_SPAN,
    FORBIDDEN_WORDS,
    QUOTED_SPAN,
    READ,
    WITHHELD_WORD,
    WORDS,
)
from core.report.fmt import q

# Long texts: Mabillon prints them as a citation, or in quotation marks in a check's line.
TEXT_FIELDS = (
    ("messages", "body"),
    ("translations", "text"),
    ("govdoc_paragraphs", "text"),
    ("claims", "text"),
    ("case_events", "defined_as"),
)
# Names, numbers and the like, which stand in a sentence as they are, and what each is.
NAME_FIELDS = (
    ("accounts", "identifier", "account"),
    ("accounts", "display_name", "account name"),
    ("accounts", "app", "app name"),
    ("persons", "name", "person"),
    ("person_aliases", "alias", "alias"),
    ("case_events", "name", "event"),
    ("contacts", "name", "contact name"),
    ("contacts", "identifier", "contact number"),
    ("devices", "label", "phone name"),
    ("devices", "model", "phone model"),
    ("devices", "os_version", "phone system"),
    ("threads", "title", "conversation title"),
    ("threads", "app", "app name"),
    ("messages", "sender_raw", "sender as printed"),
    ("messages", "forwarded_from_raw", "original author as printed"),
    ("messages", "ts_raw", "time as printed"),
    ("message_recipients", "raw", "recipient as printed"),
    ("message_services", "raw", "service as printed"),
    ("calls", "app", "app name"),
    ("calls", "ts_raw", "time as printed"),
    ("call_kinds", "raw", "call kind as printed"),
    ("attachments", "file_name", "file name"),
    ("attachments", "mime_type", "file type"),
    ("locations", "ts_raw", "time as printed"),
    ("sources", "file_name", "file name"),
    ("sources", "tool_name", "tool name"),
    ("sources", "tool_version", "tool version"),
    ("govdocs", "title", "document title"),
    ("govdoc_paragraphs", "label", "paragraph label"),
    ("exhibits", "label", "exhibit name"),
)
# How the list says which record a name stands in; the record's id for every other table.
_RECORD = {
    "accounts": "app || ' ' || identifier",
    "case_events": "paragraph_id",
    "person_aliases": "person_id",
    "message_recipients": "message_id",
    "message_services": "message_id",
    "call_kinds": "call_id",
}
QUOTE = "quoted words"
# Every kind `RecordNames.missing` writes, and so the only ones a bundle may list.
MISSING_KINDS = frozenset({*(kind for *_, kind in NAME_FIELDS), "examiner", "name", QUOTE})
ELSEWHERE = " of a record this bundle leaves out"
_NAMED = 3  # how many records of one name the list gives
# A record's id, and the place it was read from.
ID_FIELDS = (
    *((t, "id") for t in ("accounts", "persons", "contacts", "devices", "threads", "messages")),
    *((t, "id") for t in ("calls", "attachments", "locations", "sources", "govdoc_paragraphs")),
    ("messages", "locator"),
    ("calls", "locator"),
)
# Where Mabillon prints a name of one field, for a name of ordinary words.
_BESIDE = (
    ("accounts", "identifier", ("for the number {}", "tel {}")),
    ("calls", "app", ("(call on {})", "A call on {}")),
    ("calls", "ts_raw", ("(printed {})", "as printed {}", "Time as stored: {}")),
    ("messages", "ts_raw", ("(printed {})", "as printed {}", "Time as stored: {}")),
    ("threads", "app", ("{} message from", "(message on {})")),
    ("threads", "app", ("It is on {}, and the claim says", "It is on {}, stored as")),
    ("devices", "label", ("Device: {}", "by stipulation ({})")),
    ("sources", "file_name", ("{} (curated_report)", "{} (full_extraction)", "{} (unknown)")),
    ("sources", "file_name", ("{} (examiner-curated report)", "{} (full extraction)")),
    ("contacts", "name", ("Contacts named {} on", "has the contact {} with")),
    ("contacts", "name", ("has a contact {} with",)),
    ("persons", "name", ("would also match {} (",)),
    ("threads", "title", ("titled {}", "titled '{}'")),
    ("messages", "sender_raw", ("sender shown as {}", "sender shown as '{}'")),
    ("exhibits", "label", ("{} · Mabillon", "{}, message", "Back to {}", "Added {} and searched")),
    ("exhibits", "label", ("- {}: ", "not located ({}: ", "; {}: ")),  # the draft request
    ("exhibits", "label", ("quoted message ({}: ", "quoted messages ({}: ")),
    ("govdoc_paragraphs", "label", ("paragraph {}", "para {}", "\u00b6{}", "\u00b6 {}")),
)
# The same for a name a person typed: the examiner "Leader", or a case of that name.
_TYPED = (
    "Already acknowledged, by {}.",
    "by {} (audit log entry",
    "Verdict confirmed by {}",
    "Verdict overridden by {}",
    "nothing it rests on changed) by {}",
    "later rejected by {}",
    "for every model step, attested by {} on",
    "examiner ({})",
    "an expert ({})",  # rule 5's reasons
    "An expert ({}) was asked",
    "Reviewing as {}.",
    "Reviewing as {} (was",
    "(was {})",
    "Made the case {}.",
    "Made the encrypted case {}.",
    "Opened {}.",
    "Unlocked and opened {}.",
    "Encrypted {}:",
    "Backed up {} to",
    "/{}-backup-",  # the backup's folder
    "Locked {}.",
    "Nothing was saved: that page was for the case {}, but",
    ", but {} is open now (it was opened in another tab or window).",
)
# What stands right before a quote in a line of Mabillon's, or right after it.
_LEADS = re.compile(
    r"(?:\breads|\bcontaining|\bThe message|\bThe words|\bThe weekday in|\bContacts named"
    r"|\bhas (?:the|a) contact|\bagainst|\bnames, counted forward from)\s*\Z"
)
_FOLLOWS = re.compile(
    r"\s*(?:->|=|\([A-Z]\w+/[\w/]+\)|\(UTC\)|matched no account|does not resolve to"
    r"|is (?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day)"
)
_TOKEN = re.compile(r"(<[^>]*>)")
_LEAVE = frozenset({"textarea", "script", "style"})  # not Mabillon's words, or no words
_TAG_NAME = re.compile(r"</?([a-zA-Z0-9]+)")
_LEFT_OUT = (QUOTED_SPAN, EXPERT_SPAN, WITHHELD_WORD)  # what the word check does not read
_PAIRS = {"'": "'", '"': '"', "\u201c": "\u201d", "\u2018": "\u2019"}
_LONGEST_QUOTE = 20_000  # how far a quotation mark is looked for
_SPACES = re.compile(r"\s+")
_LETTER = re.compile(r"[^\W_]")
_ENDS = " .,;:!?'\"\u2019\u201d"
_CURLY = str.maketrans("\u2018\u2019\u201c\u201d", "''\"\"")


def _spaced(text: str) -> str:
    """As written, but for curly quotes and runs of spaces."""
    return _SPACES.sub(" ", text.translate(_CURLY)).strip()


def _fold(text: str) -> str:
    return _spaced(text).casefold()


def _plain(text: str) -> tuple[str, list[int]]:
    """The text as names are compared: one space for each run of them, straight apostrophes and no
    double quotation marks, which a line may put around a name. With each character's place."""
    out: list[str] = []
    places: list[int] = []
    for at, one in enumerate(text):
        one = one.translate(_CURLY)
        if one.isspace():
            one = " "
        if one == '"' or (one == " " and out and out[-1] == " "):
            continue
        out.append(one)
        places.append(at)
    return "".join(out), [*places, len(text)]


# Mabillon's own places for a name: some hold no letter ("- {}: ", "\u00b6{}").
_FIXED = frozenset(
    tuple(_plain(side)[0].strip() for side in place.split("{}"))
    for place in (*(p for *_, places in _BESIDE for p in places), *_TYPED)
)


def _is_place(before: str, after: str) -> bool:
    """Whether what stands around a name, as compared, tells it from the words of a sentence."""
    return bool(_LETTER.search(before + after)) or (before.strip(), after.strip()) in _FIXED


def telling(value: str) -> bool:
    """Whether a value could not be words of a sentence of Mabillon's: it says more than one of the
    four words, and it holds a digit, a mark or a capital that is not its first letter. "Deleted
    Account", "deleted.zip" and "leader 2", never "not guilty", "the leader's" or "Leader". Read as
    names are compared (`_plain`): a line never shows the double quotes of 'the "leader"', so they
    are no mark (Claude duet on PR 388)."""
    value = _plain(value)[0]
    words = re.split(r"[\s,'\u2019-]+", value.strip(_ENDS))
    plain = all(w.isalpha() for w in words) and value.strip()[1:] == value.strip()[1:].lower()
    return not plain and bool(re.search(r"\w", FORBIDDEN_WORDS.sub("", value)))


class RecordNames:
    """The names, ids and texts of one case that hold one of the four words, read once."""

    def __init__(
        self,
        conn: sqlite3.Connection | None,
        typed: Iterable[tuple[str, str]] = (),
        given: Iterable[str] = (),
        left_out: Iterable[dict[str, str]] = (),
    ) -> None:
        """`typed`: names a person chose that the case may not hold, each with what it is: the
        examiner's, the cases', a file that was not imported. `given`: what the last form held, for
        its answer only. `left_out`: names and quotes of records a scoped bundle leaves out, that
        its report prints (`missing`)."""
        self._conn = conn
        # the names and quotes the text rewritten so far held, as `missing` gives them
        self._used: dict[tuple[str, str, str], None] = {}
        self._texts: list[str] = []  # folded
        # by what stands up to and with the name's first such word: the rest of it, what follows it,
        # the length of what stands before it, and the name
        self._forms: dict[str, set[tuple[str, str, int, str]]] = {}
        self._longest = 0
        self._ids: set[str] = set()
        # each name's kinds, with each table, column and stored value where the case holds it
        self._kinds: dict[str, dict[str, list[tuple[str, str, str]]]] = {}
        for value, kind in typed:
            self._person(value, kind)
        self._given = {value.strip() for value in given}
        for value in self._given:
            self._put("", value, "", anywhere=True)
        for w in left_out:
            if w["of"] == QUOTE:
                self._texts.append(_fold(w["name"]))
            else:
                self._put(w["before"], w["name"], w["after"], w["of"] + ELSEWHERE)
        if conn is not None:
            self._read(conn)

    # ---------------------------------------------------------------- reading the case

    def _read(self, conn: sqlite3.Connection) -> None:
        have = {
            t: {r[1] for r in conn.execute(f"PRAGMA table_info({t})")}
            for t in {f[0] for f in (*TEXT_FIELDS, *NAME_FIELDS, *ID_FIELDS)}
        }
        for table, column in TEXT_FIELDS:
            if column in have[table]:
                self._texts += [_fold(v) for v in held(conn, table, column)]
        for table, column in ID_FIELDS:
            if column in have[table]:
                for value in held(conn, table, column):
                    if telling(value):
                        self._ids.add(value)
                        self._put("", value, "")
        for table, column, kind in NAME_FIELDS:
            if column in have[table]:
                for value in held(conn, table, column):
                    kinds = self._kinds.setdefault(value.strip(), {})
                    kinds.setdefault(kind, []).append((table, column, value))
                    if telling(value):
                        self._put("", value, "")
        for table, column, places in _BESIDE:
            if column in have[table]:
                for value in held(conn, table, column):
                    self._places(places, value)
        if {"app", "identifier", "display_name"} <= have["accounts"]:
            self._accounts(conn)
        self._pairs(conn)
        for actor in held(conn, "audit_log", "actor"):  # "expert:Sam Leader"
            role, _, name = actor.partition(":")
            self._put(f"{role}:", name, "", "examiner")
            self._person(name, "examiner")

    def _put(
        self, before: str, value: str, after: str, kind: str = "", anywhere: bool = False
    ) -> None:
        """A name in one place: what stands right before it and right after it. A name of ordinary
        words is not kept for a place with no letter or digit in it, as an account whose app or
        number is blank or "-" gives: it would match in any sentence (Claude duet after PR 388).
        Mabillon's own places (`_FIXED`) are kept as they are."""
        if before:  # a value may be stored with spaces around it
            before += value[: len(value) - len(value.lstrip())]
        if after:
            after = value[len(value.rstrip()) :] + after
        value = value.strip()
        lead, name, then = _plain(before)[0], _plain(value)[0], _plain(after)[0]
        word = FORBIDDEN_WORDS.search(name)
        if word is None:
            return
        if not (anywhere or _is_place(lead, then) or telling(value)):
            return
        left = lead + name[: word.start()]
        self._forms.setdefault(left, set()).add((name[word.start() :], then, len(lead), value))
        self._longest = max(self._longest, len(left))
        if kind:
            self._kinds.setdefault(value, {}).setdefault(kind, [])

    def _places(self, places: Iterable[str], value: str, kind: str = "") -> None:
        for place in places:
            before, after = place.split("{}")
            self._put(before, value, after, kind)

    def _person(self, name: str, kind: str) -> None:
        """A name a person gave: the examiner's, or a case's."""
        if not FORBIDDEN_WORDS.search(name):
            return
        if telling(name):
            self._put("", name, "", kind)
        self._places(_TYPED, name, kind)

    def _accounts(self, conn: sqlite3.Connection) -> None:
        """An account as Mabillon prints it: its app, its number or handle, and its name."""
        for app, ident, name in conn.execute("SELECT app, identifier, display_name FROM accounts"):
            name = name or ""
            if not FORBIDDEN_WORDS.search(f"{app} {ident} {name}"):
                continue
            number = _SPACES.sub("", re.sub(r"[().\-]", "", ident))  # as a phone number prints
            # a check prints the app, and an email or Instagram handle, in small letters
            for on in {app, app.strip().lower()}:
                for one in {ident, ident.lower()}:
                    self._put("", on, f" {one}", "app name")
                    self._put(f"{on} ", one, "", "account")
                    self._put(f"{on} {one} (", name, ")")
                if name:
                    self._put("", on, f" {name}")
                    self._put(f"{on} ", name, "")
            self._put("tel ", number, "", "account")
            self._put(f"tel {number} (", name, ")")

    def _pairs(self, conn: sqlite3.Connection) -> None:
        """Two fields of one row that Mabillon prints side by side."""
        for contact, ident in conn.execute("SELECT id, identifier FROM contacts"):
            if ident and FORBIDDEN_WORDS.search(ident):
                self._put(f"{contact} (", ident, ")")
        for tool, version in conn.execute("SELECT tool_name, tool_version FROM sources"):
            if tool and version:
                self._put("", tool, f" {version}")
                self._put(f"{tool} ", version, "")
        for app in held(conn, "threads", "app"):
            of = "SELECT m.id FROM messages m JOIN threads t ON t.id = m.thread_id WHERE t.app = ?"
            for (message,) in conn.execute(of, (app,)):
                self._put(f"{message} on ", app, "")
        files = "SELECT file_name FROM sources WHERE kind != 'govdoc' {} ORDER BY id"
        for only in ("", "AND fidelity != 'full_extraction'"):  # the lists of what was supplied
            before = "reports contain: "
            listed = [f for (f,) in conn.execute(files.format(only))]
            for n, name in enumerate(listed):
                self._put(before, name, "." if n == len(listed) - 1 else ", ")
                before += f"{name}, "

    def any(self) -> bool:
        """Whether the case holds any name, id or text with one of the words."""
        return bool(self._forms or self._texts)

    def missing(self, have: RecordNames) -> list[dict[str, str]]:
        """The names and quotes of this case that a report held and `have` does not know: for a
        scoped bundle, whose report says them again with only the bundle to read."""
        out = []
        for before, name, after in self._used:
            if after == QUOTE:
                if have._held(name, "") is None:
                    out.append({"of": QUOTE, "before": "", "name": name, "after": ""})
            elif not have._knows(before, name, after):
                out.append({"of": self.kind(name), "before": before, "name": name, "after": after})
        return out

    def _knows(self, before: str, name: str, after: str) -> bool:
        plain = _plain(name)[0]
        word = FORBIDDEN_WORDS.search(plain)
        assert word is not None  # noqa: S101 - `_put` keeps no other name
        form = (plain[word.start() :], after, len(before), name)
        return form in self._forms.get(before + plain[: word.start()], ())

    # ---------------------------------------------------------------- reading a page

    def _name_at(self, text: str, word: int) -> tuple[int, int, str] | None:
        """The longest name whose first such word starts here, in compared text (`_plain`): where it
        starts and stops, and the name."""
        best = used = None
        for start in range(max(0, word - self._longest), word + 1):
            if start and text[start - 1].isalnum() and text[start].isalnum():
                continue
            for rest, after, lead, name in self._forms.get(text[start:word], ()):
                stop = word + len(rest)
                end = stop + len(after)
                if text[word:stop] != rest or text[stop:end] != after:
                    continue
                if end < len(text) and text[end].isalnum() and text[end - 1].isalnum():
                    continue
                if best is None or stop - start - lead > best[1] - best[0]:
                    best = (start + lead, stop, name)
                    used = (text[start : start + lead], name, after)
        if used:
            self._used.setdefault(used)
        return best

    def _excerpt(self, text: str, word: re.Match[str]) -> tuple[int, int, str] | None:
        """The quote around this word, where Mabillon writes one and a record holds its words."""
        first = max(0, word.start() - _LONGEST_QUOTE)
        for at in range(word.start() - 1, first - 1, -1):
            close = _PAIRS.get(text[at])
            if close is None or (at and text[at - 1].isalnum()):
                continue
            led = _LEADS.search(text, max(0, at - 60), at)
            stop = text.find(close, word.end())
            while stop != -1 and stop - at <= _LONGEST_QUOTE:
                ends = stop + 1 == len(text) or not text[stop + 1].isalnum()
                if ends and (led or _FOLLOWS.match(text, stop + 1)):
                    said = self._held(text[at + 1 : stop], text[at])
                    if said is not None:
                        self._used.setdefault(("", said, QUOTE))
                        return at + 1, stop, said
                stop = text.find(close, stop + 1)
        return None

    def _held(self, inside: str, mark: str) -> str | None:
        """The quoted words as a record has them, or None."""
        forms = [inside]
        if "\\" in inside and mark in "'\"":  # as Python prints a line break or a quote
            try:
                forms.append(str(ast.literal_eval(f"{mark}{inside}{mark}")))
            except (SyntaxError, ValueError):
                pass
        for form in forms:
            whole = re.compile(rf"(?<!\w){re.escape(_fold(form))}(?!\w)")
            if _fold(form) and any(whole.search(t) for t in self._texts):
                return form
        return None

    def rewrite(self, text: str, page: Labels, cited: bool) -> tuple[str, list[str]]:
        """One piece of Mabillon's own text, unescaped, and the names it no longer repeats. As HTML
        when `cited` spans may stand in it, as plain text when not (a tooltip, a page's title, a
        text file)."""
        esc = html.escape if cited else str
        names: list[str] = []
        plain, places = _plain(text)
        at_word = {places[m.start()]: m.start() for m in FORBIDDEN_WORDS.finditer(plain)}
        out: list[str] = []
        done = 0
        for word in FORBIDDEN_WORDS.finditer(text):
            if word.start() < done:
                continue
            quote = self._excerpt(text, word)
            if quote is not None and quote[0] >= done:
                begin, end, said = quote
                shown = q(said) if cited else "a record's words"
            else:
                found = self._name_at(plain, at_word.get(word.start(), -1))
                if found is None or places[found[0]] < done:
                    continue
                begin, end, name = places[found[0]], places[found[1] - 1] + 1, found[2]
                if name in self._ids:
                    shown = q(name) if cited else "(see the record)"
                else:
                    shown = esc(page.label(name, self))
                    names.append(name)
            out += [esc(text[done:begin]), shown]
            done = end
        return "".join(out) + esc(text[done:]), names

    def kind(self, name: str) -> str:
        """What a name is, for its label; "name" when it is more than one thing in the case."""
        kinds = self._kinds.get(name) or (["typed name"] if name in self._given else [])
        return next(iter(kinds)) if len(kinds) == 1 else "name"

    def records(self, name: str) -> list[str]:
        """What the list says of a name: each kind of value it is, with its records."""
        out = []
        for kind, fields in self._kinds.get(name, {}).items():
            rows: list[str] = []
            for table, column, value in fields if self._conn is not None else ():
                sql = f"SELECT {_RECORD.get(table, 'id')} FROM {table} WHERE {column} = ?"  # noqa: S608
                rows += [r for (r,) in self._conn.execute(sql, (value,))]
            rows = sorted(set(rows))
            more = f" and {len(rows) - _NAMED} more" if len(rows) > _NAMED else ""
            out.append(", ".join([html.escape(kind), *(q(r) for r in rows[:_NAMED])]) + more)
        return out or [html.escape(self.kind(name))]


class Labels:
    """The names one page or report does not repeat. The same name has the same label throughout,
    numbered in the order the page comes to them."""

    def __init__(
        self, records: RecordNames, answer: tuple[re.Pattern[str], RecordNames] | None = None
    ) -> None:
        """`answer`: the tag that opens the answer to the last form, and the names for it."""
        self._records = records
        self._answer = answer
        self._labels: dict[str, tuple[str, RecordNames]] = {}
        self._counts: Counter[str] = Counter()

    def label(self, name: str, records: RecordNames) -> str:
        if name not in self._labels:
            kind = records.kind(name)
            self._counts[kind] += 1
            self._labels[name] = (f"[{kind} {self._counts[kind]}]", records)
        return self._labels[name][0]

    def write(self, part: str) -> tuple[str, list[str]]:
        """A part of the page with no such name in a sentence of Mabillon's, and those names."""
        if not FORBIDDEN_WORDS.search(part):
            return part, []
        parts = _TOKEN.split(part)  # texts at the even places, tags at the odd ones
        names: list[str] = []
        inside = opened = ""
        at = 0
        while at < len(parts):
            if at % 2 == 0:
                text = html.unescape(parts[at])
                if inside not in _LEAVE and FORBIDDEN_WORDS.search(text):
                    records = self._records
                    if self._answer and self._answer[0].fullmatch(opened):
                        records = self._answer[1]
                    new, found = records.rewrite(text, self, cited=inside != "title")
                    parts[at] = html.escape(new) if inside == "title" else new
                    names += found
            elif any(p.fullmatch("".join(parts[at : at + 3])) for p in _LEFT_OUT):
                at += 2
            else:
                opened = parts[at]
                tag = _TAG_NAME.match(opened)
                if tag and tag[1].lower() in {*_LEAVE, "title"}:
                    inside = "" if opened.startswith("</") else tag[1].lower()
                parts[at] = self._tag(opened, names)
            at += 1
        return "".join(parts), list(dict.fromkeys(names))

    def _tag(self, tag: str, names: list[str]) -> str:
        """A tag, with what a person reads in it written the same way."""

        def attribute(a: re.Match[str]) -> str:
            text = html.unescape(a[2][1:-1])
            if not FORBIDDEN_WORDS.search(text):
                return a[0]
            new, found = self._records.rewrite(text, self, cited=False)
            names.extend(found)
            return a[1] + a[2][0] + html.escape(new) + a[2][0]

        return READ.sub(attribute, tag)

    def listing(self, names: list[str]) -> str:
        """The names, each as a record's value with the records that hold it."""
        if not names:
            return ""
        rows = []
        for name in dict.fromkeys(names):
            label, records = self._labels[name]
            of = "; ".join(records.records(name))
            rows.append(
                f"<li>{html.escape(label)}: \u201c{q(name)}\u201d{f' ({of})' if of else ''}</li>"
            )
        return (
            "<div class='names-here'><p>Names that hold a word Mabillon never prints in a sentence "
            f"of its own:</p><ul>{''.join(rows)}</ul></div>"
        )

    def page(self, page: str) -> str:
        """The whole page, with the names of this last part listed at its end."""
        new, names = self.write(page)
        if not names:
            return new
        for end in ("</main>", "</body>"):
            head, close, tail = new.rpartition(end)
            if close:
                return head + self.listing(names) + close + tail
        return new + self.listing(names)

    def text(self, text: str) -> tuple[str, str]:
        """A plain text file the same way, and the lines that list its names, to go at its end once
        the text itself has passed the word check."""
        new, names = self._records.rewrite(text, self, cited=False)
        rows = [f"{self._labels[n][0]}: \u201c{n}\u201d" for n in dict.fromkeys(names)]
        return new, "\n".join(rows)


def held(conn: sqlite3.Connection, table: str, column: str) -> Iterator[str]:
    """The values of one column that hold one of the words."""
    where = " OR ".join(f"{column} LIKE ?" for _ in WORDS)
    sql = f"SELECT DISTINCT {column} FROM {table} WHERE {where} ORDER BY 1"  # noqa: S608
    for (value,) in conn.execute(sql, [f"%{w}%" for w in WORDS]):
        if isinstance(value, str) and FORBIDDEN_WORDS.search(value):
            yield value
