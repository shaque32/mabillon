"""ClaimExtractor: the local model proposes atomic claims; the expert edits the list.

Not on the alpha's critical path: the eval scores gold claims, and the expert can enter or
edit claims by hand. `mabillon claims propose` (core/claims/propose.py) runs it so the expert
starts from a proposed list. Fails closed per claim: a proposed claim is dropped unless it quotes a
span of the paragraph verbatim (line breaks aside, see span_in), every double-quoted span in its
text is in the paragraph as written (quotes_in), and every handle, account, file, label and number
in its text appears in the paragraph as written (anchors_not_in). Any other word in capitals the
paragraph never writes, and any number, date or time it does not write whole (names_not_in), does
not drop the claim: the Set up page marks it and Accept all leaves it to the expert. The model's
type is only a proposal: a claim that rests on something off the phone never keeps a type code
checks alone may settle (core/claims/safe_type.py). When the prompt has a slot for it, the one
earlier place the paragraph points to (core/claims/places.py; for its day, core/claims/days.py)
goes beside it, and a claim may take dates, names and numbers from there exactly as written
(`source`). A paragraph whose whole output is unusable yields no claims and a ClaimDrop, so the CLI
can tell the expert that paragraph needs claims by hand.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from bisect import bisect_left
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr, ValidationError

from core.audit._llm_json import (
    PROMPTS_DIR,
    BadModelOutput,
    CallRecorder,
    JsonModel,
    digit_runs,
    fill_prompt,
    load_prompt,
    model_run_id,
    prompt_version,
    required_placeholders,
    run_json_call,
)
from core.audit._local_model import LocalModel, open_job_run
from core.claims import guard, places, safe_type, written
from core.claims.places import Place
from core.contracts import Claim, ClaimStatus, ClaimType, GovDocParagraph, ModelRun

if TYPE_CHECKING:
    from core.claims.days import DayFinder
    from core.claims.links import LinkFinder
    from core.claims.whole.job import WholeReader

PROMPT_FILE = "claims.md"
PLACEHOLDERS = frozenset({"paragraph"})
PLACE = "place"  # an optional placeholder: the signed v1.1 has none, and no place is then picked
NO_PLACE = "none"
# far past what a paragraph can say (a page of a call table has some 60 rows). Neither model is told
# it (core/llm drops maxItems), and an answer past it is lost whole, so it must not bind.
MAX_CLAIMS_PER_PARAGRAPH = 200
MAX_CLAIM_CHARS = 1500  # v1.1 keeps a message's quote with its parties, app and time

_TYPES = [t.value for t in ClaimType]


_CLAIM_QUOTE = re.compile(r"[\"“”]([^\"“”]+)[\"“”]")
_APOSTROPHES = str.maketrans(
    {"’": "'", "‘": "'", "ʼ": "'", "′": "'", "\u2010": "-", "\u2011": "-", "\u00ad": "-"}
    # marks with no width: they show nothing and would hide where a word goes on
    | dict.fromkeys("\u200b\u200c\u200d\u200e\u200f\u2060\ufeff", "")
)


def _plain(s: str) -> str:
    return " ".join(s.translate(_APOSTROPHES).split())


# other marks that open and close quoted words, read as double quotes so that words in them are
# checked like any others: «...», „...“, 「...」, ＂...＂, ``...''. A lone double prime after a
# digit is seconds of arc or inches, not a quote.
_ODD_MARKS = str.maketrans(dict.fromkeys("«»„‟‹›「」『』＂", '"'))
_TWO_SINGLES = re.compile(r"(?<!\w)(?:``|''|‘‘)([^'`‘’]+)(?:''|’’)")


# double primes in a pair around words (″meet at 9″): the second closes the quote even after a
# digit. One after a digit that stands before the closing mark is inches (″a 24″ screen came″).
_TWO_PRIMES = re.compile(
    r"(?<!\w)″(?=[^\s″])(?:((?:[^″]|(?<=\d)″)*?(?<![\d\s(]))″(?!\w)|([^″]*\d)″(?!\w))"
)


# a word the page parts at a line's end: "counter-" / "feit" ("\x02" is that hyphen as reader
# versions up to govdoc-pdf/5 stored it). No word is longer than about 60 letters, and an
# apostrophe that ends one is a closing quote mark.
_HYPHEN = r"[-\x02\u00ad\u2010\u2011]"
_PARTED = re.compile(
    rf"(?<![^\W_])([^\W_](?:[\w'’-]{{0,60}}\w)?)({_HYPHEN})[ \t]*\n\s*([^\W_](?:[\w'’]*\w)?)"
)


_PART = "\u2060"  # stands for the line break inside a parted word, so the word is one token


def _whole_words(paragraph: str) -> str:
    """The plain paragraph with each word parted at a line's end in one piece."""
    return _plain(_PARTED.sub(rf"\1\2{_PART}\3", paragraph))


def _as_printed(text: str, paragraph: str) -> str:
    """The text with each word the paragraph parts at a line's end parted the same way, however
    the model joined it: "counterfeit" and "counter-feit" are both "counter-" / "feit". Only
    letters are ever joined without the hyphen, never digits."""
    for left, mark, right in dict.fromkeys(_PARTED.findall(paragraph)):
        digits = left[-1].isdigit() or right[0].isdigit()
        joint = rf"{_HYPHEN}\s*" if digits else rf"(?:{_HYPHEN}\s*)?"
        word = rf"(?<![\w-]){re.escape(left)}{joint}{re.escape(right)}(?!\w)"
        text = re.sub(word, lambda _, w=f"{left}{mark}{_PART}{right}": w, text)
    return text


def _with_whole_words(paragraph: str) -> str:
    """The paragraph, and after it each word it parts at a line's end in one piece, with the hyphen
    and, between letters, without: a claim that writes "Snapchat" or "@lena-ost" writes a name the
    paragraph has. An account, an address or a file is given with the hyphen alone: without it
    "@lenaost" is another account, and the page can't say which is meant."""
    out = [paragraph]
    for m in _PARTED.finditer(paragraph):
        left, _, right = m.groups()
        before = re.search(r"\S*$", paragraph[max(0, m.start() - 60) : m.start()])
        after = re.match(r"\S*", paragraph[m.end() : m.end() + 60])
        digits = left[-1].isdigit() or right[0].isdigit()
        head = f"{before[0] if before else ''}{left}"
        tail = f"{right}{after[0] if after else ''}"
        named = _NAMES_ACCOUNT.search(paragraph[max(0, m.start() - 60) : m.start()])
        exact = digits or named or re.search(r"[@_/$#]|\w[.:]\w", f"{head}-{tail}")
        out += [f"{head}{joint}{tail}" for joint in (("-",) if exact else ("-", ""))]
    return "\n.\n".join(dict.fromkeys(out))


def span_pattern(span: str, paragraph: str) -> str:
    """A regular expression for the span's words in the paragraph, any run of white space for
    any other, a word parted at a line's end joined or not. It matches nothing for no words."""

    def words(s: str) -> str:
        return r"\s+".join(map(re.escape, s.split())).replace(_PART, r"[ \t]*\n\s*")

    if not span.split():
        return r"(?!)"
    return "|".join(dict.fromkeys((words(span), words(_as_printed(span, paragraph)))))


def _quote_marks(s: str) -> str:
    s = _TWO_SINGLES.sub(r'"\1"', s.translate(_ODD_MARKS))
    s = _TWO_PRIMES.sub(lambda m: f'"{m[1] or m[2]}"', s)
    return re.sub(r"(?<!\d)″", '"', s).replace("`", "'")


# a single-quoted span of three or more words; an apostrophe inside a word ("REYES's") is
# not a quote mark, so a mark counts only with no letter or digit on its outer side
# an apostrophe between two letters inside the span ("don’t") is part of a word, not a mark
_IN_QUOTE = r"(?:[^'‘’\n]|(?<=\w)['’](?=\w))"
_NO_SPACE = r"(?:[^'‘’\s]|(?<=\w)['’](?=\w))"
_SINGLE_QUOTE = re.compile(  # over two line ends at most, and never tried twice from one mark
    rf"(?<![\w])['‘](?={_NO_SPACE}*\s{_NO_SPACE}*\s)"
    rf"({_IN_QUOTE}*(?:\n{_IN_QUOTE}*){{0,2}})['’](?![\w])"
)
_SHORT_SINGLE = re.compile(rf"(?<![\w])['‘]({_IN_QUOTE}+?)['’](?![\w])")
_DOUBLE_MARKS = re.compile(r"[\"“”]")


# A quote matches by token boundaries, written once (Claude duet reviews on #305, after
# "no" in "not now", "I can" in "I can't", "negotiable" in "non-negotiable" and "5" in "5:30"):
# the paragraph is cut into tokens at white space only, and a quote must start where a token
# starts and end where a token ends. Only sentence punctuation, brackets, quote marks and
# dashes at a token's outer edges may fall outside the quote, so "5:30", "1,000", "2.5",
# "non-negotiable", "can't" and "ok...yes" are each one token and are never cut.
_TOKEN_EDGE = frozenset(".,;:!?…()[]{}<>\"'“”‘’«»`–—―")


def _token_bounds(para: str) -> tuple[set[int], set[int]]:
    """The offsets in the paragraph where a quote may start and where it may end: a token's
    start, or any point in its leading edge punctuation up to its first other character; a
    token's end, or any point in its trailing edge punctuation back to its last other one."""
    starts: set[int] = set()
    ends: set[int] = set()
    for m in re.finditer(r"\S+", para):
        tok, at = m.group(0), m.start()
        lead = len(tok) - len(tok.lstrip("".join(_TOKEN_EDGE)))
        trail = len(tok) - len(tok.rstrip("".join(_TOKEN_EDGE)))
        if lead == len(tok):  # all punctuation: any point in it
            lead, trail = len(tok), len(tok)
        starts.update(range(at, at + lead + 1))
        ends.update(range(m.end() - trail, m.end() + 1))
    return starts, ends


def _quoted_ends(q: str, paragraph: str) -> list[int]:
    """Where a claim's quote ends in the plain paragraph, a word the page parts at a line's end
    read either way (`_as_printed`)."""
    para = _whole_words(paragraph)
    return _quote_ends(_plain(q), para) or _quote_ends(_plain(_as_printed(q, paragraph)), para)


def _quote_ends(q: str, para: str) -> list[int]:
    """Where the quote ends in the (plain) paragraph, each place it stands there whole."""
    starts, ends = _token_bounds(para)
    return [
        i + len(v)
        for v in dict.fromkeys((q, q[:1].swapcase() + q[1:]))
        for i in (m.start() for m in re.finditer(f"(?={re.escape(v)})", para))
        if i in starts and i + len(v) in ends
    ]


def settle_quote_ends(text: str, paragraph: str) -> tuple[str, tuple[str, ...]]:
    """The claim with a full stop or comma that stands just inside a closing quote mark, and is
    not the document's, moved outside it, and the quotes so changed. American typesetting puts
    the claim's own full stop there ('used "lena.ost."'); left in, the quote is not the
    document's words. In the middle of a sentence, or before a mark of the sentence's own, it is
    taken out instead. A quote with any other difference is left as it is, for quotes_in to
    refuse.

    Nothing here can tell a whole message from the start of one ("I did." from "I did not take
    it"), so a claim changed here always waits for the examiner (core/claims/left_out.py)."""
    moved: list[str] = []

    def settle(m: re.Match[str]) -> str:
        whole, words = m.group(0), m.group(1)
        core, mark = words[:-1], words[-1:]
        if mark not in (".", ",") or not core[-1:].isalnum() or _quoted_ends(words, paragraph):
            return whole
        if not _quoted_ends(core, paragraph):
            return whole
        moved.append(core)
        after = m.string[m.end() :]
        if after[:1] in tuple(".,;:!?") or (mark == "." and after.lstrip()[:1].islower()):
            mark = ""  # the sentence has its own mark, or runs on
        return whole[: 1 + len(core)] + whole[-1] + mark

    text = _CLAIM_QUOTE.sub(settle, text)
    # single quotes are looked for outside the double-quoted spans, as quotes_in does
    out, at = [], 0
    for m in _CLAIM_QUOTE.finditer(text):
        out += [_SINGLE_QUOTE.sub(settle, text[at : m.start()]), m.group(0)]
        at = m.end()
    return "".join([*out, _SINGLE_QUOTE.sub(settle, text[at:])]), tuple(moved)


def quotes_in(text: str, paragraph: str) -> bool:
    """True if every quoted span in the claim appears in the paragraph character for character
    and by token boundaries, never cut from inside a white-space-delimited token such as a
    time, number, hyphenated word or contraction (`_token_bounds`) (line breaks, spacing and
    apostrophe style aside, and the case of its first letter, which a claim opening on the
    quote capitalizes): a claim never quotes words the document did not write. Double quotes
    must pair up (an unclosed quote fails), and a single-quoted span of three or more words is
    checked too (a shorter one may be no quote at all: names_not_in marks it)."""
    paragraph = _quote_marks(paragraph)
    text = " ".join(_quote_marks(text).split())
    if len(_DOUBLE_MARKS.findall(text)) % 2:
        return False
    spans = [m.group(1) for m in _CLAIM_QUOTE.finditer(text)]
    spans += [m.group(1) for m in _SINGLE_QUOTE.finditer(_CLAIM_QUOTE.sub(" ", text))]
    return all(_quoted_ends(q, paragraph) for q in spans)


# "@lena.ost", "@north-star", an email address, "$GRaff77", "#general", "u/lena"
_HANDLE = re.compile(
    r"[\w.+-]*\w@[\w-]+(?:\.[\w-]+)*\w|@[\w.-]*\w|(?<!\w)[$#][^\W\d]\w*|(?<![\w/])[ur]/\w[\w-]*"
)
# the guard's, and "north_", "north_lot-ops"
_UNDERSCORED = re.compile(r"(?<!\w)(?=[\w.-]*?_)(?=[_.-]*[^\W_])[\w.-]*[\w]")
# a word with dots inside: a web address, an account or a file of any kind ("t.me/lena", "chat.db")
_DOTTED = re.compile(r"(?<![\w@.])[\w-]+(?:\.[\w-]+)+(?:/[\w./~%?=&-]*\w)?")
# any word in any script, with inner hyphens, apostrophes and dots ("O'Neil", "St.Clair",
# "2Pac"); it is a name when it has an upper-case letter anywhere ("Émile", "Иван", "iMessage")
# or a letter of another alphabet than ours, which may have no upper case ("李雷", "иван")
_WORD = re.compile(r"(?<!\w)(?=\d*[^\W\d_])\w[\w-]*(?:[.'’][^\W\d_][\w-]*)*")
_CLOCK_WORD = re.compile(r"\d*[AP]M")  # "9PM" is a time (core/claims/written.py), not a name
# an account or user name written without "@": "the account zorbax". The word after it is checked
# like a name, unless the claim goes on with a word of its own ("the account that", "belongs")
_ACCOUNT_WORD = (
    r"\b(?:account|username|user name|user|handle|screen name|display name|nickname|alias)"
    r"(?:\s(?:named|called|name|is|was))?\s"
)
_NAMES_ACCOUNT = re.compile(rf"{_ACCOUNT_WORD}\s*[\"“'‘]?$")
_ACCOUNT_NAMED = re.compile(rf"{_ACCOUNT_WORD}([^\W\d_][\w-]*[^\W_])(?=[.,;:)]| and\b|$)")
_OPENS = re.compile(r"(?:^|[.!?:;]\s+)$")
_SENTENCE_START = re.compile(r"(?:^|[.!?:;]\s+|\(\s*)$")
# words a claim may open a sentence with in capitals though its paragraph never writes them;
# any other word opening a sentence is checked like a name ("REYES sent ...")
_OPENERS = frozenset(
    "a an the this that these those it its he she they his her their there here on at in from "
    "to after before during between within over under by with without about approximately "
    "around nearly almost shortly later earlier each all both no none neither either some "
    "several one two three four five six seven eight nine ten of for when while once then also "
    "only every any "
    # closed-class words the re-test of 2026-12-24 showed missing ("According", "Among"), with the
    # rest of their kind; words that are also names or months (Will, May, Per) are left out
    "according among amongst across against along although as because behind beside besides beyond "
    "but despite down except following given if inside into like more most fewer less near off "
    "onto or other others another out outside over past since so such still through throughout "
    "till toward towards under unless until up upon via what where whereas whether which who "
    "whose why how not never however therefore thus and we our you your my just roughly exactly "
    "precisely".split()
)
# words for a kind of record, in the singular and the plural. A closed list: a name is never
# matched by its plural ("William" is not "Williams")
_RECORD_WORDS = (("imessage", "imessages"), ("sms", "smses"), ("text", "texts"))
# a footnote mark set as a superscript character: it is not part of the word before it
_SUPERSCRIPTS = dict.fromkeys(map(ord, "⁰¹²³⁴⁵⁶⁷⁸⁹"), " ")
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u200e\u200f\u2060\ufeff"), "")


def _label_written(label: str, letter: str, plain: str) -> bool:
    """True if the paragraph writes the word and the letter together ("Vehicle C", "vehicle-C"),
    also in a list ("Vehicles B and C"), as whole words. The letter's case counts: "a" is a word."""
    lab = re.escape(_plain(label))
    return (
        re.search(
            rf"(?<![\w-])(?i:{lab}s?)(?:[\s,&-]|\band\b|\bor\b|\b[A-Z]\b)*(?<!\w){letter}(?![\w]|-\w)",
            plain,
        )
        is not None
    )


def _unquoted(text: str) -> str:
    """The claim outside its double quotes, normalized as `_name_texts` says."""
    text = _quote_marks(text).translate(_SUPERSCRIPTS | _ZERO_WIDTH)
    text = " ".join(unicodedata.normalize("NFKC", text).split())
    # a quote's own closing mark still ends the claim's sentence ('wrote "ok?" Later ...')
    return _CLAIM_QUOTE.sub(
        lambda m: " _" + (m.group(1)[-1] if m.group(1)[-1] in ".?!" else "") + " ", text
    )


def _name_texts(text: str, paragraph: str) -> tuple[str, str, str]:
    """Both texts NFKC-normalized with footnote marks set aside: the claim outside its quotes
    (quoted words are left to quotes_in), the paragraph with spacing folded and its parted words in
    one piece beside it, and that casefolded."""
    paragraph = _with_whole_words(paragraph)
    plain = _plain(unicodedata.normalize("NFKC", paragraph.translate(_SUPERSCRIPTS)))
    return _SINGLE_QUOTE.sub(" ", _unquoted(text)), plain, plain.casefold()


def _written(word: str, para: str) -> bool:
    w = _plain(word).casefold()
    forms = next((f for f in _RECORD_WORDS if w in f), (w,))
    return any(re.search(rf"(?<![\w@]){re.escape(f)}(?![\w])", para) for f in forms)


def _name_written(word: str, plain: str, para: str, opens: bool) -> bool:
    """True if the paragraph writes the name: whole, or, for words the claim joined with a hyphen
    ("REYES-owned"), each part that has a capital. A name that opens no sentence is not written by
    a common word in lower case ("Signal" by "the cell signal"), record words aside."""
    parts = [word]
    if "-" in word and not _written(word, para) and not any(ch.isdigit() for ch in word):
        parts = [p for p in word.split("-") if _name_like(p)]
    if not all(_written(p, para) for p in parts):
        return False
    if opens or any(word.casefold() in f for f in _RECORD_WORDS):
        return True
    return all(
        any(
            _name_like(m.group(0))
            for m in re.finditer(rf"(?<![\w@])(?i:{re.escape(p)})(?!\w)", plain)
        )
        for p in map(_plain, parts)
    )


def _account_written(token: str, para: str) -> bool:
    """True if the casefolded paragraph writes the account, address or file whole: "@lena" is not
    written by "@lena.ost", nor "jo@x.com" by "mary.jo@x.com"."""
    t = re.escape(_plain(token).casefold())
    return re.search(rf"(?<![\w@+$#])(?<!\w[.-]){t}(?![\w@]|[.-]\w)", para) is not None


def _dotted_name(s: str) -> bool:
    """A dotted word in lower case that is not an abbreviation ("a.m.", "e.g.") or a number; one
    with a capital is checked as a name."""
    parts = [p.strip("-") for p in s.split("/")[0].split(".")]
    return (
        s == s.lower()
        and all(any(ch.isalpha() for ch in p) for p in parts)
        and any(len(p) > 1 for p in parts)
    )


def _anchors_and_rest(text: str, para: str) -> tuple[list[str], str]:
    """Every token the Accept all guard counts as an account or file anchor that the paragraph
    does not write, and the claim with those tokens blanked."""
    out: list[str] = []
    rest = text

    # the guard's own patterns, so the two cannot drift apart ("northstar_ops", "dave_92"), plus
    # dotted handles; a document label with no lower-case letter ("TARGET_PHONE") is checked as a
    # name (each checked token is blanked before the next pattern runs, so a file name's stem is
    # not read again as an account)
    def no_label(s: str) -> bool:
        return not guard._labels_only(s)

    for pat, is_name in (
        (_HANDLE, lambda _: True),
        (guard._FILE, no_label),
        (_UNDERSCORED, lambda s: any("_" in p and no_label(p) for p in re.split("[.-]", s))),
        (guard._ACCOUNT, no_label),
        (_DOTTED, _dotted_name),
    ):
        for m in pat.finditer(rest):
            if is_name(m.group(0)) and not _account_written(m.group(0), para):
                out.append(m.group(0))
        rest = pat.sub(lambda m: " " if is_name(m.group(0)) else m.group(0), rest)  # noqa: B023
    return out, rest


def _name_like(word: str) -> bool:
    return any(
        ch.isupper() or (ch.isalpha() and not unicodedata.name(ch, "").startswith("LATIN"))
        for ch in word
    )


def _capital_words(rest: str) -> list[tuple[str, int]]:
    """Each word that may be a name (_WORD), without a possessive, and where."""
    words = (
        (re.sub(r"['’]s$", "", m.group(0)).rstrip("."), m.start()) for m in _WORD.finditer(rest)
    )
    return [(w, at) for w, at in words if _name_like(w) and not _CLOCK_WORD.fullmatch(w)]


def _labels(rest: str, plain: str) -> tuple[list[str], list[str], str]:
    """The labels the claim writes and the paragraph does not ("Phone C", "Item 2", "Vehicle B"):
    those that drop the claim, those that only mark it because they may be no label at all ("the
    phone 3 times", "Phone I", "via X" where the paragraph has "on X"), and the claim with the
    labels blanked."""
    drop: list[str] = []
    mark: list[str] = []
    have = {key for *_, key in written.labels(plain)}
    for noun, k, key in written.labels(rest):
        if key in have:
            continue
        a_count = noun.islower() and re.search(rf"{noun}s?[\s-]+{k}\s+[a-z]", rest)
        (mark if k == "I" or a_count or k.islower() else drop).append(f"{noun} {k}")
    rest = written.LABEL.sub(" _ ", rest)
    judged = rest
    for word, at in _capital_words(rest):
        if len(word) != 1 or not word.isascii():
            continue
        # a one-letter label is checked with the word before it, so a wrong letter is never matched
        # by the article "a" or another phone's letter (Claude duet review on 1c36772); "I" and a
        # sentence-opening "A" are words
        if word == "I" or (word == "A" and _SENTENCE_START.search(rest[:at])):
            continue
        before = re.search(
            r"([^\W\d_][\w'’-]*?)(?:s\s+(?:[A-Z]\b(?:\s|,|&|\band\b|\bor\b)+)+|[\s-]+)$", rest[:at]
        )
        alone = re.search(rf"(?<!\w){word}(?!\w)", plain) is not None
        if before is None:
            if not alone:
                drop.append(word)
        elif not _label_written(before.group(1), word, plain):
            weak = alone and before.group(1).casefold() in _OPENERS
            (mark if weak else drop).append(f"{before.group(1)} {word}")
        else:  # "Vehicle B" is written by "Vehicles A and B": Vehicle is no name of its own
            judged = judged[: before.start(1)] + "_" * (at - before.start(1)) + judged[at:]
    return drop, mark, judged


# a word the page breaks is taken for plain English only when it is built like one ("infor-" /
# "mation"), or is broken right after a word that makes compounds ("co-" / "conspirator"): a list
# of the words that stand near an account name never ends
_COMPOUND = re.compile(
    r"(?:co|non|ex|self|well|pre|post|anti|multi|inter|under|over|counter|trans|tele|photo|sub"
    r"|text|follow|check|long|short|high|low|full|part)-?\ue000[a-z\ue000-]{2,}"
)
_NO_ENDING = re.compile(r"(?:[kwr]ings?|b?red|fred|ted|ned|reed|ly)$")  # "dark-" / "king"
_ENGLISH_END = re.compile(
    r"[a-z]{3,}(?:ing|ings|ed|ly|tions?|sions?|ments?|ness|able|ible|ity|ies|ences?|ances?|ous"
    r"|ive|ful|less|ages?|ures?|ates?|ators?|graphs?|phones?|ical)"
)
# ... and not even then near a word that may name an account, or an app
_ACCOUNTS = (
    r"(?:accounts?|users?|user\s?names?|handles?|(?:screen|display|user|nick)[\s-]?names?"
    r"|alias(?:es)?|monikers?|profiles?|pages?|channels?|log[\s-]?ins?|contacts?|e-?mails?)"
)
_NEAR_ACCOUNT = re.compile(
    rf"@|\b(?i:{_ACCOUNTS}|apps?|named|known\s+as|a\.?k\.?a|{written.APP_NAMES})\b"
    # an app of any other name: "on Venmo", "via Google Voice"
    r"|\b(?i:on|via|over|through|using|used|by)\s+"
    r"(?!(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*\b)"
    r"[A-Z]\w"
)
_BEFORE_ACCOUNT = re.compile(rf"(?:\b{_ACCOUNTS}\b[^.;!?]{{0,25}}|\"|(?<!\w)')$", re.IGNORECASE)
_AFTER_ACCOUNT = re.compile(rf"(?:'s)?\"?\s+{_ACCOUNTS}\b", re.IGNORECASE)
_BREAK_IN_WORD = re.compile(r"(?<=\w)[-\x02][ \t]*\n\s*(?=\w)")
_BROKEN = "\ue000"  # stands for such a break
_TOKEN = re.compile(rf"[@$#]?[^\W_](?:[\w.@+'{_BROKEN}-]*\w)?|[@$#]?_+\w[\w.@+'{_BROKEN}-]*")


def _tokens(text: str) -> list[tuple[str, int]]:
    """The text's words and where each stands, a possessive "'s" cut off."""
    return [(re.sub(r"'[sS]$", "", m.group(0)), m.start()) for m in _TOKEN.finditer(text)]


def _broken_marked(text: str) -> str:
    text = _quote_marks(text.translate(_SUPERSCRIPTS).translate(_APOSTROPHES))
    # a dash typed as two hyphens parts two words
    return re.sub(r"--+", " \u2014 ", _BREAK_IN_WORD.sub(_BROKEN, text))


def whole_words(text: str) -> frozenset[str]:
    """Each word the text writes whole, not broken across a line, as it is written."""
    return frozenset(w for w, _ in _tokens(_broken_marked(text)) if _BROKEN not in w)


def _names_account(text: str, word: str, at: int) -> bool:
    """True if the word at that place of the text is given as an account."""
    return (
        word[0] in "@$#"
        or _BEFORE_ACCOUNT.search(text[max(0, at - 60) : at]) is not None
        or _AFTER_ACCOUNT.match(text, at + len(word)) is not None
    )


def broken_words(
    text: str, given: Sequence[str], in_document: Callable[[], frozenset[str]]
) -> list[str]:
    """The claim's words that its paragraph (or a place sent with it, `given`) breaks across a
    line, for the examiner to check on the page: from "lena-" / "ost" nobody can say whether the
    name is "lena-ost" or "lenaost", and "lena" or "ost" alone is neither.

    A word is let through when it also stands whole elsewhere in the document (`whole_words`) in
    just that form (one of its parts: in the paragraph itself), or when it is built like a plain
    English word and nothing near speaks of an account or an app."""

    def key(s: str) -> str:
        return re.sub(r"[\W_]", "", s).casefold()

    text = _broken_marked(_plain(text))
    said = _tokens(text)
    out: list[str] = []
    for source_text in given:
        read = _broken_marked(source_text)
        if _BROKEN not in read:
            continue
        stands: dict[str, list[int]] = {}
        # by form: the word, the name in it, where it stands, and if the form is the whole name
        breaks: dict[str, list[tuple[str, str, int, bool]]] = {}
        for token, at in _tokens(read):
            parts = token.split(_BROKEN)
            if len(parts) == 1:
                stands.setdefault(token, []).append(at)
            elif re.search(r"[^\W\d_]", token):  # digits are given with their hyphen alone
                # "ost.He" is the end of a sentence with no space after it, "ost3" may hold a
                # footnote's number, and "ost-registered" goes on after the name
                bare = re.sub(r"^.*\.(?=[^.]*\ue000)|(?<=\w)\.[^\ue000]*$", "", token)
                unnumbered = re.sub(r"(?<=[^\W\d_])\d{1,2}$", "", bare)
                core = re.sub(r"^[^\ue000]*-(?=[^-\ue000]+\ue000)|-[^\ue000]*$", "", unnumbered)
                for form in {*map(key, (token, bare, unnumbered, core))}:
                    breaks.setdefault(form, []).append((token, core, at, True))
                halves = [
                    half
                    for i in range(1, min(len(parts), 5))  # no real word is broken more often
                    for half in ("".join(parts[:i]), "".join(parts[i:]))
                ]
                for half in {*map(key, halves)}:
                    breaks.setdefault(half, []).append((token, core, at, False))
        near: list[int] | None = None  # where the text speaks of an account or an app
        for word, where in dict.fromkeys(said):
            if not (found := breaks.get(key(word))):
                continue
            if near is None:
                near = [m.start() for m in _NEAR_ACCOUNT.finditer(read)]
            named = _names_account(text, word, where)
            here = stands.get(word, [])
            known = {
                True: bool(here) or word in in_document(),
                False: bool(here)
                and (not named or any(_names_account(read, word, i) for i in here)),
            }
            for token, core, at, whole in found:
                compound = _COMPOUND.fullmatch(core)
                if known[whole] or (
                    not whole and not named and (compound or word.casefold() in _OPENERS)
                ):
                    continue
                english = compound or (
                    _ENGLISH_END.fullmatch(core.replace(_BROKEN, ""))
                    and not _NO_ENDING.match(core.split(_BROKEN)[-1])
                )
                i = bisect_left(near, at - 200)
                if named or not english or (i < len(near) and near[i] < at + len(token) + 200):
                    out.append(word)
                    break
    return list(dict.fromkeys(out))


def anchors_not_in(text: str, paragraph: str) -> list[str]:
    """What a claim names a record, account or phone by that its paragraph never writes:
    handles, email and web addresses, underscore accounts and file names (every account or file
    anchor the Accept all guard counts), whole, and a phone or item label with its letter or
    number ("Phone C", "Item 2"). Compared case-insensitively with spacing folded; quoted
    words are left to quotes_in. A claim with one is dropped (Grok review of #305, rounds 1 and 2:
    an invented one passed extraction and the Accept all guard)."""
    text, plain, para = _name_texts(text, paragraph)
    out, rest = _anchors_and_rest(text, para)
    defined = written.defined_labels(unicodedata.normalize("NFKC", paragraph))
    return list(dict.fromkeys([*out, *(x for x in _labels(rest, plain)[0] if x not in defined)]))


def names_not_in(text: str, paragraph: str) -> list[str]:
    """What else a claim writes and its paragraph does not, for the expert to look at:

    - words with an upper-case letter, or in a script that has none (people, apps, phones, months:
      "REYES", "Émile", "Иван", "李雷", "iMessage"), also at the start of a sentence unless the
      word is a common opener ("On", "According", "After");
    - numbers, dates, times, telephone numbers and labels whose digits all stand somewhere in the
      paragraph but not together, and numbers in words (core/claims/written.py);
    - one or two words in single quotes.

    Quoted words and what `anchors_not_in` checks aside. A capital is a weak sign of a name, so
    such a claim is not dropped: in the 2026-12-15 runs and the re-test of 2026-12-24 that never
    caught an invented name and lost true claims. The Set up page marks the claim with the words,
    and Accept all leaves it to the expert (core/claims/left_out.py)."""
    text_out, plain, para = _name_texts(text, paragraph)
    _, rest = _anchors_and_rest(text_out, para)
    _, weak, rest = _labels(rest, plain)
    names = [
        word
        for word, at in _capital_words(rest)
        if (len(word) > 1 or not word.isascii())
        and not (word.casefold() in _OPENERS and _SENTENCE_START.search(rest[:at]))
        and not written.month_written(word, plain)
        and not _name_written(word, plain, para, _OPENS.search(rest[:at]) is not None)
    ]
    quoted = [m.group(1) for m in _SHORT_SINGLE.finditer(_unquoted(text))]
    raised = [ch for ch in text if ord(ch) in _SUPERSCRIPTS and ch not in paragraph]
    return list(
        dict.fromkeys(
            [
                *names,
                *weak,
                *(
                    m.group(1)
                    for m in _ACCOUNT_NAMED.finditer(rest)
                    if not _account_written(m[1], para)
                ),
                *written.unwritten_values(rest, plain),
                *(q for q in quoted if not _quoted_ends(q, _quote_marks(paragraph))),
                *raised,
            ]
        )
    )


def span_in(span: str, paragraph: str) -> bool:
    """True if the span's words appear in the paragraph in order, character for character,
    with any run of whitespace in one matching any run in the other. A paragraph read from a PDF
    keeps the page's line breaks, and a model copying a span across one writes a space. The
    span only locates the claim; it is never stored or cited as evidence. A word the page parts at
    a line's end may be joined (`span_pattern`)."""
    return re.search(span_pattern(span, paragraph), paragraph) is not None


_BREAK = "\n\u241e\n"  # no quote or number runs across it


def source(paragraph: str, sent: Sequence[Place]) -> str:
    """The document's words a claim's names, numbers and dates may come from."""
    return _BREAK.join([paragraph, *(p.words for p in sent)])


def quotable(paragraph: str, sent: Sequence[Place]) -> str:
    """The document's words a claim may quote: the paragraph's and those of each place sent, but of
    a sentence sent for its date only when the paragraph names its record by the time ("the
    9:15 p.m. message")."""
    ok = [p for p in sent if p.kind != "date" or places.names_a_record_of(paragraph, p.words)]
    return source(paragraph, ok)


def day_only(paragraph: str, sent: Sequence[Place]) -> str:
    """As `source`, but of a sentence sent for its day the day alone, unless the paragraph names
    its record: what else it says is of another record, and a claim that takes it is marked."""
    said = [
        p.words if p.kind != "date" or places.names_a_record_of(paragraph, p.words) else p.day
        for p in sent
    ]
    return _BREAK.join([paragraph, *said])


def _day_from(text: str, paragraph: str, p: Place) -> bool:
    """True when a date the claim gives as its own is the place's and no date of the paragraph's
    own, though it may stand there in a quoted message."""
    if p.kind != "date":
        return False
    own, given = places._days(paragraph), places._days(p.day)
    mine = [d for d in places._days(text) if not any(places._same(d.key, k.key) for k in own)]
    return any(places._same(d.key, g.key) for d in mine for g in given)


def _not_in(text: str, paragraph: str, quoted: str) -> set[str]:
    out = {*anchors_not_in(text, paragraph), *names_not_in(text, paragraph)}
    out |= digit_runs(written.without_worded_numbers(text, paragraph)) - digit_runs(paragraph)
    return out if quotes_in(text, quoted) else out | {'"'}


def takes_from(text: str, paragraph: str, sent: Sequence[Place]) -> tuple[Place, ...]:
    """Each place that writes something the claim says and its paragraph does not; a sentence sent
    twice, for its date and for a record, once."""
    own = _not_in(text, paragraph, paragraph) if sent else set()
    used = [
        p
        for p in sent
        if own - _not_in(text, source(paragraph, [p]), quotable(paragraph, [p]))
        or _day_from(text, paragraph, p)
    ]
    linked = {(p.paragraph_id, p.spans) for p in used if p.kind != "date"}
    return tuple(p for p in used if p.kind != "date" or (p.paragraph_id, p.spans) not in linked)


CLAIMS_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "maxItems": MAX_CLAIMS_PER_PARAGRAPH,
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "minLength": 1, "maxLength": MAX_CLAIM_CHARS},
                    "claim_type": {"type": "string", "enum": _TYPES},
                    "span": {"type": "string", "minLength": 1},
                },
                "required": ["text", "claim_type", "span"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["claims"],
    "additionalProperties": False,
}


class _ClaimOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: StrictStr = Field(min_length=1, max_length=MAX_CLAIM_CHARS)
    claim_type: Literal[
        "communication",
        "identity",
        "timing",
        "content_meaning",
        "count",
        "absence",
        "role",
        "event",
    ]
    span: StrictStr = Field(min_length=1)


class _ClaimsOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claims: list[dict[str, object]] = Field(max_length=MAX_CLAIMS_PER_PARAGRAPH)


def _validate_list(obj: dict[str, object]) -> list[dict[str, object]]:
    try:
        return _ClaimsOut.model_validate(obj).claims
    except ValidationError as e:
        raise BadModelOutput(f"wrong shape: {e.errors(include_url=False)}", None) from None


@dataclass(frozen=True)
class ClaimDrop:
    paragraph_id: str
    index: int | None  # position in the model's list; None if the whole output was dropped
    reason: str
    model_call_id: str | None  # the recorded call holding the raw output


@dataclass(frozen=True)
class Retype:
    """A claim whose type code changed, away from the types checks alone may settle."""

    claim_id: str
    was: ClaimType  # the model's
    now: ClaimType
    words: str  # the claim's own words that no phone record settles


@dataclass(frozen=True)
class QuoteEnd:
    """A claim whose quote ended in a full stop or comma the document does not have there, which
    code moved out of the quote (settle_quote_ends)."""

    paragraph_id: str
    text: str  # the claim as kept
    model_text: str  # as the model wrote it
    quotes: tuple[str, ...]  # the words of each quote changed


class LocalClaimExtractor:
    """Implements core.contracts.ClaimExtractor on a local JsonModel."""

    def __init__(
        self,
        model: JsonModel,
        *,
        template: str | None = None,
        prompts_dir: Path = PROMPTS_DIR,
        recorder: CallRecorder | None = None,
    ) -> None:
        self.model = model
        self.template = template if template is not None else load_prompt(PROMPT_FILE, prompts_dir)
        missing = PLACEHOLDERS - required_placeholders(self.template)
        if missing:
            raise ValueError(f"claims prompt lacks placeholders: {sorted(missing)}")
        self.prompt_version = prompt_version(self.template)
        self.drops: list[ClaimDrop] = []
        self.retypes: list[Retype] = []
        self.quote_ends: list[QuoteEnd] = []
        self.takes_place = PLACE in required_placeholders(self.template)
        self.places: dict[str, tuple[Place, ...]] = {}  # by paragraph id: what was sent beside it
        # a paragraph's day from an earlier one (core/claims/days.py); None in the app
        self.day_finder: DayFinder | None = None
        self.link_finder: LinkFinder | None = None
        # reads a document whole instead (core/claims/whole/job.py); None in the app
        self.whole: WholeReader | None = None
        # the labels the whole document defines (safe_type.defined_labels); propose_claims sets them
        self.labels: frozenset[str] = frozenset()
        self.recorder = recorder if recorder is not None else CallRecorder()
        self.model_runs: tuple[ModelRun, ...] = ()  # set by create(); propose stores them

    def extract(self, paragraphs: list[GovDocParagraph]) -> list[Claim]:
        self.labels = safe_type.defined_labels(p.text for p in paragraphs)
        claims: list[Claim] = []
        for p in paragraphs:
            claims.extend(self.extract_paragraph(p, paragraphs))
        return claims

    def _sent(self, own: GovDocParagraph, doc: Sequence[GovDocParagraph]) -> tuple[Place, ...]:
        """The earlier places that go beside the paragraph: at most one that code picked or that
        gives its day, then those its words point back to."""
        day = self.day_finder.day(own, doc) if self.day_finder else None
        first = places.pick(own, doc, day)
        out = [first] if first else []
        for link in self.link_finder.places(own, doc) if self.link_finder else ():
            out.append(link)
            if link.kind == "record" and self.day_finder and not places._days(link.words):
                # the record's own paragraph has its day from an earlier one
                there = next(p for p in doc if p.id == link.paragraph_id)
                if its := self.day_finder.day(there, doc):
                    out.append(replace(its, kind="record", said=link.said))
        return tuple(out)

    def extract_paragraph(
        self, paragraph: GovDocParagraph, doc: Sequence[GovDocParagraph] = ()
    ) -> list[Claim]:
        """The claims the model proposes for one paragraph that pass the checks. `doc` is the
        whole document, where the earlier place is looked for."""
        if not paragraph.text.strip():
            return []
        run_id = model_run_id(self.model)
        if run_id is None:
            self.drops.append(ClaimDrop(paragraph.id, None, "model has no run id", None))
            return []
        values = {"paragraph": paragraph.text}
        sent: tuple[Place, ...] = ()
        if self.takes_place:
            sent = self._sent(paragraph, doc)
            values[PLACE] = places.shown(sent) if sent else NO_PLACE
        if sent:
            self.places[paragraph.id] = sent
        written_in, may_quote = source(paragraph.text, sent), quotable(paragraph.text, sent)
        prompt = fill_prompt(self.template, values)
        try:
            items, call = run_json_call(
                self.model,
                self.recorder,
                run_id,
                (paragraph.id,),
                prompt,
                CLAIMS_SCHEMA,
                _validate_list,
            )
        except BadModelOutput as e:
            call_id = e.call.id if e.call is not None else None
            self.drops.append(ClaimDrop(paragraph.id, None, e.reason, call_id))
            return []

        out: list[Claim] = []
        seen: set[str] = set()
        for i, item in enumerate(items):
            try:
                c = _ClaimOut.model_validate(item)
            except ValidationError as e:
                self.drops.append(
                    ClaimDrop(paragraph.id, i, f"wrong shape: {e.error_count()} errors", call.id)
                )
                continue
            text = c.text.strip()
            if not text:
                self.drops.append(ClaimDrop(paragraph.id, i, "empty claim text", call.id))
                continue
            if not span_in(c.span, paragraph.text):
                self.drops.append(
                    ClaimDrop(paragraph.id, i, "span not verbatim in paragraph", call.id)
                )
                continue
            text, ended = settle_quote_ends(model_text := text, may_quote)
            if not quotes_in(text, may_quote):
                self.drops.append(
                    ClaimDrop(paragraph.id, i, "quote not verbatim in paragraph", call.id)
                )
                continue
            missing = anchors_not_in(text, written_in)
            if self.takes_place:
                missing += written.apps_not_in(_unquoted(text), _with_whole_words(written_in))
            if missing:
                reason = f"name not in paragraph: {missing[:5]}"
                self.drops.append(ClaimDrop(paragraph.id, i, reason, call.id))
                continue
            shown = written.without_worded_numbers(text, written_in)
            invented = digit_runs(written.without_row_numbers(shown, paragraph.text))
            invented -= digit_runs(written_in)
            if not invented and sent:
                invented = set(places.stray_days(text, paragraph.text, sent))
            if invented:
                reason = f"numbers not in paragraph: {sorted(invented)}"
                self.drops.append(ClaimDrop(paragraph.id, i, reason, call.id))
                continue
            if text in seen:
                self.drops.append(ClaimDrop(paragraph.id, i, "duplicate claim", call.id))
                continue
            seen.add(text)
            if ended:
                self.quote_ends.append(QuoteEnd(paragraph.id, text, model_text, ended))
            claim_id, kind = f"claim:{paragraph.id}:{len(out) + 1}", ClaimType(c.claim_type)
            if (moved := safe_type.rests_outside(text, kind, self.labels)) is not None:
                self.retypes.append(Retype(claim_id, kind, *moved))
                kind = moved[0]
            out.append(
                Claim(
                    id=claim_id,
                    paragraph_id=paragraph.id,
                    text=text,
                    claim_type=kind,
                    status=ClaimStatus.PROPOSED,
                    model_run_id=run_id,
                )
            )
        return out


def create(
    conn: sqlite3.Connection,
    *,
    model: LocalModel | None = None,
    reuse: bool = True,
    cloud: Any = None,
    cloud_model: Any = None,
) -> LocalClaimExtractor:
    """The product's claim extractor: the signed claims prompt and the case's model
    (core/audit/_local_model.py): the configured local model, or with `cloud` (or a stand-in
    `cloud_model`) the cloud model of a case that opted in. Raises if the signed prompt or the
    model config is missing. Its ModelRun is in `model_runs`; core/claims/propose.py stores it
    with the calls."""
    template = load_prompt(PROMPT_FILE)
    opened = open_job_run(
        conn,
        "claims",
        template,
        model=model,
        cloud=cloud,
        cloud_model=cloud_model,
        schema=CLAIMS_SCHEMA,
        reuse=reuse,
    )
    extractor = LocalClaimExtractor(opened.port, template=template, recorder=opened.recorder)
    extractor.model_runs = (opened.run,)
    if extractor.takes_place:
        from core.claims import days  # noqa: PLC0415 - it reads this module

        extractor.day_finder = days.create(conn, reuse=reuse, cloud=cloud, cloud_model=cloud_model)
    from core.claims.whole import job as whole  # noqa: PLC0415 - it reads this module

    extractor.whole = whole.create(conn, reuse=reuse, cloud=cloud, cloud_model=cloud_model)
    return extractor
