"""The labels Mabillon prints for a name that holds a word it never says.

Since report 0.46.0 (#380) a name that says guilty, innocent, leader or deleted ("Deleted Account",
as Telegram names a closed one) stands in no sentence of Mabillon's. The sentence says "[account
name 1]", and a list under it gives the name and the records that hold it. In a cited span nothing
changes. A record's id that holds such a word ("thr:a13:Line:Deleted Account") becomes a cited span
in a sentence; `read` takes that span off, since on other pages an id has none.

`read` puts the name back where its label stands and takes the list away, so that everything else is
read as on any other page: a label for the wrong name then makes a wrong sentence. It does so only
for a list that is right in all it says: the name is one the case stores and holds such a word, the
label says what kind of value it is, the records are the first that hold it and their number is
right, one name has one label throughout the page, the labels of a kind are numbered from 1, and
the part of the page the list ends uses each of its labels. Anything else is left on the page as it
is, where no sentence the tracer knows holds it, and the run fails.
"""

from __future__ import annotations

import html
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

_WORD = re.compile(r"\b(?:guilty|innocent|leader|deleted)\b", re.I)
_ID = "id"
_ACCOUNT = "app || ' ' || identifier"
# table, column, what the list calls the value, how it names the record; the records of two fields
# of one kind count together
_FIELDS = (
    ("accounts", "identifier", "account", _ACCOUNT),
    ("accounts", "display_name", "account name", _ACCOUNT),
    ("accounts", "app", "app name", _ACCOUNT),
    ("persons", "name", "person", _ID),
    ("person_aliases", "alias", "alias", "person_id"),
    ("case_events", "name", "event", "paragraph_id"),
    ("contacts", "name", "contact name", _ID),
    ("contacts", "identifier", "contact number", _ID),
    ("devices", "label", "phone name", _ID),
    ("devices", "model", "phone model", _ID),
    ("devices", "os_version", "phone system", _ID),
    ("threads", "title", "conversation title", _ID),
    ("threads", "app", "app name", _ID),
    ("messages", "sender_raw", "sender as printed", _ID),
    ("messages", "forwarded_from_raw", "original author as printed", _ID),
    ("messages", "ts_raw", "time as printed", _ID),
    ("message_recipients", "raw", "recipient as printed", "message_id"),
    ("message_services", "raw", "service as printed", "message_id"),
    ("calls", "app", "app name", _ID),
    ("calls", "ts_raw", "time as printed", _ID),
    ("call_kinds", "raw", "call kind as printed", "call_id"),
    ("attachments", "file_name", "file name", _ID),
    ("attachments", "mime_type", "file type", _ID),
    ("locations", "ts_raw", "time as printed", _ID),
    ("sources", "file_name", "file name", _ID),
    ("sources", "tool_name", "tool name", _ID),
    ("sources", "tool_version", "tool version", _ID),
    ("govdocs", "title", "document title", _ID),
    ("govdoc_paragraphs", "label", "paragraph label", _ID),
    ("exhibits", "label", "exhibit name", _ID),
)
_ID_FIELDS = (
    *((t, "id") for t in ("accounts", "persons", "contacts", "devices", "threads", "messages")),
    *((t, "id") for t in ("calls", "attachments", "locations", "sources", "govdoc_paragraphs")),
    ("messages", "locator"),
    ("calls", "locator"),
)
_SHOWN = 3  # records the list gives of each kind
_TAG = re.compile(r"(<[^>]*>)")
_NAME = re.compile(r"</?([a-zA-Z0-9]+)")
_VOID = frozenset({"br", "hr", "img", "input", "link", "meta", "path", "circle", "rect", "line"})
_CITED = re.compile(r"<span class=['\"](?:q|said)['\"]>")
_TITLES = re.compile(r"""(\b(?:title|aria-label|alt|placeholder)\s*=\s*)("[^"]*"|'[^']*')""")
_LIST = re.compile(
    r"<div class='names-here'><p>Names that hold a word Mabillon never prints in a sentence of its"
    r" own:</p><ul>((?:<li>.*?</li>)+)</ul></div>",
    re.S,
)
_ROW = re.compile(
    r"<li>(\[([^\[\]]+) (\d+)\]): “<span class=\"q\">(.*?)</span>” \((.*?)\)</li>", re.S
)
_SPAN = re.compile(r'<span class="q">([^<]*)</span>')
_LABEL = re.compile(r"\[[a-z][a-z' ]* \d+\]")


@dataclass
class _Listed:
    """One list of a page: the element it ends, by the number of its opening tag."""

    ends: int
    first: int
    last: int
    rows: dict[str, str]
    used: set[str] = field(default_factory=set)


def _records(kind: str, records: set[str]) -> str:
    """What a list says of the records of one kind that hold a name."""
    more = f" and {len(records) - _SHOWN} more" if len(records) > _SHOWN else ""
    return ", ".join([kind, *sorted(records)[:_SHOWN]]) + more


class ListedNames:
    """The names of one case that Mabillon prints by label."""

    def __init__(self, case_db: Path) -> None:
        self.names: dict[str, tuple[str, str]] = {}  # name -> its label's kind, its records
        c = sqlite3.connect(f"file:{case_db}?mode=ro", uri=True)
        try:
            held: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
            for table, column, kind, record in _FIELDS:
                if column not in {r[1] for r in c.execute(f"PRAGMA table_info({table})")}:
                    continue
                sql = f"SELECT {column}, {record} FROM {table} WHERE {column} IS NOT NULL"  # noqa: S608
                for value, name in c.execute(sql):
                    if _WORD.search(str(value)):
                        held[str(value).strip()][kind].add(str(name))
            self.ids: set[str] = set()
            for table, column in _ID_FIELDS:
                if column in {r[1] for r in c.execute(f"PRAGMA table_info({table})")}:
                    ids = c.execute(f"SELECT DISTINCT {column} FROM {table}")  # noqa: S608
                    self.ids |= {str(x) for (x,) in ids if x and _WORD.search(str(x))}
            for (actor,) in c.execute("SELECT DISTINCT actor FROM audit_log"):
                who = str(actor).partition(":")[2]
                if _WORD.search(who):
                    held[who.strip()]["examiner"]
        finally:
            c.close()
        for name, kinds in held.items():
            self.names[name] = (
                next(iter(kinds)) if len(kinds) == 1 else "name",
                "; ".join(_records(kind, records) for kind, records in kinds.items()),
            )
        self.count = 0

    def read(self, page: str) -> str:
        """The page with each name where its label stands, and without the lists."""
        if self.ids:
            page = _SPAN.sub(lambda m: m[1] if html.unescape(m[1]) in self.ids else m[0], page)
        if "names-here" not in page:
            return page
        parts = _TAG.split(page)
        above, cited = _places(parts)
        lists = self._lists(parts, above)
        if lists is None:
            return page
        out = list(parts)
        for at, part in enumerate(parts):
            if at in cited or any(x.first <= at <= x.last for x in lists):
                continue
            # a list stands below what it names, and an element can hold several
            mine = [x for x in lists if x.ends in above[at] and at < x.first]

            def named(m: re.Match[str], mine: list[_Listed] = mine) -> str:
                for x in mine:
                    if m[0] in x.rows:
                        x.used.add(m[0])
                        self.count += 1
                        return html.escape(x.rows[m[0]])
                return m[0]

            if part.startswith("<"):
                out[at] = _TITLES.sub(lambda m: m[1] + _LABEL.sub(named, m[2]), part)
            else:
                out[at] = _LABEL.sub(named, part)
        for x in lists:
            if x.used == set(x.rows):
                out[x.first : x.last + 1] = [""] * (x.last + 1 - x.first)
        return "".join(out)

    def _lists(self, parts: list[str], above: list[tuple[int, ...]]) -> list[_Listed] | None:
        """The page's lists, or None when one of them is not right."""
        out: list[_Listed] = []
        labels: dict[str, str] = {}
        numbers: dict[str, set[int]] = defaultdict(set)
        for at, part in enumerate(parts):
            if "names-here" not in part or not part.startswith("<div"):
                continue
            last = next((k for k in range(at + 1, len(parts)) if parts[k] == "</div>"), None)
            m = last and _LIST.fullmatch("".join(parts[at : last + 1]))
            if m is None or last is None:
                return None
            rows = list(_ROW.finditer(m[1]))
            if "".join(r[0] for r in rows) != m[1]:
                return None
            for r in rows:
                name = html.unescape(r[4])
                kind, records = self.names.get(name, ("", ""))
                said = html.unescape(_SPAN.sub(r"\1", r[5]))  # any other tag stays, and fails
                if r[2] != kind or said != records or labels.setdefault(r[1], name) != name:
                    return None
                numbers[kind].add(int(r[3]))
            mine = {r[1]: labels[r[1]] for r in rows}
            if len(mine) != len(rows) or not above[at]:
                return None
            out.append(_Listed(above[at][-1], at, last, mine))
        if len(set(labels.values())) != len(labels):
            return None  # one name under two labels
        if any(n != set(range(1, len(n) + 1)) for n in numbers.values()):
            return None
        return out


def _places(parts: list[str]) -> tuple[list[tuple[int, ...]], set[int]]:
    """For each part of a page, the elements it stands in, by the number of each one's opening tag;
    and the texts that stand in a cited span."""
    above: list[tuple[int, ...]] = []
    cited: set[int] = set()
    stack: list[tuple[str, int]] = []
    for at, part in enumerate(parts):
        above.append(tuple(k for _, k in stack))
        tag = _NAME.match(part) if part.startswith("<") else None
        if tag is None:
            if stack and _CITED.fullmatch(parts[stack[-1][1]]):
                cited.add(at)
            continue
        name = tag[1].lower()
        if part.startswith("</"):
            while stack and stack.pop()[0] != name:
                pass
        elif name not in _VOID and not part.endswith("/>"):
            stack.append((name, at))
    return above, cited
