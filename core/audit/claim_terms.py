"""What a document says its own names stand for: "CW-1 used (646) 555-0104".

A claim may name somebody only by a word of its document. That word reaches a record through the
number, the account or the name that the document gives it, in one sentence, next to it. Near is
not enough: a paragraph that defines three names holds three numbers.

Which of a sentence's values is a label's: the one it is set to from behind ("(646) 555-0104, used
by CW-1", "Ada QUILL (the "BUYER")"), else the first that follows it before another label does.
"""

from __future__ import annotations

import re
from collections.abc import Collection

_SENTENCE = re.compile(
    r"(?<!\b[A-Z])(?<!\bNo)(?<!\bMr)(?<!\bMs)(?<!\bMrs)(?<!\bDr)[.;](?=\s|$)|\n|\):\s"
)
_NUMBER = re.compile(
    r"(?<![\w-])\+?\(?\d(?:[() .-]{0,2}\d){6,14}(?![\w-])|(?<=ending in )\d{3,7}\b"
    r"|(?<=ending with )\d{3,7}\b"
)
_ISO_DAY = re.compile(r"\d{4}-\d\d-\d\d")
_A_LABEL = re.compile(  # another name of the document's own
    r"\b[A-Z]{2,}-\d+\b|\b[Tt]he [\"“]?[A-Z]{3,}\b(?! (?:PHONE|TELEPHONE|DEVICE|ACCOUNT|NUMBER))"
)
_FROM_BEHIND = re.compile(  # what stands between a value and the label it is given to
    # the second of two names in one bracket: Rosa HALE ("HALE" or "SUBJECT-3")
    r"[\"”],? (?:or|and|a/?k/?a) (?:the )?[\"“]"
    r"|[\s,)]*(?:(?:is|was|were|has been|which|that|and|then|also|herein(?:after)?|later) )*"
    r"(?:[\s,)]*[(\"“]+\s*(?:hereinafter )?|(?:(?:known|identified|referred to|described|saved"
    r"|listed) (?:\w+ )?as|as(?= (?:the )?[\"“])|(?:used|operated|held|owned|carried|controlled) by"
    r"|(?:belong(?:s|ed|ing)|assigned|subscribed|registered) to) )(?:the )?[\"“]?"
)
_REACHED = re.compile(  # "CW-1 called (646) 555-0104": the number of the other one
    r"\b(?:call|text|messag|contact|(?:tele)?phon(?=ed|ing)|dial|rang|wrote|sent|spoke|met|told"
    r"|communicat|dealt)\w*\b"
    r"(?!.*\b(?:from|using|number (?:was|is)))",
    re.S,
)
_DESCRIBED = re.compile(  # "a man who bought from Ada QUILL (the "BUYER")": the man, not her
    r"\b(?:an?|another|the) (?:[\w-]+ ){0,2}?(?:individual|person|man|woman|male|female|buyer"
    r"|customer|source|officer|witness) (?:who|that)\b"
    r"(?!.*\b(?:known|identified|named|is|was)\b)[^.;()]*$",
    re.I,
)
_RELATED = re.compile(  # "OTTO is an associate of QUILL": what he is to her is no name of his
    r"(?<!\bname)(?<!\bnames)(?<!\buser) (?:of|for|with|and|from|against) (?:the |an? )?$"
)
_BY_MEANS = re.compile(
    r"(?:(?!\b(?:to|that|who|which|and)\b)[^.;()])*\b(?:using|from) (?:[a-z]+ ){0,4}"
)
_USED = re.compile(r"^\W*(?:\w+ ){0,2}us(?:ed|es|ing) $")
_USED_ONE = re.compile(
    r"[\"”)\s,]*(?:(?:also|then|later|primarily) )?us(?:ed|es) "
    r"(?:(?!(?:to|by|from|and|with whom|who|that)\b)[\w-]+ ){0,10}"
)
_ONE_MORE = re.compile(r"\W*(?:(?:and|or|also|the|later|then|numbers?|telephone|phone)\b\W*)*")
_PERSON = r"(?:[A-Z][\w'’-]*\.? ){1,3}[A-Z][\w'’-]+"


def digits(s: str) -> str:
    return re.sub(r"\D", "", s)[-10:]


def same(a: str, b: str) -> bool:
    """Whether two values are one: a number however it is written, or its last digits."""
    if re.search(r"[^\W\d_]", a + b):
        return a.casefold() == b.casefold()
    x, y = digits(a), digits(b)
    return bool(x and y) and (x.endswith(y) or y.endswith(x))


def _found(label: str, text: str) -> list[re.Match[str]]:
    return [*re.finditer(rf"(?<![\w-]){re.escape(label)}(?![\w-])", text, re.I)]


def given(text: str, label: str, names: Collection[str]) -> list[str]:
    """The number, the account or the name that a text gives a label, sentence by sentence. `names`
    are those the case knows."""
    out: list[str] = []
    for said in _SENTENCE.split(text):
        if _found(label, said):
            out += _in_sentence(said, label, names)
    return list(dict.fromkeys(out))


def _in_sentence(said: str, label: str, names: Collection[str]) -> list[str]:
    mine = [m.span() for m in _found(label, said)]
    known = [n for n in names if not n.isdigit() and n.casefold() != label.casefold()]
    spans = [m.span() for m in _NUMBER.finditer(said) if not _ISO_DAY.fullmatch(m[0])]
    words = [m.span() for n in known if n in said.casefold() for m in _found(n, said)]
    spans += [
        (a, b) for a, b in words
        if not any(x < b and a < y for x, y in mine)
        and not any((x, y) != (a, b) and x <= a and b <= y for x, y in words)
    ]  # fmt: skip
    spans = sorted(set(spans))
    others = [
        m.span() for m in _A_LABEL.finditer(said)
        if not any(x < m.end() and m.start() < y for x, y in (*mine, *spans))
    ]  # fmt: skip
    behind = {}  # each value that a label takes from behind, and that label
    for a, b in (*mine, *others):
        near = [v for v in spans if v[1] <= a]
        if near and _DESCRIBED.search(said[: near[-1][0]]) and said[near[-1][0]].isalpha():
            continue
        if near and _FROM_BEHIND.fullmatch(said[near[-1][1] : a]):
            behind[near[-1]] = (a, b)
    out: list[str] = []
    for a, b in mine:
        if back := next((v for v, at in behind.items() if at == (a, b)), None):
            out.append(said[slice(*back)])
            continue
        # "HALLORAN also used the PREPAID, (312) 555-0199": what he used is no other person
        away = (x for x, _ in others if x >= b and not _USED.search(said[b:x]))
        end = min(away, default=len(said))
        # "Dana SABLE ("SABLE") used (646) 555-0104 (the "BURNER")": the number is of both
        if both := next((v for v in behind if v[0] >= b and v[1] <= end + 1
                         and _USED_ONE.fullmatch(said[b : v[0]])), None):  # fmt: skip
            out.append(said[slice(*both)])
            continue
        after = [v for v in spans if b <= v[0] < end and v not in behind]
        while len(after) > 1 and _REACHED.search(said[b : after[0][0]]) and (
            _BY_MEANS.fullmatch(said[after[0][1] : after[1][0]])
        ):  # fmt: skip
            after = after[1:]  # "CW-1 communicated with QUILL using (646) 555-0104"
            b = after[0][0]
        if after and said[after[0][0]].isalpha() and _RELATED.search(said[b : after[0][0]]):
            continue
        if not after or _REACHED.search(said[b : after[0][0]]):
            continue
        out.append(said[slice(*after[0])])
        for v, w in zip(after, after[1:], strict=False):  # "used ... and later ..."
            if not _ONE_MORE.fullmatch(said[v[1] : w[0]]):
                break
            out.append(said[slice(*w)])
    return out


def names_a_person(text: str, label: str) -> bool:
    """Whether the document says by name whom a label stands for ("SUBJECT-3 is Rosa HALE"), or the
    label is itself somebody's name. A term ("CW-1", "the BUYER") that names nobody is only what
    the document calls a number."""
    at = re.escape(label)
    if re.search(
        rf"(?<![\w-]){at}[\"”)]* ?(?:,|\(|is|was|has been|refers to)\s?(?:(?:later |believed to be"
        rf" |identified as |named |known as |an? (?:man|woman|person) named ))*{_PERSON}",
        text,
    ) or re.search(
        rf"\b{_PERSON}[, ]*(?:\(|(?:also |hereinafter )?(?:known|identified|referred to) as )"
        rf"(?:the )?[\"“]?{at}(?![\w-])",
        text,
    ):  # fmt: skip
        return True
    term = re.search(r"\d", label) or re.search(rf"(?:\b[Tt]he |[\"“]|\bas ){at}(?![\w-])", text)
    return not term


def also_called(text: str, person: str) -> list[str]:
    """The other names in quotes that stand with a person's name in one sentence: "OKAFOR, known
    as "DEZ""."""
    return [
        m[1].strip(" .,") for said in _SENTENCE.split(text) if _found(person, said)
        for m in re.finditer(r"[\"“](?:the )?([^\"“”()]{2,40})[\"”]", said)
    ]  # fmt: skip


_A_THING = r"(?:telephone|phone|cellphone|handset|device|number|account|message|text|call|contact)"
_SAID = re.compile(  # "said telephone", "of said calls": the one named before, and nobody's words
    r"\b(?P<s>[Ss])aid(?= (?:(?:text|telephone|phone|cell(?:ular)?|mobile|target|subject) ){0,2}"
    rf"(?:{_A_THING}(?! (?:calls|texts|messages|numbers|records?|logs?|lines?|service|bills?)\b)"
    r"|user|individual|person|party|conversation|exchange|chat|group|date|day)\b)"
    r"|(?:(?<=^)|(?<=[.;:,] )|(?<=\bof )|(?<=\bto )|(?<=\bfrom )|(?<=\bwith )|(?<=\bin )|(?<=\bby )"
    r"|(?<=\bbetween )|(?<=\bduring ))(?P<t>[Ss])aid(?= (?:(?:text|phone|telephone) )?"
    rf"(?:{_A_THING}|user|individual|person|partie|conversation)s\b)"
)


def the_said(claim: str) -> str:
    """The claim with the "said" that only points back, "said telephone", as "this", so that no
    check reads that somebody spoke; every character keeps its place, and quotes stay."""
    quotes = [m.span() for m in re.finditer(r"[\"“][^\"“”]*[\"”]", claim)]

    def plain(m: re.Match[str]) -> str:
        if any(a < m.start() < b for a, b in quotes):
            return m[0]
        return "This" if (m["s"] or m["t"]) == "S" else "this"

    return _SAID.sub(plain, claim)
