"""What a page does to its words and what its buttons send: nothing hidden, struck out or written by
the style sheet, a verdict in its own colour, and every form about the claim it stands on.

Part of the citation tracer (read_words.py uses it); imports nothing from core/ or ui/ on purpose.
The other checks read a page's text, and a text can be right while a person sees something else.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit

from eval.fidelity.page_tree import Node

if TYPE_CHECKING:
    from eval.fidelity.read_words import PageReader

_CODE_AT = Path(__file__).resolve().parents[2] / "core"


def _version(file: str, name: str) -> str:
    """A version as its own source writes it: read as text, for the tracer runs none of it."""
    m = re.search(rf'^{name} = "([\d.]+)"$', (_CODE_AT / file).read_text("utf-8"), re.M)
    return m[1] if m else "?"


# the versions a report names, which no record of the case holds: the report's, and that of the
# code that finds the other explanations
VERSIONS = (
    _version("report/html.py", "REPORT_VERSION"),
    _version("hypotheses/explain.py", "VERSION"),
)
# what checks an answer of the claim search: one that another version of it took may be refused now
ANSWER_CHECKS = {
    "claim_answer": _version("audit/claim_answer.py", "VERSION"),
    "claim_search": _version("audit/claim_search.py", "VERSION"),
    "record_search": _version("audit/record_search.py", "VERSION"),
}
VERDICTS = {"v-con": "contradicted", "v-unp": "unproven"} | dict.fromkeys(
    ("v-sup", "v-supai", "v-supchk", "v-supcou"), "supported"
)
STRUCK = ("s", "strike", "del", "marquee", "blink")
_CONTENT = re.compile(r"content\s*:((?:\"[^\"]*\"|'[^']*'|[^;}\"'])*)", re.I)
_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_CODE = re.compile(r"\\([0-9a-f]{1,6})\s?", re.I)  # a character a style sheet gives by its number
_VERDICT = re.compile(r"\b(supported|contradicted|unproven)\b", re.I)
WRITTEN = frozenset({"Phone records"})  # the Timeline's label for its second column, on a phone
# what only a screen reader says: a name for what stands beside it, the end of a link or the
# words of a control, never a line of its own
ASIDE = re.compile(
    r":.*|Next item|Previous item|Verdict|Why|page \d+, paragraphs? .*|Done|gaps?|for\b.*"
    r"|Find a claim by its name or wording",
    re.S,
)


def marks(r: PageReader, page: str) -> None:
    for n in r.root.all():
        _seen(r, n)
        if n.classes & VERDICTS.keys():
            _colour(r, n)
    _sheet(r, page)
    for form in r.root.find("form"):
        _form(r, form)
    named = {n.attrs["id"] for n in r.root.all() if "id" in n.attrs}
    for a in r.root.find("a"):
        _link(r, a, named)


def _seen(r: PageReader, n: Node) -> None:
    """Every word of a page is there to be seen as it stands: no page of Mabillon's styles or hides
    an element of its own."""
    if "style" in n.attrs or "hidden" in n.attrs or n.tag in STRUCK:
        r.fault("wrong text", n, r.said(n) or n.tag, "words nothing on the page changes")
    elif "vh" in n.classes and n.tag != "button":  # for a screen reader alone
        said = r.said(n)
        if n.tag != "thead" and not ASIDE.fullmatch(said):
            r.fault("wrong text", n, said, "words that everybody sees")


def _sheet(r: PageReader, page: str) -> None:
    """One style sheet for the app's pages and one for the report, and one label in it."""
    sheets = re.findall(r"<style\b.*?</style>", page, re.S)
    own = hashlib.sha256("".join(sheets).encode()).hexdigest()
    first = r.sheets.setdefault("report" if r.kind == "report" else "app", own)
    if own != first or len(sheets) != 1:
        r.fault("wrong text", r.root, "another style sheet", "the one the other pages have")
    for m in _CONTENT.finditer(_COMMENT.sub("", "".join(sheets))):
        for text in re.findall(r"[\"']([^\"']*)[\"']", m[1]):
            said = _CODE.sub(lambda x: chr(int(x[1], 16)), text)
            if any(x.isalnum() for x in said) and said not in WRITTEN:
                r.fault("wrong text", r.root, said, "a style sheet that writes no words")


def _colour(r: PageReader, n: Node) -> None:
    """A verdict's colour is the one of the verdict it says, by its words or its title."""
    said = _VERDICT.search(f"{r.said(n)} {n.attrs.get('title', '')}")
    of = {VERDICTS[c] for c in n.classes & VERDICTS.keys()}
    if said is not None and of != {said[1].lower()}:
        r.fault("wrong text", n, f"{said[0]} in the colour of {' and '.join(sorted(of))}", said[0])


def _form(r: PageReader, form: Node) -> None:
    """What a button sends is about this claim, and nothing is chosen before the person chooses."""
    sent: dict[str, list[str]] = {}
    for x in form.find("input"):
        if x.attrs.get("type") == "hidden":
            sent.setdefault(x.attrs.get("name", ""), []).append(x.attrs.get("value", ""))
        elif "checked" in x.attrs and x.attrs.get("value") != "not_sure":
            r.fault("wrong text", x, f"{x.attrs.get('value')} chosen", "no answer chosen yet")
    c = r.claim
    if r.kind != "claim" or c is None:
        return
    if (to := sent.get("claim")) is not None and to != [c.id]:
        r.fault("wrong text", form, f"a form for {', '.join(to)}", f"a form for {c.id}")
    items = {x.id for x in c.items}
    for i in (v for k in ("id", "evidence") for v in sent.get(k, ()) if v.startswith("ev:")):
        if i not in items:
            r.fault("wrong text", form, f"a form for {i}", f"an item of {c.id}")


# where a link goes by its words, on every page of the app
GOES = {
    "Case": "/",
    "Claims": "/claims",
    "Report": "/report",
    "Set up and run": "/setup",
    "Request letter": "/request-letter",
    "Identities": "/identities",
    "Exhibits": "/exhibits",
    "Selection": "/selection",
    "Timeline": "/timeline",
    "Gaps": "/gaps",
    "Audit log": "/log",
    "Activity": "/activity",
    "All cases": "/cases",
    "Help": "/help",
    "All claims": "/claims",
    "People and accounts": "/identities",
    "Quoted messages": "/selection",
    "Back to the case": "/",
}
_PARA = re.compile(r"(?:st:|sel-)?(para:.+?)(?:#\d+)?")


def _link(r: PageReader, a: Node, named: set[str]) -> None:
    """A link goes where its words say, inside the case, and to a place that is there. What a
    record's or a claim's link opens is read_words.links' to say."""
    to, said = a.attrs.get("href", ""), r.said(a)
    path, _, place = to.partition("#")
    if to and (to[0] not in "/#?" or to.startswith("//")):
        r.fault("wrong text", a, f"{said}, a link to {to}", "a link inside the case")
    elif not path and place and place not in named:
        r.fault("wrong text", a, f"{said}, a link to {to}", "a place on this page")
    elif said in GOES and to != GOES[said] and not to.startswith("/setup?open="):
        r.fault("wrong text", a, f"{said}, a link to {to}", f"a link to {GOES[said]}")
    elif said in r.words.claims and not (_opens(to) or place).endswith(said):
        r.fault("wrong text", a, f"{said}, a link to {to}", f"a link to {said}")
    elif (m := _PARA.fullmatch(place)) and said.startswith("page "):
        p = r.words.paragraphs.get(m[1])
        if p is None or said != f"page {p.page}, ¶{p.label or p.number}":
            r.fault("wrong text", a, f"{said}, a link to {m[1]}", "a link to that paragraph")


def _opens(to: str) -> str:
    return parse_qs(urlsplit(to).query).get("id", [""])[0]
