"""The case's ids shown by name, for the review screen and the report.

An assumption's text, a check's search line or a rule's reason names people, phones and
accounts by their case ids (person:dev:item1:owner, dev:item1, acct:item1:Telegram:5551234).
Names shows each one as the case names it: a person by the name the expert's stipulation gives
them, a phone by its label, an account as its app and identifier (one account held on two
phones once). The id stays in the hover title, and the report prints a key from each name back
to its id (key_table), so a printed copy stays traceable. Display only: the stored text, the
rules and the audit log keep the ids. A name is the case's text, so it goes through q() and the
forbidden-word check leaves it as written.
"""

from __future__ import annotations

import ast
import copy
import re
import sqlite3
from collections.abc import Callable, Iterable
from typing import Any

from core import db
from core.identity import phone_users
from core.report.fmt import e, q

# An id starts after a space, a quote or a bracket, never inside another id
# (stip:device_owner:dev:item1 stays whole). A sentence's closing period, colon or semicolon
# is not part of it ("placed by acct:x:unknown:9193035700: every call ..." showed the colon
# inside the cited name; fidelity validation 2026-12-15).
# What may follow an account id in text: its end, a space, or punctuation that ends it.
# what may follow a held id: an end, a space, punctuation, or the "/" and "|" that join ids
# (re-run of the fidelity tracer: "acct:ios15:WhatsApp:(919) 888-7386/ WhatsApp" printed raw)
_CUT_AT = re.compile(r"[\s'\"(),]")  # where _CASE_ID stops inside an account id
_ID_ENDS = re.compile(r"$|[\s.,;:)'\"/|]")
_CASE_ID = re.compile(
    r"(?<![\w:])(?:acct:[^\s'\"(),]+|person:[\w.:-]+|dev:[\w.-]+)(?<![.:;])", re.IGNORECASE
)
# Only the filler's own count wording ("holds eq 13 messages"), so quoted record text that
# happens to read "lt 3" stays verbatim.
_COUNT_OP = re.compile(r"(?<=\bholds )(eq|ge|le|gt|lt) (?=\d)")
_COUNT_WORD = {
    "eq": "exactly",
    "ge": "at least",
    "le": "at most",
    "gt": "more than",
    "lt": "fewer than",
}


# Words in quotes inside Mabillon's own sentence: an assumption's text or a rule's reason
# ("The words \"Done. It's been deleted.\" mean ...") carries the claim's quoted message, and a
# filler refusal prints the words it was given as Python writes them, in single quotes
# ("'PETROV deleted the WhatsApp messages ...' is not inside quotation marks in the claim"). A
# single quote counts only where no letter or digit touches it on the outside, so an
# apostrophe ("PETROV's") never opens or closes one. The kinds nest (a rule's reason holds
# 'The words "..." mean ...'), so each is matched on its own and only cited spans are kept.
# The words are compared with the claim as printed first (a template prints a quote raw, so a
# path such as C:\temp stays as it is), then with Python's escapes read back (a refusal prints
# a line break as \n).
_QUOTED = re.compile(r'"([^"]+)"|\u201c([^\u201d]+)\u201d')
_SINGLE = re.compile(r"(?<![\w'])'((?:[^'\\]|\\.)+)'(?![\w'])")


def _unrepr(words: str, mark: str) -> str:
    """The words a refusal printed with Python's escapes (\\n for a line break, \\' for a quote
    inside single quotes) as they stand in the claim; words that are not such a literal stay as
    they are."""
    if "\\" not in words or mark not in "'\"":
        return words
    try:
        value = ast.literal_eval(f"{mark}{words}{mark}")
    except (SyntaxError, ValueError):
        return words
    return value if isinstance(value, str) else words


def _fold(text: str) -> str:
    """Case, curly quotes and runs of spaces do not count: a check's search line prints the
    claim's words lowercased."""
    text = text.translate(str.maketrans("\u2018\u2019\u201c\u201d", "''\"\""))
    return " ".join(text.casefold().split())


def _plain(text: str) -> str:
    return e(_COUNT_OP.sub(lambda c: _COUNT_WORD[c[1]] + " ", text))


class Names:
    """Shows a case's ids by name and remembers each name it showed, for the report's key."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        # each id shown, once whatever its case (a check writes acct:item1:telegram:5551234)
        self.used: dict[str, tuple[str, str]] = {}  # lowercased id -> (id, the name shown)
        self._claims: list[str] | None = None
        # the case's account ids, read once and shared with for_claim's copies (_accounts)
        self._account_ids: dict[str, Any] = {}
        # the names the log gives people, read once a line names somebody who left (_who_left)
        self._logged: list[dict[str, str]] = []

    def for_claim(self, claim_text: str, record_texts: Iterable[str] = ()) -> Names:
        """These names, citing quoted words only from this one claim, and from the messages its
        near misses quote (near_miss.record_texts): for the lines that belong to it (its
        assumptions, checks and verdict reasons). The key of names shown stays shared with the
        report."""
        scoped = copy.copy(self)
        scoped._claims = [_fold(claim_text), *(_fold(t) for t in record_texts)]
        return scoped

    def _cited(self, words: str) -> bool:
        """True when the words stand in the claim (for_claim), or else in one of the case's
        claims, verbatim and as whole words: the document's words, not Mabillon's (validation
        run 3, where a claim quoting "It's been deleted." stopped the report). A one-word quote
        counts ('The words "leader" mean ...'), but never inside a longer word ("undeleted")."""
        if self._claims is None:
            try:
                rows = self.conn.execute("SELECT text FROM claims")
                self._claims = [_fold(r[0]) for r in rows]
            except db.OperationalError:  # a table built without claims (tests)
                self._claims = []
        folded = _fold(words)
        if not folded:
            return False
        whole = re.compile(rf"(?<!\w){re.escape(folded)}(?!\w)")
        return any(whole.search(c) for c in self._claims)

    def _account(self, aid: str) -> str:
        row = self.conn.execute(
            "SELECT app, identifier FROM accounts WHERE id = ? COLLATE NOCASE", (aid,)
        ).fetchone()
        if row:
            return f"{row[0]} {row[1]}"
        parts = aid.split(":", 3)
        return f"{parts[2]} {parts[3]}" if len(parts) == 4 else aid

    def _accounts(self) -> tuple[set[str], list[str]]:
        """The case's account ids, lowercased, and those the id pattern stops inside (a space,
        a bracket, a comma or a quote), longest first. Read once per Names."""
        if not self._account_ids:
            ids = [str(i) for (i,) in self.conn.execute("SELECT id FROM accounts")]
            self._account_ids["all"] = {i.lower() for i in ids}
            self._account_ids["cut"] = sorted(
                (i for i in ids if _CUT_AT.search(i)), key=len, reverse=True
            )
        return self._account_ids["all"], self._account_ids["cut"]

    def _whole_account(self, text: str, start: int, token: str) -> str:
        """An account id the case holds that the pattern stops inside, at a space, bracket,
        comma or quote ("acct:ios17:Native Messages:+15639293174", "acct:x:WhatsApp:(919)888-7386",
        "acct:ios15:GroupMe:name:participants:name:DFIR Two|..."): the longest such id written
        here is taken whole (fidelity validation 2026-12-15: the screen cited
        "GroupMe name:participants:name:DFIR" as an account's name)."""
        if not token.lower().startswith("acct:") or self._known(token):
            return token
        for aid in self._accounts()[1]:
            stop = start + len(aid)
            # a held id counts only where the written id ends with it: a longer id written
            # here must not show under a shorter account's name (review of #299)
            if (
                len(aid) > len(token)
                and text[start:stop].lower() == aid.lower()
                and _ID_ENDS.match(text, stop)
            ):
                return text[start:stop]
        return token

    def _known(self, token: str) -> bool:
        return token.lower() in self._accounts()[0]

    def _account_token(self, token: str) -> str:
        """The account ids a match holds. A filler joins an account and the handle the claim
        gave it with a slash ("acct:a13:Instagram:49849116416/This Is DFIRTwo"); the handle is
        the claim's words, not part of the id, unless the case holds an account by that id
        (fidelity validation 2026-12-15: the screen cited "Instagram 49849116416/This")."""
        cut = re.search(r"/(?!acct:)", token, re.IGNORECASE)
        if cut is None or not token.lower().startswith("acct:") or self._known(token):
            return token
        return token[: cut.start()]

    def name(self, token: str) -> str:
        if token.lower().startswith("acct:"):
            ids = re.split(r"/(?=acct:)", token, flags=re.IGNORECASE)
            return " / ".join(dict.fromkeys(self._account(a) for a in ids))
        person = token.lower().startswith("person:")
        sql = (
            "SELECT name FROM persons WHERE id = ? COLLATE NOCASE"
            if person
            else "SELECT label FROM devices WHERE id = ? COLLATE NOCASE"
        )
        row = self.conn.execute(sql, (token,)).fetchone()
        if not row or not row[0]:
            return self._who_left(token) if person else token
        same = (
            "SELECT COUNT(*) FROM persons WHERE name = ?"
            if person
            else "SELECT COUNT(*) FROM devices WHERE label = ?"
        )
        # two people (or phones) the case names alike keep their ids beside the name
        shared = self.conn.execute(same, (row[0],)).fetchone()[0] > 1
        return f"{row[0]} ({token})" if shared else row[0]

    def _who_left(self, token: str) -> str:
        """A person the case no longer has, by the last name its log gives them: a check made for
        a phone's earlier user still names that person (core/identity/phone_users.py). With the
        id beside it when somebody in the case has the same name."""
        if not self._logged:
            named = phone_users.names_given(self.conn)
            self._logged.append({pid.lower(): name for pid, name in named.items()})
        name = self._logged[0].get(token.lower())
        if not name:
            return token
        same = self.conn.execute("SELECT 1 FROM persons WHERE name = ?", (name,)).fetchone()
        return f"{name} ({token})" if same else name

    def html(self, text: str | None) -> str:
        """The text as HTML, each id shown by name with the id in its hover title, the count
        operators (eq, ge, ...) in words, and words it quotes from a claim as cited."""
        return self._quotes(text, self._ids)

    def cite(self, text: str | None) -> str:
        """The text as HTML exactly as written (ids stay ids), with only the words it quotes
        from a claim marked as cited: for the stored reasons under Technical details."""
        return self._quotes(text, e)

    def _quotes(self, text: str | None, rest: Callable[[str], str]) -> str:
        if not text:
            return ""
        cited = sorted(
            (m.start(), -m.end(), m[0], own)
            for pattern in (_QUOTED, _SINGLE)
            for m in pattern.finditer(text)
            if (own := self._own(next(g for g in m.groups() if g), m[0][0])) is not None
        )  # quoted words no claim holds stay Mabillon's own, checked whole
        out, at = [], 0
        for start, neg_end, whole, words in cited:
            if start < at:
                continue  # inside a cited span already kept (the earlier, longer one)
            out += [rest(text[at:start]), e(whole[0]), q(words), e(whole[-1])]
            at = -neg_end
        out.append(rest(text[at:]))
        return "".join(out)

    def _own(self, words: str, mark: str) -> str | None:
        """Quoted words as the claim holds them: as printed, or with Python's escapes read back,
        so a page quotes the document and never the backslash of \\'. None: no claim holds them."""
        return next((w for w in (words, _unrepr(words, mark)) if self._cited(w)), None)

    def _ids(self, text: str) -> str:
        out, at = [], 0
        for m in _CASE_ID.finditer(text):
            if m.start() < at:  # inside an id already shown (one with a space)
                continue
            token = self._account_token(self._whole_account(text, m.start(), m[0]))
            out.append(_plain(text[at : m.start()]))
            shown = self.name(token)
            if shown == token:
                out.append(e(token))
            else:
                self.used.setdefault(token.lower(), (token, shown))
                out.append(f"<span title='{e(token)}'>{q(shown)}</span>")
            at = m.start() + len(token)
        out.append(_plain(text[at:]))
        return "".join(out)

    def key_table(self) -> str:
        """Each name the report showed, with the id it stands for, so a printed copy stays
        traceable. Empty when no id was shown by name."""
        if not self.used:
            return ""
        rows = "".join(
            f'<tr><td>{q(shown)}</td><td class="mono">{e(i)}</td></tr>'
            for i, shown in sorted(self.used.values(), key=lambda v: (v[1].lower(), v[0]))
        )
        return (
            "<h2>Names used in this report</h2><p>Claims, checks and verdict traces name "
            "people, phones and accounts as the case names them. Each name stands for the case "
            "id below, which the rules and the audit log use.</p><table><thead><tr>"
            f"<th>Name</th><th>Case id</th></tr></thead>{rows}</table>"
        )


def plain_ids(conn: sqlite3.Connection, text: str) -> str:
    """One text with the case's ids shown by name (the review screen's helper)."""
    return Names(conn).html(text)
