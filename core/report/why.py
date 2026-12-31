"""Why a claim got its verdict, in plain English, for the claim page.

A verdict's reasons (VerdictDecision.reasons) are written by the signed verdict rules
(core/audit/rules.py) for replay: each cites its rule number, the assumption by its stored text,
and the check's full detail with every case id ("Rule 1a: check time failed on 'The message
"its done" (person:dev:item1:owner ...)': Outside the window: msg:item1:Chats!1011 at ...").
They are the audit trail, and they stay exactly as stored: the claim page folds them under
"Technical details", and the report prints them in full.

`lines` gives each reason a first line a reader can follow: people and phones by the names the
case gives them, records as links, times in the claim's own zone. It reads the claim's stored
assumptions, checks and evidence, never decides anything, and changes no verdict: a reason it
cannot place prints as the rules wrote it, ids shown by name. Reasons that say the same thing
about one assumption (five records contradicting it) share one line.

Display only. The words here are Mabillon's (e()); text from the document or a record goes
through q(), as everywhere else, so the forbidden-word check reads them as cited.
"""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, tzinfo

from core.audit.assumptions import CLAIM_ONLY_TEMPLATES
from core.audit.invariants import FORBIDDEN_WORDS
from core.contracts import (
    Assumption,
    AssumptionKind,
    CheckOutcome,
    CheckResult,
    EvidenceItem,
    Stance,
)
from core.enrich.local_time import epoch_note
from core.report.fmt import e, q, said
from core.report.names import Names, _unrepr
from core.review import device_names
from core.review.owner_rule import owner_rule_alone
from core.usable_time import UsableTimes
from core.zones import zone_info

_RULE = re.compile(r"^Rule (\w+'{0,2}): ")
# a record's id may hold a space ("call:item2:Call Log!19"): it is known by its kind and a colon
_RECORD = re.compile(r"^Rule \w+'{0,2}: ([a-z_]+:\S.*?) (contradicts|complicates) ")
_COUNTED = re.compile(r"Counted (\d+) (\w+); the claim says ([^.]+)")
_WAITING = re.compile(r"; (\d+) AI-accepted item\(s\) await (?:an expert|review)")
_COVERED_AT = re.compile(r"covered at tier (\w+) by ")
_IGNORED = re.compile(r"^Ignored (\d+) evidence items")
_HOW = re.compile(
    r"\((accepted by an expert|accepted by counsel, not an expert|accepted by the AI reviewer|"
    r"model label on an? \w+ record, "
    r"not reviewed)\)"
)

# where a record's link goes in a line, until every line of the claim is known (_Writer.finish):
# the link's number between two characters that Unicode reserves and no text uses
_MARK = "\ufdd0"
_LINK = re.compile(f"{_MARK}(\\d+){_MARK}")
# rule 5 (rules 0.12.0): the parts of the claim the claim search read
_PART_RESTS = re.compile(r"^Rule 5b: (['\"])(.*)\1: rests on (.*) \((.*?)\)\.$", re.S)
_PART_DIFFERS = re.compile(r"^Rule 5a: (['\"])(.*)\1 differs from (.*) \((.*?)\)\.$", re.S)
_PART_WAITS = re.compile(
    r"^Rule 5c: .*(?:: no expert or counsel has decided it"
    r"|is open: the records found do not settle it \(a model's reading, not reviewed\))\.$",
    re.S,
)
_SEARCHED = re.compile(r"(\d+ found by the search )(.*)", re.S)
_OWN_FINDING = "an expert's own finding"
_EXPERT_SAID = " The expert's reason: \""
PARTS_WAIT = (
    "The claim search read this claim part by part, and some parts wait for an expert's decision. "
    "A part counts for nothing until then."
)

PENDING = "Contradiction found, confirm to finalize"
AGENT_CONFIRMED = "An agent proposed this assumption, and an expert confirmed the failure."

_CHECK_LABEL = {
    "time": "time",
    "sender": "sender",
    "count": "count",
    "absence": "no-contact",
    "weekday": "weekday",
    "contact": "contact",
    "same_account": "same-account",
    "identity": "identity",
}
_KIND = {"msg": "message", "call": "call", "contact": "contact entry", "loc": "location"}
_RECORD_TABLES = ("messages", "calls", "contacts", "locations", "attachments")
_TIERS = {
    "derived": "a check of the phone records",
    "observed": "the phone records",
    "confirmed": "evidence an expert accepted",
    "ai_reviewed": "the AI reviewer's acceptance, not an expert's",
    "counsel_reviewed": "counsel's acceptance, not an expert's",
    "inferred": "an inference",
}
_NEEDS = {
    AssumptionKind.MEANING: "Only an expert can accept what the words mean.",
    AssumptionKind.EVENT: "Only a passing check or an expert can establish what happened.",
    AssumptionKind.IDENTITY: "Only a passing check or an expert can establish who it was.",
    AssumptionKind.COMPLETENESS: (
        "Only a passing check or an expert can establish what the records leave out."
    ),
}


def open_checks(assumption: Assumption, checks: list[CheckResult]) -> list[str]:
    """The names of the checks on a part that has to be true that settled nothing. An accepted
    record covers the part all the same (rule 2b), so no line may then call every part backed. A
    near miss (rule 1c) is named by its own line: it counts here only when it stands alone."""
    if not assumption.is_core:
        return []
    names = {
        c.check_name
        for c in checks
        if c.assumption_id == assumption.id and c.outcome is CheckOutcome.INCONCLUSIVE
    }
    names = (names - {"nearest_record"}) or names
    return sorted(_CHECK_LABEL.get(n, n.replace("_", " ")) for n in names)


_DATE_REASON = "Rule 1c: contradicted on its date. "


def date_reason(reason: str) -> str | None:
    """The rule's own sentence for a claim an expert said is wrong about its date (rules 0.9.0),
    without the rule number: it says what the verdict does not mean, so it is printed right
    under it. None for any other reason."""
    if not reason.startswith(_DATE_REASON):
        return None
    return "C" + reason.removeprefix("Rule 1c: c")


# A record's link on the page: (record id, the assumption the line is about, the stance the line
# reads it with) -> URL, or None for no link. The assumption and stance pick the evidence item
# when one record backs several assumptions of a claim.
Href = Callable[[str, str | None, Stance | None], str | None]


_FOUND_NEXT = re.compile(r"; (?=\d+ found by the search |confirmed in the case by )")
_IN_QUOTES = re.compile(r"(?<!\w)(['\"])(.+?)\1(?!\w)", re.S)


def _rests_on(basis: str) -> list[str]:
    """What a part rests on, item by item: records first, then searches. The words a search
    looked for may hold a semicolon themselves."""
    head, *rest = _FOUND_NEXT.split(basis)
    return [head, *rest] if _SEARCHED.fullmatch(head) else [*head.split("; "), *rest]


def _with_cited(show: Callable[[str], str], text: str) -> str:
    """`text` by `show`, and as cited every quoted word in it that Mabillon never prints itself:
    why code refuses an answer (rule 5) may quote a record."""
    out, at = [], 0
    for m in _IN_QUOTES.finditer(text):
        if FORBIDDEN_WORDS.search(m[2]):
            out += [show(text[at : m.start()]), e(m[1]), q(_unrepr(m[2], m[1])), e(m[1])]
            at = m.end()
    return "".join([*out, show(text[at:])])


def reason_html(show: Callable[[str], str], reason: str) -> str:
    """A stored reason as HTML by `show` (Names.html or Names.cite). What it holds of others'
    words that no quotation marks set apart is marked as theirs: the reason an expert typed
    (rule 5's notes), and the words a search of the claim search looked for."""
    if not reason.startswith("Rule 5"):
        return show(reason)
    at = reason.rfind(_EXPERT_SAID)
    if at >= 0 and reason.endswith('"'):
        words = reason[at + len(_EXPERT_SAID) : -1]
        return f"{show(reason[:at])}{e(_EXPERT_SAID)}{said(words)}{e(chr(34))}"
    m = _PART_RESTS.match(reason)
    if m is None:
        return _with_cited(show, reason)
    basis = "; ".join(
        f"{show(x[1])}{q(x[2])}" if (x := _SEARCHED.fullmatch(one)) else show(one)
        for one in _rests_on(m[3])
    )
    return f"{show(reason[: m.start(3)])}{basis}{show(reason[m.end(3) :])}"


@dataclass
class Line:
    """One plain line (HTML) and the reasons it stands for, verbatim as the rules stored them."""

    html: str
    reasons: list[str] = field(default_factory=list)


def _clock(dt: datetime) -> str:
    """'9:31 PM on March 4, 2026' (no strftime padding flags, which Windows lacks)."""
    hour = dt.hour % 12 or 12
    return f"{hour}:{dt.minute:02d} {'AM' if dt.hour < 12 else 'PM'} on {dt:%B} {dt.day}, {dt.year}"


def _zone(name: str | None) -> tuple[tzinfo, str] | None:
    """The zone and how a reader says it: 'New York time', or 'UTC'."""
    if not name:
        return None
    z = zone_info(name)
    if z is None:
        return None
    if name.upper() in ("UTC", "ETC/UTC"):
        return z, "UTC"
    return z, name.rsplit("/", 1)[-1].replace("_", " ") + " time"


def _offset(minutes: int) -> str:
    if minutes == 0:
        return "UTC"
    sign = "+" if minutes > 0 else "-"
    h, m = divmod(abs(minutes), 60)
    return f"UTC{sign}{h}" + (f":{m:02d}" if m else "")


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _sentence(words: str) -> str:
    return words[:1].upper() + words[1:] + "."


@dataclass
class _Record:
    id: str
    source_id: str | None
    ts_utc: datetime | None = None
    offset_min: int | None = None
    ts_raw: str | None = None
    sender: str | None = None  # a message's sending account: "SMS +12125550122"
    saved_as: str | None = None  # the name this phone saved for that account, as written
    name: str | None = None  # a contact entry's name, as written

    @property
    def kind(self) -> str:
        return _KIND.get(self.id.split(":", 1)[0], "record")


class _Case:
    """What the lines read from the case, each table read once a page."""

    def __init__(self, conn: sqlite3.Connection, names: Names) -> None:
        self.conn = conn
        self.names = names
        self._records: dict[str, _Record] = {}
        self._phones: dict[str, str] | None = None
        self._usable = UsableTimes(conn)

    def record(self, rid: str) -> _Record:
        if rid in self._records:
            return self._records[rid]
        out = _Record(rid, None)
        m = self.conn.execute(
            "SELECT m.source_id, m.ts_utc, m.ts_offset_min, m.ts_raw, t.app, a.identifier,"
            " a.display_name FROM messages m LEFT JOIN threads t ON t.id = m.thread_id"
            " LEFT JOIN accounts a ON a.id = m.sender_account_id WHERE m.id = ?",
            (rid,),
        ).fetchone()
        if m is not None:
            out.source_id, ts, out.offset_min, out.ts_raw = m[0], m[1], m[2], m[3]
            out.ts_utc = self._usable(m[0], datetime.fromisoformat(ts) if ts else None)
            if m[5]:
                out.sender = " ".join(x for x in (m[4], m[5]) if x)
                out.saved_as = m[6] or None
        else:
            c = self.conn.execute(
                "SELECT source_id, ts_utc, ts_offset_min, ts_raw FROM calls WHERE id = ?", (rid,)
            ).fetchone()
            if c is not None:
                out.source_id, out.offset_min, out.ts_raw = c[0], c[2], c[3]
                out.ts_utc = self._usable(c[0], datetime.fromisoformat(c[1]) if c[1] else None)
            else:
                k = self.conn.execute(
                    "SELECT source_id, name FROM contacts WHERE id = ?", (rid,)
                ).fetchone()
                if k is not None:
                    out.source_id, out.name = k[0], k[1] or None
                for table in () if k is not None else _RECORD_TABLES[3:]:
                    r = self.conn.execute(
                        f"SELECT source_id FROM {table} WHERE id = ?",  # noqa: S608
                        (rid,),
                    ).fetchone()
                    if r is not None:
                        out.source_id = r[0]
                        break
        self._records[rid] = out
        return out

    def phone(self, source_id: str | None) -> str:
        """A source's phone as the case names it: the expert's name for it, else its label."""
        if self._phones is None:
            given = device_names.logged_names(self.conn)
            self._phones = {}
            for did, sid in self.conn.execute("SELECT id, source_id FROM devices ORDER BY id"):
                names = given.get(did)
                self._phones.setdefault(sid, names[0] if names else self.names.name(did))
        if source_id is None:
            return "the phone"
        return self._phones.get(source_id, source_id)

    def zone_of(self, source_id: str | None) -> str | None:
        if source_id is None:
            return None
        from core.zones import device_zones

        zones = device_zones(self.conn)
        for (did,) in self.conn.execute(
            "SELECT id FROM devices WHERE source_id = ? ORDER BY id", (source_id,)
        ):
            if zones.get(did):
                return zones[did]
        return None


class _Writer:
    def __init__(
        self,
        conn: sqlite3.Connection,
        assumptions: list[Assumption],
        checks: list[CheckResult],
        evidence: list[EvidenceItem],
        names: Names,
        href: Href | None,
    ) -> None:
        self.case = _Case(conn, names)
        self.names = names
        self.assumptions = assumptions
        self.checks = checks
        self.evidence = evidence
        self.href = href
        self.named: dict[str, None] = {}  # every record the lines name or count, in their order
        self.links: dict[tuple[str, bool, str | None], int] = {}  # each link and its mark
        # rule 3c'' is the only rule holding the claim (set by `lines`)
        self.owner_rule_alone = True

    # ---- pieces

    def phone(self, source_id: str | None) -> str:
        """A phone's name as HTML: the case's name for it is the case's text (an expert may call
        it anything), so it goes through q() as the names in an assumption do."""
        return e("the phone") if source_id is None else q(self.case.phone(source_id))

    def said(self, a: Assumption) -> str:
        """An assumption's text with its ids shown by name."""
        return self.names.html(a.text)

    def _label(self, r: _Record, when: bool) -> str:
        """'message on Item 1', a contact by its saved name; `when` adds the record's time in
        its phone's zone, to tell apart records that would read alike."""
        kind = e(r.kind) + (f" “{q(r.name)}”" if r.name else "")
        label = f"{kind} on {self.phone(r.source_id)}"
        if when and r.ts_utc is not None:
            zone = _zone(self.case.zone_of(r.source_id))
            at = r.ts_utc.astimezone(zone[0]) if zone else r.ts_utc
            label += e(f", {_clock(at)}" + ("" if zone else " UTC"))
        return label

    def records(
        self,
        rids: list[str],
        most: int = 3,
        assumption: str | None = None,
        stance: Stance | None = None,
    ) -> str:
        """Links to the records, the first `most` of them, then how many more. Each is a mark that
        `finish` turns into the link: how a record is named depends on every line of the claim."""
        recs = [self.case.record(r) for r in rids]
        self.named.update(dict.fromkeys(rids))
        plain = [self._label(r, False) for r in recs]
        alike = Counter(plain)  # counted once: a claim's count can cite thousands of records
        shown = []
        for r, p in list(zip(recs, plain, strict=True))[:most]:
            target = self.href(r.id, assumption, stance) if self.href else None
            link = (r.id, alike[p] > 1, target)
            shown.append(f"{_MARK}{self.links.setdefault(link, len(self.links))}{_MARK}")
        more = len(rids) - len(shown)
        if more:
            shown.append(e(f"{more} more"))
        if len(shown) <= 2:
            return " and ".join(shown)
        return "; ".join(shown[:-1]) + "; and " + shown[-1]

    def finish(self, texts: list[str]) -> tuple[list[str], dict[str, str]]:
        """The lines, in reading order, with each mark as its record's link; and the records that
        have a number, each named as in the lines, with no link. Records that still read alike
        with their times are numbered once for the whole claim: one number is one record in every
        line, in the order the lines show them."""
        timed = {rid: self._label(self.case.record(rid), True) for rid in self.named}
        same = Counter(timed.values())
        links = {n: link for link, n in self.links.items()}
        numbers: dict[str, dict[str, int]] = {}
        numbered: dict[str, str] = {}

        def link(m: re.Match[str]) -> str:
            if int(m[1]) not in links:
                return m[0]
            rid, when, target = links[int(m[1])]
            label = timed[rid] if when else self._label(self.case.record(rid), False)
            if same[timed[rid]] > 1:
                by = numbers.setdefault(timed[rid], {})
                label = f"{timed[rid]} ({by.setdefault(rid, len(by) + 1)})"
                numbered[rid] = f"<span title='{e(rid)}'>{label}</span>"
            if target is None:
                return f"<span title='{e(rid)}'>{label}</span>"
            return f"<a href='{e(target)}' title='{e(rid)}'>{label}</a>"

        return [_LINK.sub(link, t) for t in texts], numbered

    def cited(self, c: CheckResult) -> str:
        """Links to the records a check's outcome rests on."""
        return self.records(list(c.record_ids), assumption=c.assumption_id)

    def assumption_in(self, reason: str) -> Assumption | None:
        """The assumption a reason quotes, by its stored text (the longest that fits)."""
        found = [a for a in self.assumptions if f"'{a.text}'" in reason]
        return max(found, key=lambda a: len(a.text)) if found else None

    def near_line(self, reason: str) -> str | None:
        """Rule 1c's line (rules 0.9.0): what the near miss says, and whether an expert said the
        claim is about it."""
        c = next((c for c in self.checks if c.detail and c.detail in reason), None)
        a = next((a for a in self.assumptions if c is not None and a.id == c.assumption_id), None)
        if c is None or a is None:
            return None
        told = self.names.html(c.detail)
        rec = f" Record: {self.cited(c)}." if c.record_ids else ""
        waiting = "only once an expert confirms" in reason
        if c.check_name == "claim_weekday":
            if waiting:
                return told + e(
                    " It contradicts the claim only once an expert confirms that the date is "
                    "wrong as written; until then the claim cannot be supported."
                )
            return self.names.html(date_reason(reason) or reason)
        if waiting:
            return (
                f"{e('Nearest record, which decides nothing until an expert says the claim is')} "
                f"{e('about it:')} {told}{rec}"
            )
        return (
            f"{e('An expert confirmed that the claim is about this record and is wrong about')} "
            f"{e('it.')} {told}{rec}"
        )

    def check_in(self, reason: str, a: Assumption, detail: bool = True) -> CheckResult | None:
        """The failed check a reason names on its assumption; `detail`: the reason quotes the
        check's detail (rule 1a), so two checks of one name on one assumption stay apart."""
        for c in self.checks:
            if c.assumption_id == a.id and f"check {c.check_name} failed" in reason:
                if not detail or (c.detail and c.detail in reason):
                    return c
        return None

    def still_open(self) -> str:
        """The sentence that takes the place of "every part is backed" while a check on a part
        that has to be true is open; "" when none is. The part's own line, below, names it."""
        n = sum(len(open_checks(a, self.checks)) for a in self.assumptions)
        if not n:
            return ""
        it = "One check on it is" if n == 1 else f"{n} checks on it are"
        return f"{it} still open, see below."

    # ---- one line per rule

    def failed_check(self, c: CheckResult, a: Assumption) -> str:
        if c.check_name == "time":
            told = self.time_line(c, a)
            if told:
                return told
        if c.check_name == "sender":
            told = self.sender_line(c, a)
            if told:
                return told
        if c.check_name == "absence" and c.record_ids:
            kinds = Counter(self.case.record(r).kind for r in c.record_ids)
            held = " and ".join(_plural(n, k) for k, n in kinds.most_common())
            return (
                f"The phone records hold {e(held)} in that window, so this does not hold: "
                f"{self.said(a)}. Records: {self.cited(c)}."
            )
        if c.check_name == "count":
            m = _COUNTED.search(c.detail)
            if m:
                return (
                    f"The phone records hold {e(m[1])} {e(m[2])} where the claim needs "
                    f"{e(m[3])}: {self.said(a)}."
                )
        label = _CHECK_LABEL.get(c.check_name, c.check_name)
        rec = f" ({self.cited(c)})" if c.record_ids else ""
        return f"The {e(label)} check on the phone records{rec} does not match: {self.said(a)}."

    def time_line(self, c: CheckResult, a: Assumption) -> str | None:
        w = a.params.window
        recs = [self.case.record(r) for r in c.record_ids]
        recs = [r for r in recs if r.ts_utc is not None]
        if w is None or not recs:
            return None
        zone = _zone(w.tz) or _zone(self.case.zone_of(recs[0].source_id))
        if zone is None:
            return None
        z, zname = zone
        times = list(dict.fromkeys(_clock(r.ts_utc.astimezone(z)) for r in recs if r.ts_utc))
        what = recs[0].kind if len({r.kind for r in recs}) == 1 else "record"
        phones = {r.source_id for r in recs}
        who = (
            "Both phones record"
            if len(phones) == 2
            else f"All {len(phones)} phones record"
            if len(phones) > 2
            else "The phone records"
        )
        it = f"the {what}" if len(times) == 1 else "it"
        out = [
            f"{e(who)} {e(it)} at {e(' and at '.join(times))} ({e(zname)}), "
            f"not \u201c{q(w.raw)}\u201d as the claim states."
        ]
        for r in recs:
            if r.offset_min is None or r.ts_utc is None or not r.ts_raw:
                continue
            own = r.ts_utc.astimezone(z).utcoffset()
            if own is not None and int(own.total_seconds() // 60) != r.offset_min:
                note = e(epoch_note(r.ts_raw, r.ts_utc))
                out.append(
                    f"{self.phone(r.source_id)} prints it in {e(_offset(r.offset_min))} "
                    f"as \u201c{q(r.ts_raw)}\u201d{note}, not in {e(zname)}."
                )
        out.append(f"Records: {self.cited(c)}.")
        return " ".join(out)

    def sender_line(self, c: CheckResult, a: Assumption) -> str | None:
        recs = [self.case.record(r) for r in c.record_ids]
        saved: dict[str, list[str]] = {}
        for r in recs:
            if r.sender:
                names = saved.setdefault(r.sender, [])
                if r.saved_as and r.saved_as not in names:
                    names.append(r.saved_as)
        people = a.params.person_ids or a.params.sent_by
        if not saved or not people:
            return None
        who = " or ".join(self.names.html(p) for p in people)
        froms = " and ".join(
            q(acct)
            + (
                " (saved as " + ", ".join(f"\u201c{q(n)}\u201d" for n in names) + ")"
                if names
                else ""
            )
            for acct, names in saved.items()
        )
        copies = "Every copy was" if len(recs) > 1 else "It was"
        return (
            f"No copy of the message came from {who}. {copies} sent from {froms}. "
            f"Records: {self.cited(c)}."
        )

    def line(self, reason: str) -> tuple[tuple[str, ...] | None, str]:
        """(group key, plain line HTML) for one reason; reasons with one key share a line."""
        m = _RULE.match(reason)
        rule = m[1] if m else ""
        a = self.assumption_in(reason)
        pending = PENDING in reason
        tail = " It counts once you confirm it." if pending else ""

        ignored = _IGNORED.match(reason)
        if ignored:
            n = int(ignored[1])
            return None, e(f"Left out {_plural(n, 'item')} that belong to other claims.")

        if rule == "1a" and a is not None:
            c = self.check_in(reason, a)
            if c is not None:
                line = self.failed_check(c, a)
                if AGENT_CONFIRMED in reason:
                    line += " An expert confirmed this failure."
                return None, line + tail

        if rule.startswith("5"):  # rules 0.12.0: the parts of the claim
            return None, self.part_line(rule, reason)

        if rule == "1c":
            told = self.near_line(reason)
            if told is not None:
                return None, told

        rec = _RECORD.match(reason)
        if rec and a is not None:
            rid, verb = rec[1], rec[2]
            found = _HOW.search(reason[rec.end() :])
            how = found[1] if found else ""
            side = rule == "3d" and "non-core" in reason
            key = (rule, verb, a.id, how, str(pending), str(side))
            return key, rid  # finished in `lines`, which joins a group's records

        if rule == "3d" and a is not None and "check" in reason:
            c = self.check_in(reason, a, detail=False)
            label = _CHECK_LABEL.get(c.check_name, c.check_name) if c else "a"
            return None, (
                f"A {e(label)} check failed on a side point of the claim, which keeps it "
                f"from being supported: {self.said(a)}."
            )

        if rule in ("2d", "3g") and a is not None:  # rules 0.11.0: a count and its records
            return None, self.count_line(rule, reason, a)
        if rule == "2" and a is not None:
            if "is not covered" in reason:
                if a.template_id in CLAIM_ONLY_TEMPLATES:
                    return None, (
                        f"Still open: {self.said(a)}. No record can settle it, because it is about "
                        "the claim's own words. An expert says whether the date is wrong."
                    )
                if "is proposed, but no expert has confirmed it" in reason:
                    return None, (
                        f"Not established: {self.said(a)}. Who uses the phone is proposed but "
                        "not confirmed by an expert yet."
                    )
                need = _NEEDS.get(a.kind, "It needs a passing check or an expert's acceptance.")
                return None, f"Not established: {self.said(a)}. {e(need)}"
            # the tier right after this assumption's own quoted text: the text can quote
            # anything, "covered at tier derived by" included
            head = f"'{a.text}' "
            at = reason.find(head)
            cov = _COVERED_AT.match(reason, at + len(head)) if at >= 0 else None
            if cov:
                by = _TIERS.get(cov[1], cov[1].replace("_", " "))
                left = open_checks(a, self.checks)
                if left:
                    its = " and ".join(left) + (" check is" if len(left) == 1 else " checks are")
                    return None, f"Rests on {e(by)}; its {e(its)} still open: {self.said(a)}."
                return None, f"Shown by {e(by)}: {self.said(a)}."

        still = self.still_open() if rule == "3" else ""
        if rule == "3" and "expert-confirmed" in reason:
            if still:
                return None, e(f"An expert accepted evidence for this claim. {still}")
            return None, e(
                "Every part of the claim that has to be true is backed, and an expert accepted "
                "the supporting evidence."
            )
        if rule == "3c'":
            return None, e(
                "Every part of the claim that has to be true passed Mabillon's checks against the "
                "phone records. No model label and no reviewer was used, and no expert has "
                "confirmed it. You can confirm or override it."
            )
        if rule == "3c''" and a is not None:  # rules 0.8.0
            # "waits for an expert to accept a supporting record" only where nothing else holds
            # the claim: an accepted record lifts no other rule (Claude duet on e764eda)
            then = (
                "so the claim waits for an expert to accept a supporting record."
                if self.owner_rule_alone
                else "so its checks alone cannot make it supported."
            )
            return None, (
                f"Passed Mabillon's checks against the phone records, but it names a person "
                f"only through the phone-owner stipulation: {self.said(a)}. "
                + e(f"Whose phone it is does not say who used it, {then}")
            )
        if rule == "3" and "reviewed by counsel" in reason:
            if still:
                return None, e(
                    "Counsel, not an expert, accepted some of the evidence for this claim. "
                    f"{still} This is work product; an expert can confirm or override it."
                )
            return None, e(
                "Every part of the claim that has to be true is backed, and some of the support "
                "was accepted by counsel, not an expert. This is work product; an expert can "
                "confirm or override it."
            )
        if rule == "3" and "AI-reviewed" in reason:
            if still:
                return None, e(
                    "The support for this claim rests on the AI reviewer, not an expert. "
                    f"{still} You can confirm or override it."
                )
            return None, e(
                "Every part of the claim that has to be true is backed, but the support rests on "
                "the AI reviewer, not an expert. You can confirm or override it."
            )
        if rule == "3a":
            return None, e("No check settles any part of this claim.")
        if rule == "3c":
            waiting = _WAITING.search(reason)
            line = (
                "No expert or counsel has accepted supporting evidence on an observed phone "
                "record that counts for this claim yet. AI review sorts evidence but cannot make "
                "a claim supported."
                if "by an expert" in reason
                else "Neither an expert nor the AI reviewer has accepted supporting evidence on an "
                "observed phone record yet."
            )
            if waiting:
                n = int(waiting[1])
                verb = "waits" if n == 1 else "wait"
                line += f" {_plural(n, 'record')} the AI reviewer accepted {verb} for you."
            return None, e(line)
        if rule == "3e":
            return None, e(
                "The claim's central point was never tested: no check covers what this kind of "
                "claim turns on."
            )
        if rule == "3f" and a is not None:
            return None, (
                f"{self.said(a)} rests on AI review alone, which cannot carry this kind of "
                "claim. It needs a check or an expert."
            )
        return None, self.names.html(reason)

    def part_line(self, rule: str, reason: str) -> str:
        """Rule 5's lines (rules 0.12.0): what the parts of the claim rest on, who decided them,
        and why they do not carry the claim yet."""
        if _PART_WAITS.match(reason):
            return e(PARTS_WAIT)
        m = _PART_DIFFERS.match(reason)
        if m and all(self.case.record(i).source_id for i in m[3].split(", ")):
            links = self.records(m[3].split(", "), most=5, stance=Stance.CONTRADICTS)
            return (
                f"The records say something else than \u201c{q(_unrepr(m[2], m[1]))}\u201d: "
                f"{links}. {e(_sentence(m[4]))}"
            )
        m = _PART_RESTS.match(reason)
        if m:
            on: list[str] = []
            ids: list[str] = []
            for one in _rests_on(m[3]):
                found = _SEARCHED.fullmatch(one)
                if found:
                    n = int(one.split()[0])
                    on.append(f"{e(_plural(n, 'record'))} found by a search ({q(found[2])})")
                elif self.case.record(one).source_id:
                    ids.append(one)
                elif one != "no record":
                    on.append(self.names.html(one))
            if ids:
                on.insert(0, self.records(ids, most=5, stance=Stance.SUPPORTS))
            none = "the expert's own word" if m[4] == _OWN_FINDING else "no record"
            rests = f" rests on {'; '.join(on) or e(none)}"
            return f"\u201c{q(_unrepr(m[2], m[1]))}\u201d{rests}. {e(_sentence(m[4]))}"
        text = reason.partition(": ")[2]
        return reason_html(self.names.html, f"Rule 5: {text[:1].upper()}{text[1:]}").partition(
            ": "
        )[2]

    def count_line(self, rule: str, reason: str, a: Assumption) -> str:
        """Rules 2d and 3g: what an expert's decisions leave of a number the claim states."""
        counted = {i for c in self.checks if c.assumption_id == a.id for i in c.record_ids}
        tail = reason[reason.find(f"'{a.text}' ") + len(a.text) + 3 :]
        ids = [i for i in tail.rstrip(".").split(": ")[-1].split(", ") if i in counted]
        links = self.records(ids, most=5, assumption=a.id, stance=Stance.SUPPORTS) if ids else ""
        if rule == "3g":
            left = re.search(r"; (.*?)\. Dismissed: ", tail)
            return (
                f"An expert dismissed {_plural(len(ids), 'record')} that the count includes: "
                f"{self.said(a)}. {e(_sentence(left[1] if left else ''))} Dismissed: {links}."
            )
        why = tail.partition("its count check did not pass, and ")[2].rstrip(".")
        if ids:
            why = "no expert has decided yet whether every record belongs to it"
        return f"The number is not settled: {self.said(a)}. {e(_sentence(why))}" + (
            f" Waiting: {links}." if ids else ""
        )

    def group_line(self, key: tuple[str, ...], rids: list[str]) -> str:
        rule, verb, aid, how, pending, side = key
        a = next(x for x in self.assumptions if x.id == aid)
        many = len(rids) > 1
        if rule == "3d'":  # rules 0.6.0: listed, not blocking
            links = self.records(rids, most=5, assumption=a.id, stance=Stance(verb))
            return (
                f"{e('A model labelled ' + _plural(len(rids), 'record') + ' as leaving this open')}"
                f": {self.said(a)}. {e('Nobody has reviewed ' + ('them' if many else 'it'))}. "
                + e(
                    "Mabillon's time check worked the time out from the phone records, so the "
                    "label does not block support by code checks. You can review it."
                )
                + f" {'Records' if many else 'Record'}: {links}."
            )
        who = _plural(len(rids), "record") if many else "A record"
        verb_s = verb if not many else verb[:-1]  # contradicts -> contradict
        where = "a side point of the claim" if side == "True" else "this"
        out = f"{e(who)} {e(verb_s)} {e(where)}: {self.said(a)}."
        if how == "accepted by an expert":
            out += " An expert accepted " + ("each." if many else "it.")
        elif how == "accepted by counsel, not an expert":
            out += " Counsel accepted " + ("each" if many else "it") + ", not an expert."
        elif how == "accepted by the AI reviewer":
            out += " The AI reviewer accepted " + ("each" if many else "it") + ", not an expert."
        elif how:
            out += " " + e(f"A model labelled {'them' if many else 'it'}; nobody has reviewed it.")
        if verb == "complicates":
            out += " Not dismissed yet."
        if pending == "True":
            out += " It counts once you accept it."
        links = self.records(rids, most=5, assumption=a.id, stance=Stance(verb))
        return out + f" {'Records' if many else 'Record'}: {links}."


def lines(
    conn: sqlite3.Connection,
    reasons: tuple[str, ...] | list[str],
    assumptions: list[Assumption],
    checks: list[CheckResult],
    evidence: list[EvidenceItem],
    *,
    names: Names | None = None,
    href: Href | None = None,
) -> list[Line]:
    """The verdict's reasons as plain lines, in the rules' order, each with the reasons it
    stands for. `href` maps a record id to the page that shows it (None: no link)."""
    return _written(conn, reasons, assumptions, checks, evidence, names, href)[0]


def numbered(
    conn: sqlite3.Connection,
    reasons: tuple[str, ...] | list[str],
    assumptions: list[Assumption],
    checks: list[CheckResult],
    evidence: list[EvidenceItem],
    *,
    names: Names | None = None,
) -> dict[str, str]:
    """The records `lines` names with a number, each as it names it (HTML, no link): "contact entry
    “Al” on Item 1 (2)". The report's appendix, which names records by id, says the same beside
    the id."""
    return _written(conn, reasons, assumptions, checks, evidence, names, None)[1]


def _written(
    conn: sqlite3.Connection,
    reasons: tuple[str, ...] | list[str],
    assumptions: list[Assumption],
    checks: list[CheckResult],
    evidence: list[EvidenceItem],
    names: Names | None,
    href: Href | None,
) -> tuple[list[Line], dict[str, str]]:
    w = _Writer(conn, assumptions, checks, evidence, names or Names(conn), href)
    w.owner_rule_alone = owner_rule_alone(reasons)
    out: list[Line] = []
    groups: dict[tuple[str, ...], tuple[Line, list[str]]] = {}
    for reason in reasons:
        key, text = w.line(reason)
        same = next((ln for ln in out if ln.html == text), None) if key is None else None
        if same is not None and reason.startswith(("Rule 1c: ", "Rule 5c: ")):
            # one record named on two assumptions is one line, and so are the undecided parts
            same.reasons.append(reason)
            continue
        if key is None:
            out.append(Line(text, [reason]))
            continue
        if key in groups:
            line, rids = groups[key]
            line.reasons.append(reason)
            rids.append(text)
        else:
            line = Line("", [reason])
            groups[key] = (line, [text])
            out.append(line)
    for key, (line, rids) in groups.items():
        line.html = w.group_line(key, rids)
    texts, with_number = w.finish([ln.html for ln in out])
    for ln, text in zip(out, texts, strict=True):
        ln.html = text
    return out, with_number
