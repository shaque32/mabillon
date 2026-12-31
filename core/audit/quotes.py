"""Verbatim quote check (QuoteVerifier).

A stance label's quote becomes evidence only if it appears, character for character, in the
record's original text: an exact substring, with no normalization of any kind. No case folding,
no whitespace collapsing, no ellipsis stitching, no translation, not even Unicode NFC (an
accent typed as a separate combining mark differs from a precomposed one, and the quote is
discarded). core/audit/invariants.py re-checks the same substring, so a quote that passes here
can never stop the run there.

Three further rules stop a quote that is technically a substring from passing as evidence:
- it must contain at least one letter, digit or emoji (no quoting punctuation or whitespace);
- it must start and end on a word boundary, so "package" cannot be cut out of "packages" and
  "its done" cannot be cut out of "bits done";
- it must cut no number, amount or word short: "meet me at 5" is not what "meet me at 5:30" says,
  nor "I can" what "I can't" says (cuts_short in core/restore/match.py, the exhibits' rule).

Quotes are checked against the original text only. A translation is never citable text.
Contacts, calls and attachments have no words of their own: their text is the line
core.enrich.records renders and the labeler is shown ("Marc Garage: +1...", "outgoing Phone call
from +1... to +1..., duration 84 s"). A quote from such a line must take in a letter or digit of
one of the record's own fields (cites_record). Mabillon's words in the line (" call from ",
", duration ") and its placeholders for a missing field ("(no name)", "unknown",
"(no file name)") cannot verify a quote by themselves.

VERSION is the version of the whole quote check: the text a quote is checked against
(core.enrich.records), the matching and the own-field rule here, and the stored re-check
(core.audit.invariants.quote_is_verbatim). Bump it on any change to which quotes pass. Every
audit run records it (core.pipeline) and the report prints it beside the rule version.
1.2.0 (#76): contacts and calls are checked as the labeler sees them, and a quote of Mabillon's
words or placeholders alone fails.
1.2.1: a record that writes two texts is stored with both, a bar on a line between them: a quote
that takes in any of that line is no quotation of either, and fails.
1.2.2: a quote of emoji alone ('a message saying "👍"') qualifies, whole emoji only. A model's
quote as evidence still has to take in a letter or digit (cites_record).
1.2.3: a quote that cuts a number, an amount or a word of the record short fails.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections.abc import Callable, Iterator, Sequence

from core.enrich import records
from core.restore.match import cuts_short

VERSION = "1.2.3"


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _is_sign(ch: str) -> bool:
    """An emoji or another picture character. U+FFFC and U+FFFD stand for something the export
    did not keep, so they are none."""
    if len(ch) != 1 or ch in "\ufffc\ufffd":
        return False
    return unicodedata.category(ch) == "So" or ch in _OTHER_SIGNS


# Emoji that Unicode files as punctuation or as a mathematical sign, and the key cap of "#".
_OTHER_SIGNS = (
    "\u203c\u2049\u2194\u25fb\u25fc\u25fd\u25fe\u2934\u2935\u3030\u303d\u20e3"
    "\U0001f3fb\U0001f3fc\U0001f3fd\U0001f3fe\U0001f3ff"
)


def searchable(quote: str) -> bool:
    """Whether a quote qualifies for a match: it holds a letter, a digit or an emoji. One of
    punctuation alone ("?", "...") stands in too many records to point at one."""
    return any(ch.isalnum() or _is_sign(ch) for ch in quote)


_FLAG_LETTERS = "".join(chr(c) for c in range(0x1F1E6, 0x1F200))
_SAME_SIGN = "\ufe0f\U0001f3fb\U0001f3fc\U0001f3fd\U0001f3fe\U0001f3ff"  # a style or a skin tone


def _cuts_a_sign(text: str, at: int) -> bool:
    """Whether a match that starts or ends at `at` cuts one emoji in two: one made of several
    joined by U+200D, or half a flag. A skin tone left after the match is the same emoji."""
    after = text[at:].lstrip(_SAME_SIGN) if at < len(text) else ""
    before = text[:at].rstrip(_SAME_SIGN)
    if (before[-1:] == "\u200d" and _is_sign(after[:1])) or (
        after[:1] == "\u200d" and _is_sign(before[-1:])
    ):
        return True
    flags = len(before) - len(before.rstrip(_FLAG_LETTERS))
    return flags % 2 == 1 and after[:1] in set(_FLAG_LETTERS)


def find_quotes(
    quote: str, record_text: str, cuts: Callable[[int, int], bool] | None = None
) -> Iterator[tuple[int, int]]:
    """Every exact, word-aligned match of the quote in record_text that cuts nothing short, as
    (start, end) spans; none if the quote does not qualify. cuts: for a record_text that is a
    folded copy, whether a span of it cuts the text as stored (cuts_short)."""
    if not quote or not record_text:
        return
    q, text = quote, record_text
    if not searchable(q):
        return
    bars = [m.span() for m in re.finditer(re.escape(records.TEXTS_APART), text)]
    start = text.find(q)
    while start != -1:
        end = start + len(q)
        left_ok = start == 0 or not (_is_word_char(text[start - 1]) and _is_word_char(q[0]))
        right_ok = end == len(text) or not (_is_word_char(text[end]) and _is_word_char(q[-1]))
        whole = left_ok and right_ok and not any(start < b and a < end for a, b in bars)
        whole = whole and not (_cuts_a_sign(text, start) or _cuts_a_sign(text, end))
        if whole and not (cuts(start, end) if cuts else cuts_short(text, start, end)):
            yield start, end
        start = text.find(q, start + 1)


def find_quote(quote: str, record_text: str) -> tuple[int, int] | None:
    """Return the (start, end) span of the first exact, word-aligned match in record_text, or
    None if the quote does not qualify."""
    return next(find_quotes(quote, record_text), None)


def verify_quote(quote: str, record_text: str) -> bool:
    """True only if quote appears verbatim in the record's original text (QuoteVerifier)."""
    return find_quote(quote, record_text) is not None


def cites_record(quote: str, record_text: str, own: Sequence[records.Span]) -> bool:
    """True if the quote matches record_text verbatim and word-aligned (find_quotes) at a place
    that takes in a letter or digit of the record's own fields (own: their (start, end) spans in
    record_text). A quote of only Mabillon's words or a placeholder, such as "(no name)", fails.
    Passing here implies passing verify_quote."""
    return any(
        record_text[i].isalnum()
        for start, end in find_quotes(quote, record_text)
        for a, b in own
        for i in range(max(a, start), min(b, end))
    )


def record_text(conn: sqlite3.Connection, record_id: str) -> str | None:
    """The text a quote about this record must appear in: the record as the labeler is shown it
    (core.enrich.records). None for unknown ids."""
    return records.record_text(conn, record_id)


def verify_record_quote(conn: sqlite3.Connection, record_id: str, quote: str) -> bool:
    """The full check on one stored record: verbatim, word-aligned, and citing its own fields."""
    rec = records.get_record(conn, record_id)
    return rec is not None and cites_record(quote, rec.text or "", rec.own)


def create(conn: sqlite3.Connection) -> Callable[[str, str], bool]:
    """Pipeline hook: the QuoteVerifier."""
    return verify_quote
