"""Which of a page's words are the case's own records' and which are Mabillon's.

The word check (core/audit/invariants.check_report_text) refuses a page on which Mabillon says
guilty, innocent, leader or deleted. A cited span is marked in the page, but a check's detail, an
alternative, a link's basis or a source note is plain text that names records inside Mabillon's
sentence: a message ("the whole message reads '...'"), an account by its display name ("Deleted
Account", as Telegram names a closed one), a file, a phone. Those words are the record's.

So when a page's unmarked text holds one of the four words, each one is looked up in the case. It
is the record's only when it stands inside a value the case stores, printed as stored:

- in quotation marks: the quoted words are a stored value or whole words of one, or
- with no quotation marks, for a name, number, file name or printed time only: the whole stored
  value stands there, capitals and all, and it says more than the word itself. An account whose
  whole name is "Leader" counts only beside its app or number, as Mabillon prints an account.

What people type counts the same way: the examiner's name, the cases' names, the name of a file that
was not imported. Without this an examiner named Sam Leader could not open the app.

Anything else is Mabillon's word and still refuses the page, also when some record holds the same
word: a contact named "Leader" does not let Mabillon call anyone a leader. Read only when the page
holds one of the words, so other pages cost nothing.
"""

from __future__ import annotations

import ast
import html
import re
import sqlite3
from collections.abc import Iterable, Iterator

# Long texts: Mabillon prints them in quotation marks (or as a marked citation).
_TEXTS = (
    ("messages", "body"),
    ("translations", "text"),
    ("govdoc_paragraphs", "text"),
    ("claims", "text"),
    ("case_events", "defined_as"),
)
# Names, numbers and the like, which stand in a sentence as they are.
_NAMES = (
    ("accounts", "id"),
    ("accounts", "identifier"),
    ("accounts", "display_name"),
    ("accounts", "app"),
    ("persons", "id"),
    ("persons", "name"),
    ("person_aliases", "alias"),
    ("case_events", "name"),
    ("contacts", "id"),
    ("contacts", "name"),
    ("contacts", "identifier"),
    ("devices", "id"),
    ("devices", "label"),
    ("devices", "model"),
    ("devices", "os_version"),
    ("threads", "id"),
    ("threads", "title"),
    ("threads", "app"),
    ("messages", "id"),
    ("messages", "locator"),
    ("messages", "sender_raw"),
    ("messages", "forwarded_from_raw"),
    ("messages", "ts_raw"),
    ("message_recipients", "raw"),
    ("message_services", "raw"),
    ("calls", "id"),
    ("calls", "locator"),
    ("calls", "app"),
    ("calls", "ts_raw"),
    ("call_kinds", "raw"),
    ("attachments", "id"),
    ("attachments", "file_name"),
    ("attachments", "mime_type"),
    ("locations", "id"),
    ("locations", "ts_raw"),
    ("sources", "id"),
    ("sources", "file_name"),
    ("sources", "tool_name"),
    ("sources", "tool_version"),
    ("govdocs", "title"),
    ("govdoc_paragraphs", "id"),
    ("govdoc_paragraphs", "label"),
)
# How Mabillon prints a value of one field where it stands with no quotation marks, for a value
# that is nothing but the word (a contact named "Leader"): the words around it are the proof.
_BESIDE = (
    ("accounts", "identifier", ("for the number {}", "tel {}")),
    ("calls", "app", ("(call on {})",)),
    ("calls", "ts_raw", ("(printed {})", "as printed {}")),
    ("messages", "ts_raw", ("(printed {})", "as printed {}")),
    ("threads", "app", ("{} message from", "(message on {})")),
    ("devices", "label", ("Device: {}", "by stipulation ({})")),
    ("sources", "file_name", ("{} (curated_report)", "{} (full_extraction)", "{} (unknown)")),
    ("sources", "file_name", ("{} (examiner-curated report)", "{} (full extraction)")),
    ("govdoc_paragraphs", "label", ("paragraph {}", "para {}", "\u00b6{}", "\u00b6 {}")),
)
# The same for a name a person typed: the examiner "Leader", or a case of that name.
_TYPED = (
    "by an expert: {}",
    "Reviewing as {}.",
    "Reviewing as {} (was",
    "(was {})",
    "Made the case {}.",
    "Made the encrypted case {}.",
    "Opened {}.",
    "Unlocked and opened {}.",
    "Encrypted {}:",
    "Backed up {} to",
    "Locked {}.",
    "was for the case {}, but",
    ", but {} is",
)
_TAG = re.compile(r"<[^>]*>")
_ATTR = re.compile(r"=\s*(\"[^\"]*\"|'[^']*')")
_PAIRS = {"'": "'", '"': '"', "\u201c": "\u201d", "\u2018": "\u2019"}
_LONGEST_QUOTE = 20_000  # how far a quotation mark is looked for
_SPACES = re.compile(r"\s+")
_CURLY = str.maketrans("\u2018\u2019\u201c\u201d", "''\"\"")


def _spaced(text: str) -> str:
    """As written, but for curly quotes and runs of spaces."""
    return _SPACES.sub(" ", text.translate(_CURLY)).strip()


def _fold(text: str) -> str:
    return _spaced(text).casefold()


class RecordWords:
    """The stored values that hold one of `words`, read once from one case."""

    def __init__(
        self, conn: sqlite3.Connection | None, words: tuple[str, ...], names: Iterable[str] = ()
    ) -> None:
        """`names`: what a person typed or picked that the screen prints and a case may not hold:
        the examiner's name, the cases' names, a file that was not imported."""
        self._word = re.compile(rf"\b(?:{'|'.join(words)})\b", re.IGNORECASE)
        self._words = words
        self._texts: list[str] = []  # folded; any field, for words in quotation marks
        self._whole: set[str] = set()  # as stored, capitals too: stands in a sentence as it is
        self._alone = {_spaced(n) for n in names if self._word.search(n)}  # a node of its own
        for name in self._alone:
            self._texts.append(_fold(name))
            self._add(name)
            self._whole |= {_spaced(p.format(name)) for p in _TYPED}
        if conn is not None:
            self._read(conn)

    def _read(self, conn: sqlite3.Connection) -> None:
        tables = {t: set(self._columns(conn, t)) for t, _ in (*_TEXTS, *_NAMES)}
        for table, column in _TEXTS:
            if column in tables[table]:
                self._texts += [_fold(v) for v in self._values(conn, table, column)]
        for table, column in _NAMES:
            if column in tables[table]:
                for value in self._values(conn, table, column):
                    self._texts.append(_fold(value))
                    self._add(value)
        if {"app", "identifier", "display_name"} <= tables["accounts"]:
            self._accounts(conn)
        for table, column, places in _BESIDE:
            if column in tables[table]:
                for value in self._values(conn, table, column):
                    self._whole |= {_spaced(p.format(value)) for p in places}
        self._pairs(conn)
        for actor in self._values(conn, "audit_log", "actor"):  # "expert:Sam Leader"
            for shown in (actor, actor.partition(":")[2]):
                self._add(shown)

    @staticmethod
    def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
        return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]

    def _where(self, column: str) -> tuple[str, list[str]]:
        return (
            " OR ".join(f"{column} LIKE ?" for _ in self._words),
            [f"%{w}%" for w in self._words],
        )

    def _values(self, conn: sqlite3.Connection, table: str, column: str) -> Iterator[str]:
        where, args = self._where(column)
        sql = f"SELECT DISTINCT {column} FROM {table} WHERE {where}"  # noqa: S608 - names above
        for (value,) in conn.execute(sql, args):
            if isinstance(value, str) and self._word.search(value):
                yield value

    def _add(self, value: str) -> None:
        """A value that says more than the word itself; the word alone proves nothing."""
        if re.search(r"\w", self._word.sub("", value)):
            self._whole.add(_spaced(value))

    def _accounts(self, conn: sqlite3.Connection) -> None:
        """An account as Mabillon prints it: its app, its number or handle, and its name."""
        for app, ident, name in conn.execute("SELECT app, identifier, display_name FROM accounts"):
            if not self._word.search(f"{app} {ident} {name or ''}"):
                continue
            number = _SPACES.sub("", re.sub(r"[().\-]", "", ident))  # as a phone number prints
            # a check prints the app, and an email or Instagram handle, in small letters
            for on in (app, app.strip().lower()):
                for one in (ident, ident.lower()):
                    self._add(f"{on} {one}")
                    if name:
                        self._add(f"{on} {one} ({name})")
                if name:
                    self._add(f"{on} {name}")
            self._add(f"tel {number}")
            if name:
                self._add(f"tel {number} ({name})")

    def _pairs(self, conn: sqlite3.Connection) -> None:
        """Two fields of one row that Mabillon prints side by side."""
        in_app, apps = self._where("t.app")
        on = f"SELECT m.id, t.app FROM messages m JOIN threads t ON t.id = m.thread_id WHERE {in_app}"  # noqa: S608, E501
        for sql, args, shown in (
            ("SELECT id, identifier FROM contacts", [], "{} ({})"),
            ("SELECT tool_name, tool_version FROM sources", [], "{} {}"),
            (on, apps, "{} on {}"),
        ):
            for a, b in conn.execute(sql, args):
                if a and b and self._word.search(f"{a} {b}"):
                    self._whole.add(_spaced(shown.format(a, b)))
        files = "SELECT file_name FROM sources WHERE kind != 'govdoc' {} ORDER BY id"
        for only in ("", "AND fidelity != 'full_extraction'"):  # the lists of what was supplied
            names = ", ".join(f for (f,) in conn.execute(files.format(only)))
            if self._word.search(names):
                self._whole.add(_spaced(f"reports contain: {names}."))

    # ---------------------------------------------------------------- reading a page

    def unmarked(self, page: str) -> str:
        """The page with every one of the words that is a record's own blanked out."""
        out: list[str] = []
        at = 0
        for tag in _TAG.finditer(page):
            out.append(self._blank(page[at : tag.start()]))
            out.append(
                _ATTR.sub(
                    lambda a: "=" + a[1][0] + self._blank(a[1][1:-1]) + a[1][0],
                    tag[0],
                )
            )
            at = tag.end()
        out.append(self._blank(page[at:]))
        return "".join(out)

    def _blank(self, escaped: str) -> str:
        text = html.unescape(escaped)
        if not self._word.search(text):
            return escaped
        if _spaced(text) in self._alone:
            return ""
        kept = self._word.sub(lambda m: "\u2026" if self._records(text, m) else m[0], text)
        return html.escape(kept)

    def _records(self, text: str, word: re.Match[str]) -> bool:
        return self._named(text, word) or self._quoted(text, word)

    def _named(self, text: str, word: re.Match[str]) -> bool:
        """The word stands inside a whole stored name, printed as stored."""
        before, after = _before(text, word.start()), _spaced(text[word.start() :])
        here = before + after
        for value in self._whole:
            start = here.find(value)
            while start != -1:
                stop = start + len(value)
                if (
                    start <= len(before) < stop
                    and not (start and here[start - 1].isalnum() and value[0].isalnum())
                    and not (stop < len(here) and here[stop].isalnum() and value[-1].isalnum())
                ):
                    return True
                start = here.find(value, start + 1)
        return False

    def _quoted(self, text: str, word: re.Match[str]) -> bool:
        """The word stands between quotation marks, in words a record holds."""
        first = max(0, word.start() - _LONGEST_QUOTE)
        for at in range(word.start() - 1, first - 1, -1):
            close = _PAIRS.get(text[at])
            if close is None or (at and text[at - 1].isalnum()):
                continue
            stop = text.find(close, word.end())
            while stop != -1 and stop - at <= _LONGEST_QUOTE:
                inside = text[at + 1 : stop]
                if (stop + 1 == len(text) or not text[stop + 1].isalnum()) and self._held(
                    inside, text[at]
                ):
                    return True
                stop = text.find(close, stop + 1)
        return False

    def _held(self, inside: str, mark: str) -> bool:
        forms = {_fold(inside)}
        if "\\" in inside and mark in "'\"":  # as Python prints a line break or a quote
            try:
                forms.add(_fold(str(ast.literal_eval(f"{mark}{inside}{mark}"))))
            except (SyntaxError, ValueError):
                pass
        return any(
            re.search(rf"(?<!\w){re.escape(f)}(?!\w)", t) for f in forms if f for t in self._texts
        )


def _before(text: str, at: int) -> str:
    """The text before a position (`_spaced`), with the space before it kept."""
    before = _spaced(text[:at])
    return before + " " if at and text[at - 1].isspace() and before else before
