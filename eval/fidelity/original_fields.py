"""What a record of the original file says in the field made for it: when it was sent, by whom, to
whom, in which conversation; and what the file says of itself.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
To find a stored value somewhere in its original row is not enough: a message holds the time it was
read beside the time it was sent, and a call holds both of its parties. Each value is held here to
the field that states it. What a row does not state is left alone, and counted.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import subprocess
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class Said:
    """What the original row states. None where it states nothing."""

    times: tuple[str, ...] | None = None  # when it was sent or the call began, as written
    sender: frozenset[str] | None = None
    to: frozenset[str] | None = None
    other: tuple[str, frozenset[str]] = ("", frozenset())  # who cannot be this side of it
    missed: bool | None = None  # a call: whether it was not taken
    conversation: frozenset[str] = field(default_factory=frozenset)  # what names it
    unsent: str = ""  # what it says of a message that never left the phone
    whole: bool = True  # whether a party's cell is the party, and not words that hold it


# ------------------------------------------------------------------ a UFDR report's models

_NS = "{http://pa.cellebrite.com/report/2.0}"


def _own(model: ET.Element) -> dict[str, str]:
    """A model's own fields, without those of the models inside it."""
    return {
        f.get("name", ""): v.text
        for f in model
        if f.tag == _NS + "field"
        for v in f
        if v.tag == _NS + "value" and v.text
    }


def _inside(model: ET.Element, name: str) -> list[dict[str, str]]:
    return [
        _own(m)
        for f in model
        if f.tag in (_NS + "multiModelField", _NS + "modelField") and f.get("name") == name
        for m in f
        if m.tag == _NS + "model"
    ]


def _ids(parties: Iterable[dict[str, str]]) -> frozenset[str]:
    """A party by its identifier, or by its name when it has none."""
    said = {(p.get("Identifier") or p.get("Name") or "").strip() for p in parties}
    return frozenset(said - {""})


NOT_TAKEN = ("missed", "rejected", "notestablished", "declined", "noanswer", "unanswered")


# what says of a message whether it was sent, and the words that say it was not
_STATE = "status state folder type message_type sent_status".split()
_UNSENT = re.compile(
    r"\b(?:drafts?|unsent|outbox|failed|failure|pending|queued|sending|undelivered|scheduled"
    r"|(?:not|never) (?:sent|delivered))\b",
    re.IGNORECASE,
)


def _unsent(cells: Mapping[str, str | None]) -> str:
    held = {k.casefold().replace(" ", "_"): v or "" for k, v in cells.items()}
    return next((f"{x} {held[x]}" for x in _STATE if _UNSENT.search(held.get(x, ""))), "")


def of_message(message: ET.Element, chat: ET.Element | None, at: str = "") -> Said:
    """From and To; where a message names nobody it went to, the others in its chat (`at` its
    place in the report, which names a chat that has no id and no people)."""
    sender, to = _ids(_inside(message, "From")), _ids(_inside(message, "To"))
    parties = _inside(chat, "Participants") if chat is not None else []
    when = _own(message).get("TimeStamp")
    return Said(
        (when,) if when else (),
        sender or None,
        to or (_ids(parties) - sender) or None,
        conversation=_conversation(chat, parties, at) if chat is not None else _alone(sender, to),
        unsent=_unsent(_own(message)),
    )


def _alone(sender: frozenset[str], to: frozenset[str]) -> frozenset[str]:
    """A message outside any chat is in a conversation of its own people, with or without the
    phone's own account."""
    sides = (sender | to, sender, to)
    return sender | to | {"participants:" + "|".join(sorted(x)) for x in sides if x}


def _conversation(chat: ET.Element, parties: list[dict[str, str]], at: str) -> frozenset[str]:
    own, ids = _own(chat), _ids(parties)
    names = {
        " ".join(x for x in ((p.get("Identifier") or ""), (p.get("Name") or "")) if x).strip()
        for p in parties
    }
    # a chat with no id is known by its people: each by an identifier, or by "name:" and a name
    known = {p.get("Identifier") or f"name:{p['Name']}" for p in parties if _ids([p])}
    by_parties = "participants:" + "|".join(sorted(x.strip() for x in known))
    said = {own.get("Id", ""), own.get("Name", ""), by_parties, f"chat_record:{at}"} | ids | names
    return frozenset({x.strip() for x in said} | {n for p in parties if (n := p.get("Name"))})


def of_call(call: ET.Element) -> Said:
    own, parties = _own(call), _inside(call, "Parties")
    status = own.get("Status", "").casefold()
    if any(status.startswith(x) for x in NOT_TAKEN):
        missed: bool | None = True
    else:
        missed = False if status == "established" else None
    when = own.get("TimeStamp")
    return Said(
        (when,) if when else (),
        _ids(p for p in parties if p.get("Role") == "From") or None,
        _ids(p for p in parties if p.get("Role") == "To") or None,
        missed=missed,
    )


# ------------------------------------------------------------------ a LEAPP table's columns

# the column of a table that says when a message was sent or a call began. The others a row may
# hold (delivered, read, received, edited, the server's) say something else
_SENT = (
    "timestamp message_timestamp creation_timestamp date starting_timestamp call_started"
    " call_date call_start_time call_start_timestamp start_time"
).split()
# who wrote it, whichever way it went
_SENDER = (
    "sender sender_id sender_phone sender_username author from_address message_sender"
    " sending_party_jid caller_jid from_id"
).split()
# the other person, whichever way it went; and the phone's own account
_PARTNER = (
    "phone_number partner partner_jid contact_id contact_mid other_participant_jid address from_id"
).split()
# whom a sent message went to: an address, or the people of its chat
_TO = "to_address chat_contact_id chat_participants".split()
_MINE = "destination_caller_id account account_login account_id phone_account_address".split()


def of_row(table: str, cells: Mapping[str, str], way: str | None) -> Said:
    """The named columns of a LEAPP row. `way` is the direction the row itself states."""

    def held(names: Iterable[str]) -> frozenset[str]:
        return frozenset(v.strip() for n in names if (v := cells.get(n) or "").strip())

    calls = "call" in table
    times = tuple(held(_SENT))
    sender = held(x for x in _SENDER if not (calls and x == "from_id"))
    partner, mine = held(_PARTNER), held(_MINE)
    to: frozenset[str] | None = None
    other = ("", partner)
    # a call log may write a missed or refused call as a type of its own, which is a call received
    types = {str(cells.get(x) or "").split(" <", 1)[0].casefold() for x in ("type", "call_type")}
    not_taken = {cells.get("answered"): {"No"}, cells.get("missed"): {"Yes"}}
    taken = {cells.get("answered"): {"Yes"}, cells.get("missed"): {"No"}}
    missed: bool | None = None
    if calls and (types & {"missed", "rejected"} or any(k in v for k, v in not_taken.items())):
        missed = True
    elif calls and any(k in v for k, v in taken.items()):
        missed = False
    if way is None and missed:
        way = "incoming"
    if way == "incoming":
        # a table may name the sender in one column and give the account in another
        sender, to, other = sender | partner, mine or None, ("to", partner)
    elif way == "outgoing":
        other = ("sender", partner - sender - mine)
        sender, to = sender | mine, (partner | held(_TO)) - sender or None
    said = frozenset(v.strip() for v in cells.values() if v.strip())
    unsent = "" if calls else _unsent(cells)
    return Said(times or None, sender or None, to, other, missed, said, unsent, whole=False)


def wrong_not_sent(
    c: sqlite3.Connection, listed: Mapping[str, list[list[str | None]]], rows_of: Callable
) -> Iterator[tuple[str, str]]:
    """What is wrong with the messages the import lists as not shown to have been sent: each is
    stored with no sender and no direction, and its row holds the value quoted from it."""
    for rid, said in listed.items():
        sql = "SELECT sender_account_id, direction FROM messages WHERE id = ?"
        held = c.execute(sql, (rid,)).fetchone()
        if held is None or tuple(held) != (None, "unknown"):
            yield f"{rid} not shown as sent", "it is stored with a sender or a direction"
        texts = {t.strip().casefold() for row in rows_of(rid) for t in row.texts()}
        for column, v in said:
            if v and v.strip().casefold() not in texts:
                yield f"{rid} {column} {v}", "no field of its row says so"


# ------------------------------------------------------------------ the stored record beside it


def whole_in(party: str, cell: str) -> bool:
    """Whether a cell names this person whole, beside other words or other people ("Ann Lee
    (+15550002222)", "15550002222@s.whatsapp.net"): never by a part of a longer number, name or
    address, so 5550002222 is not in +15550002222, nor in +1 (555) 000-2222."""
    if len(party) < 5:
        return False
    for m in re.finditer(re.escape(party), cell):
        before, after = cell[: m.start()], cell[m.end() :]
        if re.search(r"[\w+@]$|\w[.\-]$", before) or re.match(r"\w|[.\-]\w", after):
            continue
        if party[0].isdigit() and re.search(r"[\d+][ ().\-]*$", before):
            continue
        if party[-1].isdigit() and re.match(r"[ ().\-]*\d", after):
            continue
        if after.startswith("@") and not party.lstrip("+").isdigit():
            continue
        return True
    return False


def wrong(
    said: Said,
    kind: str,
    when: datetime | None,
    sender: str,
    to: Iterable[str],
    direction: str | None,
    parse,  # noqa: ANN001 - the tracer's reading of a time
) -> Iterator[tuple[str, str, str]]:
    """Each stored value the row's own field does not state: which, as stored, what it says."""

    def stated(party: str, by: frozenset[str]) -> bool:
        return party in by or (not said.whole and any(whole_in(party, x) for x in by))

    if said.times is not None:
        # a source may write a time to the second beside one to the millisecond
        want = {t.replace(microsecond=0) for x in said.times if (t := parse(x)) is not None}
        if when is not None and want and when.replace(microsecond=0) not in want:
            began = "it was sent" if kind == "message" else "the call began"
            yield "time", str(when), f"its row says {began} {' or '.join(sorted(said.times))}"
        elif when is not None and not said.times:
            yield "time", str(when), "its row gives no time of its own"
    for side, role, party, by in (
        ("sender", "sender" if kind == "message" else "caller", sender, said.sender),
        *(("to", "recipient" if kind == "message" else "callee", x, said.to) for x in to),
    ):
        if party and by is not None and not stated(party, by):
            yield role, party, f"its row names {' or '.join(sorted(by))}"
        elif party and by is None and said.other[0] == side and party in said.other[1]:
            yield role, party, "its row names it as the other person"
    if kind == "message" and direction == "outgoing" and said.unsent:
        yield "direction", "outgoing", f"its row says it was not sent ({said.unsent})"
    if kind == "call" and direction is not None and said.missed is not None:
        # an outgoing call that nobody took stays an outgoing one
        if direction == "missed" and not said.missed:
            yield "direction", "missed", "its row says the call was answered"
        elif direction == "incoming" and said.missed:
            yield "direction", "incoming", "its row says the call was not taken"


def row_only(
    said: Said | None, kind: str, when: datetime | None, sender: str, to: Iterable[str]
) -> list[str]:
    """What is stored of a record that no field of its row is known to state: the tracer can say
    only that the row holds it somewhere."""
    first, last = ("sender", "recipient") if kind == "message" else ("caller", "callee")
    return [
        name
        for name, stored, known in (
            ("time", when is not None, said is not None and said.times),
            (first, sender, said is not None and said.sender is not None),
            (last, any(to), said is not None and said.to is not None),
        )
        if stored and not known
    ]


def wrong_conversation(said: Said, thread: str, title: str | None) -> Iterator[tuple[str, str]]:
    """What a message's stored conversation is called that its own does not say: the key a
    conversation is stored under (thr:<phone>:<app>:<key>) and its title, line by line."""
    key = thread.split(":", 3)[-1]
    if key.startswith("row:"):  # a message in no conversation of its file is one of its own
        return
    names = {key, *key.split(":", 1)[1:]}
    if said.whole and not names & said.conversation:
        yield f"conversation {key}", "its own chat has another id and other people"
    for line in (title or "").split("\n"):
        if said.whole and line.strip() and line.strip() not in said.conversation:
            yield f"conversation title {line!r}", "its own chat has no such name or person"
    if not said.whole and not any(
        n.rstrip(",") in v for n in names for v in said.conversation if n.rstrip(",")
    ):
        yield f"conversation {key}", "no cell of its row"


# ------------------------------------------------------------------ the file and its phone


def file_hash(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _type_of(word: str) -> str:
    """The extraction type a report's own word means, by the words examiners use for them."""
    said = re.sub(r"[^a-z]", "", word.casefold())
    for part, name in (
        ("physical", "physical"),
        ("filesystem", "file_system"),
        ("logical", "logical"),
    ):
        if part in said:
            return name
    return "unknown"


@dataclass
class Head:
    """What a package says of itself: how it was taken, and every value it gives of the phone."""

    kind: str  # the stored kind of its file
    types: frozenset[str] = frozenset()
    fidelity: str = "unknown"
    phone: frozenset[str] = frozenset()

    @classmethod
    def of_report(cls, extractions: Iterable[str], values: Iterable[str]) -> Head:
        """A UFDR report holds what its maker chose to put in, so it never says it is all."""
        types = frozenset(map(_type_of, extractions))
        return cls("ufdr", types, "unknown", frozenset(v.strip() for v in values if v.strip()))

    @classmethod
    def of_leapp(cls, manifest: Mapping[str, object]) -> Head:
        """A LEAPP run over a whole file system with every module, and finished, is a full
        extraction; one with a profile holds what the profile named, and one on a single file what
        that file holds, which is no extraction of a phone."""
        kind = str(manifest.get("param_type") or "").strip().lower()
        files = kind in ("fs", "tar", "zip", "gz", "tgz")
        types = frozenset({"file_system" if files else "logical" if kind == "itunes" else ""})
        done = manifest.get("processing_status") == "Complete"
        if not done or kind == "itunes":
            fidelity = "unknown"
        else:
            whole = files and not manifest.get("profile_used")
            fidelity = "full_extraction" if whole else "curated_report"
        return cls("leapp", types - {""}, fidelity)


def wrong_file(
    c: sqlite3.Connection, source: str, path: Path, head: Head
) -> Iterator[tuple[str, str]]:
    row = c.execute(
        "SELECT sha256, extraction_type, fidelity FROM sources WHERE id = ?", (source,)
    ).fetchone()
    if row is None:
        return
    sha, how, fidelity = row
    if sha != (real := file_hash(path)):
        yield f"{source} SHA-256 {sha}", f"the file's is {real}"
    want = next(iter(head.types)) if len(head.types) == 1 else "unknown"
    if how != want:
        yield f"{source} extraction type {how}", f"the file says {want}"
    if fidelity != head.fidelity:
        yield f"{source} fidelity {fidelity}", f"the file's own words make it {head.fidelity}"
    for model, label in c.execute(
        "SELECT model, label FROM devices WHERE source_id = ?", (source,)
    ).fetchall():
        rest = model or ""
        for v in sorted(head.phone, key=len, reverse=True):
            rest = rest.replace(v, " ")
        if rest.strip():
            yield f"{source} phone model {model!r}", f"the file gives no {rest.strip()!r}"
        if model and label and head.kind == "ufdr" and label != model:
            yield f"{source} phone label {label!r}", f"its model is {model!r}"


# ------------------------------------------------------------------ the document's pages


def _letters(text: str) -> str:
    return "".join(x for x in text.casefold() if x.isalnum())


def wrong_pages(c: sqlite3.Connection, document: Path) -> Iterator[tuple[str, str]]:
    """A paragraph is on the page it is said to be on. Only a paragraph whose words the PDF's
    text holds on another page alone is a fault: a page read by OCR has no text to look in."""
    out = subprocess.run(  # noqa: S603 - fixed arguments
        ["pdftotext", "-enc", "UTF-8", str(document), "-"],  # noqa: S607 - poppler on PATH
        capture_output=True, check=True, text=True,
    ).stdout  # fmt: skip
    pages = [_letters(x) for x in out.split("\f")]
    sha = file_hash(document)
    for pid, page, text in c.execute(
        "SELECT p.id, p.page, p.text FROM govdoc_paragraphs p JOIN govdocs g ON g.id = p.govdoc_id"
        " JOIN sources s ON s.id = g.source_id WHERE s.sha256 = ?",
        (sha,),
    ):
        words = _letters(text)
        at = [k for k, x in enumerate(pages, 1) if words and words in x]
        if at and page not in at:
            yield f"{pid} page {page}", f"the document has it on page {' or '.join(map(str, at))}"


# ------------------------------------------------------------------ a verdict and its reasons

_FOR = (
    re.compile(r"Rule 3: every core assumption is covered and "),
    re.compile(r"Rule 3: every core assumption is covered, and some of the support was accepted"),
    re.compile(r"Rule 3c': every core assumption passed its code checks "),
    re.compile(r"Rule 5b: every part of the claim is shown by what it rests on, and was "),
)
_LATER = "Contradiction found, confirm to finalize"
_AGAINST = (
    re.compile(r"Rule 1a: check "),
    re.compile(r"Rule 1b: "),
    re.compile(r"Rule 1c: contradicted on its date\."),
    re.compile(r"Rule 1c: an expert confirmed that "),
    re.compile(
        r"Rule 5a: .+ differs from .+ \((?:accepted by an expert|an expert's own finding)\)\.$",
        re.S,
    ),
)


def concluded(reasons: Iterable[str]) -> str:
    """The verdict the stored reasons give: the rule that decided stands among them."""
    said = list(reasons)
    if any(p.match(x) for x in said for p in _AGAINST if _LATER not in x):
        return "contradicted"
    return "supported" if any(p.match(x) for x in said for p in _FOR) else "unproven"


def wrong_verdicts(c: sqlite3.Connection) -> Iterator[tuple[str, str]]:
    # an examiner's own verdict stands beside the reasons of the one it replaced
    for vid, claim, verdict, basis, reasons in c.execute(
        "SELECT id, claim_id, verdict, supported_basis, reasons_json FROM verdicts"
        " WHERE override_note IS NULL"
    ):
        want = concluded(json.loads(reasons or "[]"))
        if verdict != want:
            yield f"{claim} stored {verdict}", f"its reasons ({vid}) make it {want}"
        elif (verdict == "supported") != (basis is not None):
            yield f"{claim} stored {verdict} on the basis {basis}", "only a supported claim has one"
