from __future__ import annotations

import json
import re

from core.claims.whole.claim import Cite
from core.claims.whole.document import Doc
from core.claims.whole.words import locate

GIVES = ("date", "person", "number", "app", "record", "other")


class Cut(dict):
    """An object the answer ends in the middle of."""


def loads(raw: str):
    """The answer's JSON. Marks left unescaped in a string, a fence or words around it, a comma too
    many and an answer that breaks off are read as far as they go; an object that breaks off comes
    back as `Cut`."""
    raw = raw.replace("\ufeff", "")
    starts = [k for k in (raw.find("{"), raw.find("[")) if k >= 0]
    if not starts:
        return None
    body = raw[min(starts) :]
    try:
        return json.JSONDecoder(strict=False).raw_decode(body)[0]
    except ValueError:
        pass
    n = len(body)

    def ws(i):
        while i < n and body[i] in " \t\r\n,":
            i += 1
        return i

    def string(i, key, in_object):
        out = []
        i += 1
        while i < n:
            c = body[i]
            if c == "\\" and i + 1 < n:
                d = body[i + 1]
                if d == "u" and re.match(r"[0-9a-fA-F]{4}", body[i + 2 : i + 6]):
                    out.append(chr(int(body[i + 2 : i + 6], 16)))
                    i += 6
                else:
                    out.append({"n": "\n", "t": "\t", "r": "", "b": "", "f": ""}.get(d, d))
                    i += 2
                continue
            if c == '"':
                rest = body[i + 1 : i + 200]
                if key:
                    ends = re.match(r"\s*:", rest)
                elif in_object:
                    ends = re.match(r'\s*(?:,\s*"[A-Za-z_]\w*"\s*:|,?\s*}|$)', rest)
                else:
                    ends = re.match(r'\s*(?:,\s*["{\[\d]|,?\s*\]|$)', rest)
                if ends:
                    return "".join(out), i + 1, False
            out.append(c)
            i += 1
        return "".join(out), n, True

    def value(i, in_object):
        i = ws(i)
        if i >= n:
            return None, n, True
        c = body[i]
        if c == "{":
            obj, i = {}, i + 1
            while True:
                i = ws(i)
                if i >= n:
                    return Cut(obj), n, True
                if body[i] == "}":
                    return obj, i + 1, False
                if body[i] == '"':
                    k, i, broke = string(i, True, True)
                    m = re.compile(r"\s*:").match(body, i)
                    if broke or not m:
                        return Cut(obj), n if broke else i, True
                    i = m.end()
                else:
                    m = re.compile(r"([A-Za-z_]\w*)\s*:").match(body, i)
                    if not m:
                        return Cut(obj), i + 1, body[i] not in "]}"
                    k, i = m.group(1), m.end()
                v, i, broke = value(i, True)
                if broke:
                    if isinstance(v, (dict, list)):
                        obj[k] = v
                    return Cut(obj), i, True
                obj[k] = v
        if c == "[":
            arr, i = [], i + 1
            while True:
                i = ws(i)
                if i >= n:
                    return arr, n, True
                if body[i] == "]":
                    return arr, i + 1, False
                if body[i] == "}":
                    return arr, i, False
                v, i, broke = value(i, False)
                if v is not None and not (broke and isinstance(v, str)):
                    arr.append(v)
                if broke:
                    return arr, i, True
        if c == '"':
            return string(i, False, in_object)
        m = re.compile(r"[^\s,\]}]+").match(body, i)
        if not m:
            return None, i + 1, False
        w = m.group(0)
        try:
            return json.loads(w), m.end(), False
        except ValueError:
            return w, m.end(), False

    try:
        return value(0, False)[0]
    except RecursionError:
        return None


def many(x) -> list:
    return x if isinstance(x, list) else [] if x is None else [x]


def objects(x) -> list[dict]:
    return [o for o in many(x) if isinstance(o, dict) and not isinstance(o, Cut)]


def text_of(x) -> str:
    return " ".join(x.split()) if isinstance(x, str) else ""


_PIECE = re.compile(r"[Pp]?\s*(\d+)\s*[.:]\s*(\d+)")


def entry_numbers(x, doc: Doc) -> list[int]:
    """ "P20", 20, "P1-P7", ["P1", "P3-P4"]: the entries meant."""
    out: list[int] = []
    for v in many(x):
        if isinstance(v, (int, float)):
            out.append(int(v))
        elif isinstance(v, str):
            for m in re.finditer(
                r"[Pp]?\s*(\d+)(?:\.\d+)?(?:\s*(?:-|–|—|to|through)\s*[Pp]?\s*(\d+)(?:\.\d+)?)?", v
            ):
                a, b = int(m[1]), int(m[2] or m[1])
                out += range(a, min(b, a + 5000) + 1)
    return [i for i in dict.fromkeys(out) if i in doc.entries]


def pieces_of(x, p: int, doc: Doc) -> tuple[list[int], list[tuple[int, int]]]:
    """The pieces of entry p that the answer names, and those of other entries: 2, "2", [2, 3],
    "P20.2", "2-4", "all"."""
    own, other = [], []
    have = len(doc.entries[p].pieces)
    for v in many(x):
        if isinstance(v, bool):
            continue
        if isinstance(v, int):
            own.append(v)
        elif isinstance(v, float):
            own.append(int(str(v).split(".")[1]) if int(v) == p else int(v))
        elif isinstance(v, str):
            if v.strip().lower() in ("all", "*"):
                own += range(1, have + 1)
                continue
            rest = v
            for m in re.finditer(
                r"[Pp]?\s*(\d+)\s*\.\s*(\d+)\s*(?:-|–|—|to)\s*[Pp]?\s*(\d+)\s*\.\s*(\d+)", v
            ):
                if m[1] == m[3] and int(m[1]) in doc.entries:
                    for k in range(int(m[2]), min(int(m[4]), int(m[2]) + 200) + 1):
                        (own.append(k) if int(m[1]) == p else other.append((int(m[1]), k)))
                rest = rest.replace(m[0], " ")
            for m in _PIECE.finditer(rest):
                (own.append(int(m[2])) if int(m[1]) == p else other.append((int(m[1]), int(m[2]))))
            rest = _PIECE.sub(" ", rest)
            for m in re.finditer(r"(?<![\w.])(\d+)(?:\s*(?:-|–|—|to)\s*(\d+))?(?![\w.])", rest):
                own += range(int(m[1]), min(int(m[2] or m[1]), int(m[1]) + 200) + 1)
    own = [n for n in dict.fromkeys(own) if 1 <= n <= have]
    other = [
        (i, n)
        for i, n in dict.fromkeys(other)
        if i in doc.entries and 1 <= n <= len(doc.entries[i].pieces)
    ]
    return own, other


def cite(o: dict, doc: Doc, by: str = "reader") -> Cite | None:
    """A place as the answer gives it, its words cut out of the document. When the words are not in
    the piece it names, they are looked for in that entry and then in the whole document; when they
    are nowhere, the place is the whole piece it names, if there is one."""
    words = text_of(o.get("words"))
    gives = o.get("gives") if o.get("gives") in GIVES else "other"
    at = o.get("at") if o.get("at") is not None else o.get("p", o.get("piece"))
    m = _PIECE.search(str(at)) if at is not None else None
    i, n = (int(m[1]), int(m[2])) if m else (next(iter(entry_numbers(at, doc)), 0), 0)
    if i in doc.entries:
        e = doc.entries[i]
        if words:
            if 1 <= n <= len(e.pieces) and (hit := locate(words, e.piece(n))):
                s = e.pieces[n - 1][0]
                return Cite(i, n, e.text[s + hit[0] : s + hit[1]], gives, by)
            if hit := locate(words, e.text):
                k = next((k for k, (a, b) in enumerate(e.pieces, 1) if a <= hit[0] < b), n or 1)
                return Cite(i, k, e.text[hit[0] : hit[1]], gives, by)
    if len(words) >= 4:
        for j, e in doc.entries.items():
            if hit := locate(words, e.text):
                k = next((k for k, (a, b) in enumerate(e.pieces, 1) if a <= hit[0] < b), 1)
                return Cite(j, k, e.text[hit[0] : hit[1]], gives, by)
    if i in doc.entries and 1 <= n <= len(doc.entries[i].pieces):
        return Cite(i, n, doc.entries[i].piece(n), gives, by)
    return None
