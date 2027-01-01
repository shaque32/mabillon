"""Count again the totals a page states about claims, evidence, files and the audit log.

check_counts.py counts records on the Selection, Timeline and Gaps pages. This reads every other
count Mabillon prints in its own words ("18 records it reads as support", "133 claims need you",
"Imported 3,954 rows of 5,087 rows read") and counts the stored rows it stands for. `sweep` then
goes through the page's own words, source text left out, and reports every count of something
that no check here or in check_counts.py read.

Read-only, and imports nothing from Mabillon.
"""

from __future__ import annotations

import html
import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from itertools import combinations
from zoneinfo import ZoneInfo

from eval.fidelity import no_answers
from eval.fidelity.case_facts import entry_for
from eval.fidelity.check_counts import Counts, Rec, number, plain, when, words
from eval.fidelity.near_misses import CLAIM_DATE, is_date, near
from eval.fidelity.search_log import SearchLog
from eval.fidelity.usable import Usable

N = r"(\d[\d,]*)"
ABOUT_MINUTES = 8  # how a time the document calls approximate is read (case01's signed sheet)
CUT = " ~ "  # where the source's own words stood
_KINDS = {
    "meaning": "Meaning of words",
    "identity": "Who is behind an account",
    "event": "Event or role",
    "time": "Time",
    "completeness": "Search coverage",
}
# A count of something: a number with one of these nouns within a few words after it.
_NOUN = (
    r"(?:messages?|calls?|records?|record\(s\)|items?|item\(s\)|claims?|claim\(s\)|accounts?|texts?"
    r"|files?|chats?|threads?|contacts?|rows?|persons?|people|phones?|entries|entry|paragraphs?"
    r"|attachments?|sources?|links?|assumptions?|checks?|events?|stretch(?:es)?|participants?"
    r"|quotes?|devices?|images?|changes?|answers?|decisions?|exhibits?|reviews?|rationales?"
    r"|rationale\(s\)|exchanges?|notes?|parts?|types?|tables?|flags?|cop(?:y|ies)|more|others?|not"
    r"|found|times?|dates?|sets?|acknowledged|need|withheld|failed|passed|supporting|contradicting"
    r"|message\(s\)|artifacts?|columns?|names?|conversations?|categories|sections?|to (?:review"
    r"|confirm))"
)
_COUNT = re.compile(
    rf"(?<![\w.:/#¶$-])(\d[\d,]*)(?![\w:%/-])(?!\.\d)(?= (?:[a-z-]+ ){{0,3}}?{_NOUN}(?!\w))"
)


# "2 messages and 1 call have a date before 1990": how many of a file's records have a date that
# cannot be their own (usable.py)
_UNUSED_DATES = rf"(?:{N} messages?(?: and {N} calls?)?|{N} calls?) (?:has|have) a date before 1990"

# Numbers that count nothing: places, ids, phone numbers, dates and lengths of time.
NOT_COUNTS = re.compile(
    r"\bpages? \d+(?: to \d+)?|\bparagraph \d+|\bItem \d+|\+?\d[\d() .-]{6,}\d"
    r"|\b\d{4}-\d\d-\d\d(?: \d\d:\d\d(?::\d\d)?)?|\b(?:asm|acct|msg|call|person|dev|stip|link|ev)"
    r":\S+|\b(?:January|February|March|April|May|June|July|August|September|October|November"
    r"|December) \d+, \d{4}|\d{1,2}:\d\d(?::\d\d)?(?: [AP]M)?"
    r"|\d+ (?:h|min|s)\b"
)
# Forms of words the checks above and in check_counts.py and check_statements.py read, so the
# sweep passes over them. A form that is not here is a finding.
# A bare number at the end of a line ("Why (3)", "Needs you 123"), which no noun follows.
_TAIL = re.compile(r"(?:^\W*|[a-z] |\()(\d[\d,]*)\W*$")
# Forms of those that are read above or in check_counts.py, or that count nothing (a row's own
# number, a dated month, the number that tells two records of one minute apart).
_TAILS = re.compile(
    rf"^\W*(?:Why|How each part is shown|Quiet stretches inside single threads) \({N}\)$"
    rf"|^(?:(?:Records found|Not established|Not tested|Contradicted by the records|Needs review"
    rf"|Account links Proposed|Unresolved|Confirmed by the expert|Rejected) {N})+$"
    rf"|(?:^|[a-z ~])\W*(?:[A-Z]\d+|{N}) of {N}\W*$|Showing {N} of {N}\.$"
    rf"|Other explanations to check \({N}\)$|confirm to finalize \({N}\):$|¶\d+$"
    rf"|^(?:Differences|In time order|Not compared) {N}$"
    rf"|^(?:Contradicted|Unproven|Supported) {N}$"
    rf"|(?:^|[a-z])(?:[A-Z][a-z][a-z] \d+(?:, \d{{4}})?)+$|(?:x|~|UTC) \(\d\)[.;]?$"
)
# Numbers that stand alone in their own box and are read above: the claims page's tiles and
# groups, the report's summary, and the rows and flags of the audit log.
_ALONE = re.compile(
    rf"<span class='n'>{N}</span>(?=<span class='name'>)|<span class='count[^']*'>{N}</span>"
    rf"|<table class='summary'>.*?</table>|(?<=<tr>)<td>{N}</td>(?=<td>\d{{4}}-)"
    rf"|(?<=<dt>Flags</dt>)<dd><a[^>]*>{N}</a></dd>",
    re.S,
)
READ = re.compile(
    "|".join(
        (
            # claim pages and the report's claims: Totals.claim
            rf"Mabillon found {N} record",
            rf"{N} contradicting or complicating items? to review",
            rf"supporting evidence: {N} item\(s\) accepted by the AI reviewer and {N} not",
            rf"{N} retrieved records were labeled irrelevant",
            rf"no usable answer to a question about {N} records? for this claim",
            rf"And {N} more, listed in the audit log's entry",
            rf"{N} model rationale\(s\) withheld",
            rf"{N} to review\W*$",
            rf"{N} records? (?:complicates?|contradicts?) this",
            rf"The phone records hold {N} (?:messages?|calls?)(?: and {N} (?:messages?|calls?))?"
            r" in that window",
            rf"The phone records hold {N} [a-z]+ where the claim needs {N}",
            rf"{N} records? found by a search|{N} found by the search",
            rf"; and {N} more\.",
            rf"[A-Z][a-z]+ the failed check cites \({N}\)",
            rf"and {N} more, listed under Rules' working",
            rf"\bholds (?:exactly|at least|at most|eq|ge|le) {N} (?:[a-z ]*?)(?:messages?|calls?)"
            r" between",
            # other explanations: Totals.others
            rf"{N} record\(s\) (?:point to someone|give (?:the|an) account's)",
            rf"Each is listed once, {N} record\(s\) in all",
            rf"The same words appear in {N} other message\(s\)",
            rf"hold {N} record\(s\) between these parties instead of {N}",
            rf"{N} record\(s\) on other (?:services, )?apps or calls",
            rf"\({N} other record\(s\)\)",
            # the case: Totals.case and Totals.cards
            rf"{N} claims? needs? you",
            rf"^\W*{N} claims\W*$",
            rf"{N} claim\(s\): (?:support|Contradiction) found",
            rf"{N} (?:rationales? withheld|items? not reviewed|to confirm)",
            rf"{N} near miss(?:es)? to answer",
            rf"{N} accepted by the AI reviewer|{N} dismissed by the AI",
            rf"{N} code checks, not confirmed|Show {N} claims?",
            rf"{N} model rationales? withheld|{N} acknowledged by the expert, {N} not yet",
            rf"{N} of {N} files? come from an untested|Format notices for {N} files?",
            rf"Imported (?:all )?{N} (?:records?|rows?)(?: of {N} (?:records?|rows?))? read"
            rf" from {N} (?:record types?|tables?)(?:; {N} parts? of the report not imported)?"
            rf"(?:\. {N} items? to review)?",
            rf"was not imported \({N} records?\)|{N} other artifacts in the LEAPP output",
            rf"^In ~ , {N} (?:records?|rows?) ",
            _UNUSED_DATES,
            rf"Those holding records \({N}\)",
            rf"(?:^|, |· ){N} (?:entries|flags?)\b",
            r"Expert actions: .*?\. Pipeline runs: .*",
            rf"{N} evidence items? stored; {N} answers called a record irrelevant; {N} labels?"
            rf" discarded; {N} reviewer failures?",
            # the Selection audit: Counts.selection; on a claim's page its one line is written again
            # from the case, every count in it, by the page's reader (page_sentences.py, quoting)
            rf"Selection audit: .*? quotes {N} messages? from {N} exchanges?;"
            rf"(?: {N} other messages?[^,.]*(?:, {N} of them between)?)?",
            rf"Found in {N} messages?|were found, in {N} messages?",
            r"(?:different punctuation|other symbols or numbers)"
            rf"(?: |, )(?:are )?in {N} (?:more )?messages?",
            rf"{N} messages? (?:is|are) just",
            rf"{N} not quoted",
            rf"{N} of the {N} not quoted|All {N} not quoted",
            rf"(?:quotes|tagged) (?:{N} of the {N}|all {N}) messages",
            rf"{N} messages? (?:more of this exchange (?:before|after)|more in between), not shown",
            rf"{N} more messages? in this exchange (?:is|are|may be) quoted",
            rf"quotes only part of {N} messages?",
            rf"{N} (?:tagged )?messages? (?:[^.]{{1,60}}? quotes? )?holds? two different texts",
            rf"within an hour of this exchange: (?:{N} of )?{N} messages?",
            rf"lists {N} quiet",
            rf"puts {N} sets of words in quotation marks, in {N} paragraphs?",
            rf"{N} (?:is|are) placed on a message; {N} not found(?:, {N} found but not placed)?"
            rf"(?:, {N} not looked up)?",
            rf"In the {N} exchanges? those quotes come from, {N} messages?",
            rf"{N} more quotes? not placed (?:is|are) listed above",
            rf"on {N} sources and at most {N} minutes apart",
            rf"it holds {N} messages? that the exchange there does not, and lacks {N} that"
            r" it holds",
            # the Timeline and Gaps: Counts.timeline, Counts.gaps
            rf"Exported values for these {N} records",
            rf": {N} found\b",
            rf"The phones (?:compared )?hold {N} records? within {N} min of it",
            rf"^\W*{N} more(?:, further from the stated time)?\W*$",
            rf"{N} records? in this series have no usable time",
            rf"holds {N} records? of any app",
            rf"The document states {N} dates or times; {N} could be compared",
            rf"{N} differs? from the records the sentence names by more than {N} min",
            rf"{N} speaks? of records that are absent",
            rf"{N} names? a record (?:that is not at|within) the stated time",
            rf"{N} (?:is|are) not at the stated time: the record the sentence names is more than"
            rf" {N} min from it",
            rf"{N} names? a record beside (?:a negation|other words about time)",
            rf"{N} names? a weekday the calendar",
            rf"{N} (?:is|are) at the stated time, and {N} names? no record",
            rf"{N} puts? a record on the other side",
            rf"^\W*{N} dates or times: .*",
            rf"The other {N} are not listed|{N} other is not listed",
            rf"{N} more stretches inside single threads",
            rf"would put at least {N} records",
        )
    )
)


# How each line on an import's own counts starts, by the name the import stored the count under.
_IMPORT_NOTES = {
    "tagged_file_ids_repeated": "File ids listed more than once",
    "calls_with_extra_parties_dropped": "Calls listing more than one caller",
    "messages_with_multiple_senders_first_kept": "Messages listing more than one sender",
    "calls_party_unattributed": "Calls naming a party without saying",
    "calls_with_no_party": "Calls that name no party",
    "values_contradicting_field_date_format": (
        "Time values that can only be read the other way round from the date format"
    ),
    "values_contradicting_stated_date_order": (
        "Time values that can only be read the other way round from the date order"
    ),
    "attachments_without_file_reference": "Attachments the package names without pointing",
    "messages_owner_marks_disagree": "Messages whose sender the package marks both",
    "messages_sides_written_twice": "Messages that name, or may name, two different senders",
    "calls_sides_written_twice": "Outgoing calls that name, or may name, two different callers",
    "messages_not_owner_mark_without_known_owner": "Messages whose sender is marked not the",
    "messages_app_notice_without_direction": "Notices an app put in a chat itself",
    "messages_direction_columns_disagree": "Messages whose direction columns disagree",
    "messages_direction_disagrees_with_owner_marks": "Messages whose stated direction disagrees",
    "calls_owner_marks_disagree": "Calls that mark the phone's owner on both sides",
    "calls_direction_disagrees_with_owner_marks": "Calls whose stated direction disagrees",
    "messages_not_shown_as_sent": "Messages the file does not show as sent",
    "messages_sender_also_receiver": "Messages whose sender is also listed among",
    "messages_direction_only_in_status": "Messages whose direction only the Status column",
    "calls_one_party_both_sides": "Calls naming one party as both caller and callee",
    "records_app_given_only_as_service_id": "Messages and calls that name no app but",
    "owner_marks_only_on_messages_held_twice": "Accounts the package marks as the phone owner's",
}


# the report's line for a supported claim, by what its verdict rests on
_SUPPORTED = {
    "checked": "Supported by the records (code checks)",
    "counsel_reviewed": "Supported (reviewed by counsel)",
    "ai_reviewed": "Supported (AI-reviewed)",
}


@dataclass(frozen=True)
class Named:
    """A stored check, as near_misses.py reads one."""

    id: str
    assumption: str
    name: str
    outcome: str
    records: list[str]
    detail: str
    searched: str = ""


@dataclass
class Tally:
    """One claim's evidence, by what a reviewer has decided on it."""

    verdict: str = ""
    basis: str | None = None
    override: bool = False
    signed: bool = False  # the expert confirmed the verdict, or set one
    open_support: int = 0
    ai_accepted: int = 0
    ai_dismissed: int = 0
    open_against: int = 0
    to_confirm: int = 0
    dismissed: int = 0
    irrelevant: int = 0
    accepted: int = 0  # by a person: the viewer shows these once nothing waits
    unanswered: int = 0  # the records the AI gave no usable answer about, as the log names them
    shown: int = 0
    withheld: int = 0
    untested: bool = True
    near: int = 0  # near misses that wait for an answer (rule 1c)
    parts: int = 0  # parts the claim search answered that nobody has decided
    parts_unread: bool = False  # what was decided on them may change the verdict, which is older
    near_records: int = 0  # the records those name
    owner_only: bool = False  # only the rule on phone owners holds it unproven
    by_part: Counter[str] = field(default_factory=Counter)
    # the records the open labels are on: one read for two parts of a claim is one record
    support_on: set[str] = field(default_factory=set)
    confirm_on: set[str] = field(default_factory=set)

    @property
    def cards(self) -> int:
        """The items the viewer beside a claim shows: what waits, or once nothing does, what a
        person accepted."""
        return sum(self.by_part.values()) or self.accepted

    @property
    def undecided(self) -> int:
        return self.open_support + self.open_against + self.to_confirm

    @property
    def held(self) -> bool:
        return self.verdict == "unproven" and not self.override

    @property
    def needs(self) -> bool:
        waiting = self.ai_accepted + self.open_support
        if self.parts_unread:
            return True
        return not self.signed and bool(
            (self.untested and self.held)  # one contradicted on the date it writes is settled
            or self.withheld
            or self.open_against
            or self.to_confirm
            or self.near
            or self.parts
            or self.ai_dismissed
            or (self.verdict != "supported" and (waiting or self.owner_only))
        )

    @property
    def finding(self) -> str:
        """The line of the report's summary this claim is counted on."""
        if self.override:
            return f"{self.group} (expert override)"
        if self.group == "Supported":
            return _SUPPORTED.get(self.basis or "", "Supported (expert-confirmed)")
        if self.group != "Unproven":
            return self.group
        if self.to_confirm:
            return "Contradiction found, confirm to finalize"
        if self.ai_accepted + self.open_support:
            return "Support found: do you agree?"
        return "Unproven, not tested" if self.untested else "Unproven"

    @property
    def group(self) -> str:
        return {"contradicted": "Contradicted", "supported": "Supported"}.get(
            self.verdict, "Unproven" if self.verdict else "Not audited"
        )


_FLAT = re.compile(r"</?(?:span|a|b|strong|em)\b[^>]*>")


def own_words(text: str) -> str:
    """A page's text with the source's own words (cited spans, quoted passages, a model's
    rationale) replaced by a mark, one line per block."""
    x = re.sub(r"(?s)<(style|script|blockquote|svg|title|head|form)\b.*?</\1>", CUT, text)
    x = re.sub(r"(?s)Model rationale \(inferred\):.*?(?=</span>|</p>|</div>)", CUT, x)
    x = re.sub(r"(?s)<span class=[\"'](?:q|mono|lt)[\"'][^>]*>.*?</span>", CUT, x)
    x = re.sub(r"</?(?:b|strong|em|span|a|code|time|small|abbr|i|u|sup|mark)\b[^>]*>", "", x)
    return html.unescape(re.sub(r"\s*(?:<[^>]+>\s*)+", "\n", re.sub(r"[ \t\n]+", " ", x)))


@lru_cache(maxsize=200_000)  # the planter reads the same lines again for every fault
def unread_part(line: str) -> str:
    """A line with every form of words a check reads, and every number that counts nothing,
    crossed out."""
    left = READ.sub(lambda m: "x" * len(m[0]), line)
    return NOT_COUNTS.sub(lambda m: "x" * len(m[0]), left)


class Totals:
    def __init__(self, counts: Counts, held_words: re.Pattern[str]) -> None:
        self.k = counts
        self.exact = ""  # the lines of the page its word reader held whole
        c = counts.c
        self.claims: dict[str, Tally] = {}
        core: dict[str, bool] = {}
        self.parts: dict[str, dict[str, str]] = defaultdict(dict)
        run = c.execute(
            "SELECT pipeline_run_id FROM verdicts ORDER BY decided_at_utc DESC, id DESC LIMIT 1"
        ).fetchone()
        for cid in c.execute(
            "SELECT id FROM claims WHERE status IN ('accepted', 'edited') ORDER BY id"
        ).fetchall():
            self.claims[cid[0]] = Tally()
        for cid, verdict, basis, note, why, by in c.execute(
            "SELECT claim_id, verdict, supported_basis, override_note, reasons_json,"
            " confirmed_by FROM verdicts WHERE pipeline_run_id = ?",
            run or ("",),
        ):
            if t := self.claims.get(cid):
                t.verdict, t.basis, t.override = verdict, basis, note is not None
                t.signed = by is not None
                rules = {r.split(":", 1)[0] for r in json.loads(why)}
                t.owner_only = {"Rule 3c''"} <= rules <= {"Rule 3c''", "Rule 3c"}
        logs = "SELECT payload_json FROM audit_log WHERE action = 'pipeline.claim' ORDER BY seq"
        for entry in (json.loads(p) for (p,) in c.execute(logs)):
            if t := self.claims.get(entry.get("claim_id")):
                t.unanswered = len(entry.get("no_answer") or ())
        asked: dict[str, dict[str, tuple[str, dict | None]]] = defaultdict(dict)
        for aid, cid, is_core, kind, form, params in c.execute(
            "SELECT id, claim_id, is_core, kind, template_id, params_json FROM assumptions"
        ):
            core[aid] = bool(is_core)
            self.parts[cid][aid] = kind
            if is_core and cid in self.claims:
                asked[cid][aid] = (form, json.loads(params).get("window"))
                # the calendar, about the date the claim writes, tests no record
                self.claims[cid].untested &= form == CLAIM_DATE
        search = SearchLog.of_case(c)
        self.rested: dict[str, set[int]] = {  # what the searches found that a claim's parts rest on
            cid: {int(y["found"]) for g in given for y in g.part.searches}
            for cid, given in search.given.items()
        }
        for cid, x in search.claims.items():
            if t := self.claims.get(cid):  # parts nobody decided, or decided since the verdict
                t.parts = x.waiting if t.held else 0
                t.parts_unread = x.unread and not t.override
        for cid, given in search.given.items():
            if (t := self.claims.get(cid)) and given and not t.held:
                t.untested = False  # an examiner's word on its parts settled it
        self._near(asked)
        acked = {
            json.loads(p or "{}").get("evidence_id")
            for (p,) in c.execute(
                "SELECT payload_json FROM audit_log WHERE action LIKE '%withheld%'"
                " OR action LIKE '%acknowledge%'"
            )
        }
        self.withheld = self.acked = 0
        for eid, rid, aid, cid, stance, why, kind, status in c.execute(
            "SELECT e.id, e.record_id, e.assumption_id, a.claim_id, e.stance, e.rationale,"
            " r.reviewer_kind,"
            " r.status FROM evidence_items e JOIN assumptions a ON a.id = e.assumption_id"
            " LEFT JOIN evidence_reviews r ON r.evidence_id = e.id AND r.seq ="
            " (SELECT MAX(seq) FROM evidence_reviews x WHERE x.evidence_id = e.id)"
        ):
            t = self.claims.get(cid)
            if t is None:
                continue
            if held_words.search(why or ""):
                self.withheld += 1
                self.acked += eid in acked
                t.withheld += eid not in acked
            if stance == "irrelevant":
                t.irrelevant += 1
                continue
            t.shown += 1
            human = kind in ("expert", "counsel") and status != "open"
            if human:
                t.dismissed += status == "dismissed"
                t.accepted += status in ("accepted", "counsel_accepted")
                continue
            t.by_part[aid] += 1
            if stance == "supports":
                t.ai_accepted += status == "ai_accepted"
                t.ai_dismissed += status == "dismissed"
                if status not in ("ai_accepted", "dismissed"):
                    t.open_support += 1
                    t.support_on.add(rid)
            elif status != "dismissed":
                confirm = stance == "contradicts" and core[aid]
                t.to_confirm += confirm
                if confirm:
                    t.confirm_on.add(rid)
                t.open_against += not confirm
        self.coverage = {
            counts.file.get(s, s): json.loads(p)
            for s, p in c.execute("SELECT source_id, payload_json FROM source_coverage")
        }
        self.log = [
            (when(t), a) for t, a in c.execute("SELECT at_utc, action FROM audit_log ORDER BY seq")
        ]

    def _near(self, asked: dict[str, dict[str, tuple[str, dict | None]]]) -> None:
        """What each claim's checks almost matched and nobody has answered."""
        said = {
            json.loads(p).get("check_id")
            for (p,) in self.k.c.execute(
                "SELECT payload_json FROM audit_log WHERE action LIKE 'near_miss.%'"
            )
        }
        checks = [
            Named(*r[:4], json.loads(r[4]), r[5])
            for r in self.k.c.execute(
                "SELECT id, assumption_id, check_name, outcome, record_ids_json, detail"
                " FROM check_results"
            )
        ]
        for cid, core in asked.items():
            t = self.claims[cid]
            if t.held:
                groups = near([k for k in checks if k.assumption in core], core)
                groups = [g for g in groups if not said.issuperset(k.id for k in g)]
                t.near = len(groups)
                t.near_records = len({tuple(g[0].records) for g in groups if not is_date(g)})

    # ---- a page

    def page(self, name: str, text: str) -> None:
        self.statements(name, text)
        self.untested(name, text)
        for part in re.split(r"<(?:summary|p class='meta')>(?=Exported values for these)", text)[
            1:
        ]:
            m = re.match(rf"Exported values for these {N} records", part)
            rows = part.split("</details>", 1)[0].count("<li>")
            self.k.same(name, "records listed", number(m and m[1]), rows, "Exported values")
        for m in re.finditer(rf"\bread as {N} minutes either side", text):
            self.k.same(name, "minutes about a time", number(m[1]), ABOUT_MINUTES, m[0])
        m = re.fullmatch(r"claim_(.+)\.html", name)
        if m:
            self.claim(name, m[1], text)
            self.sweep(name, text)
            return
        if name == "report.html":
            parts = re.split(r"(?=<div class=\"claim\" id=\")", text)
            for part in parts[1:]:
                cid = re.match(r"<div class=\"claim\" id=\"([^\"]+)\"", part)
                self.claim(name, cid[1] if cid else "", re.split(r"<h2", part, maxsplit=1)[0])
        if name == "claims.html":
            self.cards(name, text)
        self.case(name, text)
        self.sweep(name, text)

    def untested(self, page: str, text: str) -> None:
        cov = list(self.coverage.values())
        odd = sum(
            str((c.get("format_check") or {}).get("notice", "")).startswith("Untested") for c in cov
        )
        rx = rf"{N} of {N} files? comes? from an untested"
        self.each(
            page, "files of an untested format", rx, own_words(text), lambda _: (odd, len(cov))
        )

    def statements(self, page: str, text: str) -> None:
        """A count a claim states ("holds exactly 3 calls between"), as the page repeats it."""
        own = re.fullmatch(r"claim_(.+)\.html", page)
        at = (
            [(-1, own[1])]
            if own
            else [
                (m.start(), m[1])
                for m in re.finditer(
                    r"(?:id=[\"'](?:ids-)?|Claim (?:<[^>]*>)*|/claim\?id=|<td>(?:<[^>]*>)*)"
                    r"([A-Z]\d+)\b",
                    text,
                )
            ]
        )
        flat = _FLAT.sub(lambda m: " " * len(m[0]), text)
        for m in re.finditer(
            rf"\bholds (exactly|at least|at most|eq|ge|le) {N} ([a-z ]*?)(message|call)s? between",
            flat,
        ):
            cid = next((c for k, c in reversed(at) if k < m.start()), "")
            true = {
                (
                    p["count_op"],
                    p["expected_count"],
                    " or ".join(p.get("call_kinds") or ()),
                    "call" if "call" in self._apps(p) else "message",
                )
                for _, p in self._statements(cid)
                if p.get("expected_count") is not None
            }
            op = {"exactly": "eq", "at least": "ge", "at most": "le"}.get(m[1], m[1])
            says = (op, number(m[2]), m[3].strip(), m[4])
            self.k.same(page, "a claim's own count", says in true, True, f"{cid} {m[0]} {true}")
        for m in re.finditer(rf"\blasting {N} to {N} s\b", flat):
            cid = next((c for k, c in reversed(at) if k < m.start()), "")
            true = [p["duration_s"] for _, p in self._statements(cid) if p.get("duration_s")]
            says = [number(m[1]), number(m[2])]
            self.k.same(page, "a claim's own length", says in true, True, f"{cid} {m[0]} {true}")

    def each(
        self, page: str, kind: str, rx: str, text: str, true: Callable[[re.Match[str]], object]
    ) -> None:
        """Every place a sentence of this form stands: its counts, in order, against the rows."""
        for m in re.finditer(rx, text):
            says = tuple(number(x) for x in m.groups() if x is not None and x[:1].isdigit())
            want = true(m)
            want = want if isinstance(want, tuple) else (want,)
            self.k.same(page, kind, says, want, m[0])

    # ---- a claim

    def claim(self, page: str, cid: str, text: str) -> None:
        t = self.claims.get(cid)
        if t is None:
            self.k.unread(page, cid, "a claim the case does not hold")
            return
        self.waiting(page, t, text)
        x = own_words(text)
        for m in re.finditer(rf"{N} records? found by a search|{N} found by the search", x):
            on = number(m[1] or m[2]) in self.rested.get(cid, ())
            self.k.same(page, "records a part's search found", on, True, m[0])

        def say(kind: str, rx: str, true: object) -> None:
            self.each(page, kind, rx, x, lambda _: true)

        say("labeled irrelevant", rf"{N} retrieved records were labeled irrelevant", t.irrelevant)
        asked = "no usable answer to a question about"
        say("records with no answer", rf"{asked} {N} records? for this claim", t.unanswered)
        left = t.unanswered - no_answers.SHOWN
        say("records with no answer", rf"And {N} more, listed in the audit log's entry", left)
        places: list[int] = []
        for pos in re.findall(r"<span class='pos'[^>]*>([^<]*)</span>", text):
            at = re.fullmatch(rf"(?:({re.escape(cid)})|{N}) of {N}", pos)
            of = number(at and at[3])
            true = len(self.claims) if at and at[1] else t.cards
            self.k.same(page, "place in a list", of, true, pos)
            if at and at[2]:
                places.append(number(at[2]))
        true = list(range(1, len(places) + 1))
        self.k.same(page, "place in a list", places, true, "the items' places")
        self.told_apart(page, text)
        order = [int(n) for n in re.findall(r"aria-label='Item (\d+) of \d+'><header", text)]
        self.each(
            page,
            "items to review",
            rf"aria-label='Item {N} of {N}'",
            text,
            lambda m: (min(number(m[1]), t.cards), t.cards),
        )
        if order:
            true = list(range(1, t.cards + 1))
            self.k.same(page, "items to review", order, true, "the items' numbers")
        self.checklist(page, cid, t, text)
        self.why(page, cid, text, x)
        self.others(page, cid, text)
        self.cited_by_check(page, cid, text)

    def told_apart(self, page: str, text: str) -> None:
        """Records of one name on a claim's page are told apart by number, 1 to how many."""
        named: dict[str, dict[int, set[str]]] = defaultdict(lambda: defaultdict(set))
        for rid, label in re.findall(
            r" title='((?:msg|call|contact|loc|att):[^']*)'>"
            r"((?:(?! title='|</a>).)*? \(\d+\))</(?:a|span)>",
            text,
            re.S,
        ):
            if m := re.search(r"^(.*) \((\d+)\)$", plain(label)):
                named[m[1]][int(m[2])].add(rid)
        for name, by in named.items():
            says = sorted((n, len(ids)) for n, ids in by.items())
            true = [(n, 1) for n in range(1, len(by) + 1)]
            self.k.same(page, "records of one name", says, true, name)
            ids = [i for got in by.values() for i in got]
            self.k.same(page, "records of one name", len(ids), len(set(ids)), name)

    def waiting(self, page: str, t: Tally, text: str) -> None:
        """What a claim's page, its card and the report say waits on the reviewer."""
        x = own_words(text)

        def say(kind: str, rx: str, true: object) -> None:
            self.each(page, kind, rx, x, lambda _: true)

        say(
            "support to review",
            rf"Mabillon found {N} records? it reads as support",
            len(t.support_on),
        )
        say(
            "contradictions to confirm",
            rf"Mabillon found {N} record\(s\) it reads as contradicting a core",
            len(t.confirm_on),
        )
        against = t.open_against + (0 if t.held and t.to_confirm else t.to_confirm)
        say("items against", rf"{N} contradicting or complicating items? to review", against)
        say(
            "support found",
            rf"supporting evidence: {N} item\(s\) accepted by the AI reviewer and {N} not",
            (t.ai_accepted, t.open_support),
        )
        say("rationales withheld", rf"{N} model rationale\(s\) withheld", t.withheld)
        say("near misses", rf"Mabillon found {N} records? close to what the claim", t.near_records)
        waits = r"Contradiction found, confirm to finalize \((\d+)\):"
        self.each(page, "contradictions to confirm", waits, x, lambda _: t.to_confirm)

    def checklist(self, page: str, cid: str, t: Tally, text: str) -> None:
        m = re.search(r"<section class='truths'>(.*?)</section>", text, re.S)
        if not m:
            return
        rows = re.findall(r"<span class='own p\d+'>(.*?)(?=<span class='own p|\Z)", m[1], re.S)
        self.k.same(page, "parts of a claim", len(rows), len(self.parts[cid]), "what must be true")
        states: Counter[str] = Counter()
        waits: list[tuple[str, int]] = []
        for r in rows:
            said = re.search(r"<span class='said'>([^<]*)", r)
            states[html.unescape(said[1]).split(" (")[0] if said else ""] += 1
            todo = re.search(rf"b-todo'>{N} to review", r)
            kind = re.search(r"<div class='meta'>([^<·]*) ·", r)
            n = number(todo and todo[1])
            waits.append((html.unescape(kind[1]) if kind else "", n))
            picks = len(re.findall(r"<label class='pick ", r))
            self.k.same(page, "items under a part", n, picks, plain(r))
        true = sorted((_KINDS[k], t.by_part[a]) for a, k in self.parts[cid].items())
        self.k.same(page, "items to review by part", sorted(waits), true, "what must be true")
        tally = re.search(r"<span class='tally'>(.*?)</span></div>", m[1], re.S)
        if tally and tally[1]:
            says = {
                html.unescape(k): number(n)
                for k, n in re.findall(rf"<span>([^<]*?) {N}</span>", tally[1])
            }
            self.k.same(page, "parts by state", says, dict(states), "what must be true")

    def why(self, page: str, cid: str, text: str, x: str) -> None:
        """The reasons' own counts: the records each names or links."""
        if m := re.search(r"<details class='why-tech why-all'><summary>Why \((\d+)\)</summary>(.*?)</details>", text, re.S):  # fmt: skip  # noqa: E501
            lines = re.search(r"<ul class='why-lines'>(.*?)</ul>", m[2], re.S)
            k = lines[1].count("<li>") if lines else 0
            self.k.same(page, "reasons", number(m[1]), k, "Why")
        if m := re.search(r"<summary>How each part is shown \((\d+)\)</summary>(.*?)</details>", text, re.S):  # fmt: skip  # noqa: E501
            self.k.same(page, "parts shown", number(m[1]), m[2].count("<li>"), "How each part")
        for li in re.findall(r"<li>((?:(?!</li>).)*?Records?: .*?)</li>", text, re.S):
            line = plain(li)
            n = re.match(rf"{N} records? (complicates?|contradicts?) this", line)
            held = re.match(
                rf"The phone records hold {N} (message|call)s?(?: and {N} (message|call)s?)? in",
                line,
            )
            links = re.findall(
                r"title='((?:msg|call|contact|loc|att|thr):[^']*)'",
                re.split(r"Records?: ", li, maxsplit=1)[1],
            )
            more = re.search(rf"; and {N} more\b", line)
            if n:
                stance = "complicates" if n[2].startswith("compl") else "contradicts"
                self.k.same(
                    page,
                    "records against a part",
                    number(n[1]),
                    len(links) + number(more and more[1]),
                    line,
                )
                k = self._against(cid, stance, "An expert accepted " in line)
                if number(n[1]) not in k:
                    self.k.unread(page, line, f"records against a part: the rows give {sorted(k)}")
            elif held:
                says = Counter(
                    {w: number(v) for v, w in ((held[1], held[2]), (held[3], held[4])) if w}
                )
                fits = [
                    c
                    for ids in self._cited(cid, "absence")
                    if (c := Counter("call" if i.startswith("call:") else "message" for i in ids))
                ]
                self.k.same(page, "records in a quiet window", says in fits, True, line)
                shown = len(links) + number(more and more[1])
                self.k.same(page, "records in a quiet window", sum(says.values()), shown, line)
        for m in re.finditer(rf"The phone records hold {N} ([a-z]+) where the claim needs", x):
            got = [
                d
                for (d,) in self.k.c.execute(
                    "SELECT r.detail FROM check_results r JOIN assumptions a"
                    " ON a.id = r.assumption_id WHERE a.claim_id = ? AND r.check_name = 'count'",
                    (cid,),
                )
            ]
            ok = any(re.search(rf"\bCounted {m[1]}\b", d) for d in got)
            self.k.same(page, "records a count check counted", ok, True, m[0])

    def _against(self, cid: str, stance: str, accepted: bool) -> set[int]:
        """How many records of a part carry this label: those a person accepted, or all but those
        one dismissed."""
        kept = "r.status = 'accepted'" if accepted else "COALESCE(r.status, '') != 'dismissed'"
        return {
            n  # two statements in the same words read as one part
            for (n,) in self.k.c.execute(
                "SELECT COUNT(*) FROM evidence_items e JOIN assumptions a ON a.id ="  # noqa: S608
                " e.assumption_id LEFT JOIN evidence_reviews r ON r.evidence_id = e.id AND r.seq ="
                " (SELECT MAX(seq) FROM evidence_reviews x WHERE x.evidence_id = e.id)"
                f" WHERE a.claim_id = ? AND e.stance = ? AND {kept} GROUP BY a.text",
                (cid, stance),
            )
        }

    def _cited(self, cid: str, name: str = "", failed: bool = False) -> list[list[str]]:
        return [
            json.loads(ids or "[]")
            for ids, n, o in self.k.c.execute(
                "SELECT r.record_ids_json, r.check_name, r.outcome FROM check_results r"
                " JOIN assumptions a ON a.id = r.assumption_id WHERE a.claim_id = ?",
                (cid,),
            )
            if (not name or n == name) and (not failed or o == "fail")
        ]

    def cited_by_check(self, page: str, cid: str, text: str) -> None:
        parts = re.split(r"<h3 class='ev-group'>", text)[1:]
        for part in parts:
            m = re.match(rf"([A-Z][a-z]+) the failed check cites \({N}\)</h3>", part)
            if not m:
                continue
            n = number(m[2])
            table = re.search(r"<table.*?</table>", part, re.S)
            body = re.sub(r"<thead>.*?</thead>", "", table[0], flags=re.S) if table else ""
            more = re.search(rf"cited-more'>and {N} more", part)
            shown = body.count("<tr") + number(more and more[1])
            self.k.same(page, "records a failed check cites", n, shown, m[0])
            fits = {len(ids) for ids in self._cited(cid, failed=True)}
            self.k.same(page, "records a failed check cites", n in fits, True, m[0])

    # ---- other explanations

    def others(self, page: str, cid: str, text: str) -> None:
        cards = re.split(r"(?=<div class='alt' data-kind=)", text)[1:]
        for m in re.finditer(rf"Other explanations to check \({N}\)", text):
            self.k.same(page, "other explanations", number(m[1]), len(cards), m[0])
        for part in cards:
            kind = re.search(r"data-kind='([^']*)'", part)
            fits = re.search(r"</p><ul>(.*?)</ul>(.*?)</div>", part, re.S)
            if not kind or not fits:
                self.k.unread(page, plain(part)[:120], "an other explanation no check reads")
                continue
            li = re.split(r"<li>", fits[1])[1:]
            ids = [i for x in li if (i := self._fit(x))]
            line = plain(part)[:150]
            more = re.search(rf"Showing {N} of {N}\.", fits[2])
            if more:
                self.k.same(page, "leads shown", number(more[1]), len(li), more[0])
            total = number(more[2]) if more else len(li)
            said = plain(re.split(r"<ul>", part, maxsplit=1)[0])
            for m in re.finditer(rf"Each is listed once, {N} record\(s\) in all", said):
                self.k.same(page, "leads found", number(m[1]), total, line)
            test = {
                "other_user": self._someone_else,
                "same_words": self._same_words,
                "day_boundary": self._day,
                "other_app": self._other_app,
                "app_quiet": self._quiet_app,
            }.get(kind[1])
            if test:
                test(page, cid, part, said, ids, total, line)
            elif more or re.search(r"\d+ [a-z ]*\w+\(s\)", said):
                self.k.unread(page, line, f"a count in '{kind[1]}' no check reads")

    def _fit(self, li: str) -> str:
        """The record a lead's line names, by its id."""
        for x in plain(li).split(" · "):
            if (
                x.split(":", 1)[0] in ("msg", "call", "contact", "acct", "loc", "att", "thr")
                and ":" in x
            ):
                return x.strip()
        return ""

    def _sides(self, params: dict[str, object]) -> list[set[str]]:
        """Each party a statement names, as the accounts it may stand for."""
        c, out = self.k.c, []
        for p in params.get("person_ids") or ():  # type: ignore[attr-defined]
            out.append(
                {
                    a
                    for (a,) in c.execute(
                        "SELECT account_id FROM identity_links WHERE person_id = ?"
                        " AND status != 'rejected'",
                        (p,),
                    )
                }
                | self._owner(p)
            )
        named = {*(params.get("account_ids") or ())}  # type: ignore[misc]
        for h in params.get("handles") or ():  # type: ignore[attr-defined]
            named |= {
                a
                for a, i, d in c.execute("SELECT id, identifier, display_name FROM accounts")
                if str(h).casefold() in ((i or "").casefold(), (d or "").casefold())
            }
        if named:
            out.append(self._same_party(named))
        return out

    def _owner(self, person: str) -> set[str]:
        """The accounts of the phones an examiner said a person used."""
        rows = self.k.c.execute(
            "SELECT a.id FROM accounts a JOIN stipulations s ON s.subject_id = a.device_id"
            " WHERE s.person_id = ? AND s.status != 'rejected'",
            (person,),
        )
        return {a for (a,) in rows}

    def _same_party(self, ids: set[str]) -> set[str]:
        """An account under each way its phone number, or its name on an app, is written."""

        def key(app: str, ident: str) -> tuple[str, str]:
            digits = re.sub(r"\D", "", ident.split("@")[0])
            return ("", digits[-10:]) if len(digits) >= 10 else (app, ident.casefold())

        rows = self.k.c.execute("SELECT id, app, identifier FROM accounts").fetchall()
        keys = {key(a, i) for x, a, i in rows if x in ids}
        return {x for x, a, i in rows if key(a, i) in keys}

    def _between(self, params: dict[str, object]) -> list[tuple[Rec, datetime]]:
        """The dated records between a statement's parties, on its phones."""
        sides = self._sides(params)
        if len(sides) < 2 or not all(sides):
            return []
        out = []
        dev = {
            s
            for d in params.get("device_ids") or ()  # type: ignore[attr-defined]
            for (s,) in self.k.c.execute("SELECT source_id FROM devices WHERE id = ?", (d,))
        }
        for r in self.k.timed:
            if dev and r.source not in dev:
                continue
            a, b = self.k.sides[r.id]
            if len(sides) == 2:  # one sent it and the other received it
                x, y = sides
                fits = bool((a & x and b & y) or (a & y and b & x))
                fits = fits or self._owners(r, params, sides)
            else:
                fits = all((a | b) & s for s in sides)
            if fits and r.at:
                out.append((r, r.at))
        return out

    def _owners(self, r: Rec, params: dict[str, object], sides: list[set[str]]) -> bool:
        """The record writes one side only, the statement's other party, and the phone that holds
        it has one confirmed owner, the statement's first or second person. A call log may leave
        the phone's own side blank, and so do the received texts of a LEAPP output."""
        a, b = self.k.sides[r.id]
        people = list(params.get("person_ids") or ())  # type: ignore[call-overload]
        if bool(a) == bool(b) or len(a | b) != 1:
            return False
        c = self.k.c
        if r.call:
            phones = [d for (d,) in c.execute("SELECT device_id FROM calls WHERE id = ?", (r.id,))]
        else:
            (kind,) = c.execute("SELECT kind FROM sources WHERE id = ?", (r.source,)).fetchone()
            (way,) = c.execute("SELECT direction FROM messages WHERE id = ?", (r.id,)).fetchone()
            if (kind, way, r.app) != ("leapp", "incoming", "Native Messages") or not a:
                return False
            sql = "SELECT id FROM devices WHERE source_id = ?"
            phones = [d for (d,) in c.execute(sql, (r.source,))]
        if len(phones) != 1:
            return False
        sql = (
            "SELECT DISTINCT person_id FROM stipulations WHERE kind = 'device_owner'"
            " AND status = 'confirmed' AND subject_id = ?"
        )
        owners = [p for (p,) in c.execute(sql, (phones[0],))]
        if len(owners) != 1 or people.count(owners[0]) != 1:
            return False
        at = people.index(owners[0])
        return (a | b) <= sides[1 - at] and not (a | b) & sides[at]

    def _statements(self, cid: str, *kinds: str) -> Iterator[tuple[str, dict[str, object]]]:
        for tid, p in self.k.c.execute(
            "SELECT template_id, params_json FROM assumptions WHERE claim_id = ?", (cid,)
        ):
            if not kinds or tid in kinds:
                yield tid, json.loads(p)

    def _apps(self, params: dict[str, object]) -> set[str]:
        return {str(x).casefold() for x in params.get("channels") or ()}  # type: ignore[attr-defined]

    def _on(self, r: Rec, params: dict[str, object]) -> bool:
        """The record is on an app (or is the call) a statement names, or it names none."""
        apps = self._apps(params)
        named = apps - {"call"}
        if r.call and "call" in apps:
            return not named or r.app.casefold() in named
        return not apps or r.app.casefold() in named

    @staticmethod
    def _inside(at: datetime, params: dict[str, object]) -> bool:
        w = params.get("window")
        if not isinstance(w, dict):
            return False
        a, b = when(w.get("start_utc")), when(w.get("end_utc"))
        return (a is None or a <= at) and (b is None or at <= b)

    def _copies_once(self, recs: list[Rec]) -> int:
        """Records, one that two phones both hold counted once."""
        seen: dict[tuple[object, ...], Counter[str]] = defaultdict(Counter)
        for r in recs:
            key = (r.call, r.app, self.k.flat.get(r.id, ""), r.at and r.at.replace(microsecond=0))
            seen[key][r.source] += 1
        return sum(max(by.values()) for by in seen.values())

    def _day(
        self, page: str, cid: str, part: str, said: str, ids: list[str], total: int, line: str
    ) -> None:
        true, moved = set(), set()
        for tid, p in self._statements(cid):
            w = p.get("window")
            # the line is said of a count and of a silence, not of an event nobody checked
            if tid not in ("message_count", "no_contact") or not isinstance(w, dict):
                continue
            if not w.get("tz") or not w.get("start_utc"):
                continue
            zone = next(iter(self.k.zone.values())) if w["tz"] == "" else _zone(str(w["tz"]))
            if zone is None:
                continue
            rs = [
                (r, t)
                for r, t in self._between(p)
                if self._on(r, p) and not (tid == "message_count" and r.call)
            ]
            stated = {r.id for r, t in rs if self._inside(t, p)}
            a, b = when(w["start_utc"]), when(w["end_utc"])
            lo, hi = (x and x.astimezone(zone).replace(tzinfo=t0) for x, t0 in ((a, UTC), (b, UTC)))
            utc = {r.id for r, t in rs if (not lo or lo <= t) and (not hi or t <= hi)}
            if stated ^ utc:
                true.add((len(utc), len(stated)))
                moved |= stated ^ utc
        for m in re.finditer(rf"hold {N} record\(s\) between these parties instead of {N}\.", said):
            pair = (number(m[1]), number(m[2]))
            fits = pair in true
            self.k.same(
                page, "records in a window read in UTC", fits, True, f"{m[0]} {sorted(true)}"
            )
        self.k.same(page, "records two time zones place apart", total, len(moved), line)

    def _other_app(
        self, page: str, cid: str, part: str, said: str, ids: list[str], total: int, line: str
    ) -> None:
        true, every = set(), {}
        same: dict[str, set[str]] = defaultdict(set)  # statements on one pair, window and apps
        for _, p in self._statements(cid):
            if not self._apps(p) - {"call"} or not p.get("window"):
                continue
            rs = [r for r, t in self._between(p) if self._inside(t, p) and not self._on(r, p)]
            true.add(len(rs))
            every |= {r.id: r for r in rs}
            sides = sorted(sorted(x) for x in self._sides(p))
            key = json.dumps([sides, p["window"], sorted(self._apps(p))], sort_keys=True)
            same[key] |= {r.id for r in rs}
        true |= {len(x) for x in same.values()}
        for m in re.finditer(rf"{N} record\(s\) on other [a-z, ]*apps or calls", said):
            self.k.same(page, "records on other apps", number(m[1]) in true, True, f"{m[0]} {true}")
        self.k.same(page, "leads found", total, len(every), line)

    def _quiet_app(
        self, page: str, cid: str, part: str, said: str, ids: list[str], total: int, line: str
    ) -> None:
        for m in re.finditer(rf"\({N} other record\(s\)\)", said):
            true = set()
            for _, p in self._statements(cid):
                for s in self.k.file:
                    true.add(
                        sum(
                            r.source == s and not self._on(r, p) and self._inside(r.at, p)
                            for r in self.k.timed
                            if r.at
                        )
                    )
            self.k.same(page, "records on other apps", number(m[1]) in true, True, f"{m[0]} {true}")

    def _same_words(
        self, page: str, cid: str, part: str, said: str, ids: list[str], total: int, line: str
    ) -> None:
        """Other messages of the conversation that hold the words the leads name."""
        m = re.search(rf"The same words appear in {N} other message\(s\)", said)
        self.k.same(page, "leads found", number(m and m[1]), total, line)
        used = {
            " ".join(words(html.unescape(x)))
            for x in re.findall(r"Uses “<span class=\"q\">([^<]*)</span>”", part)
        }
        quoted = [
            str(p.get("quoted_text")) for _, p in self._statements(cid) if p.get("quoted_text")
        ]
        claimed = {i for q in quoted for i in self.k.holding(q)}
        threads = {self.k.recs[i].thread for i in ids if i in self.k.recs}
        found = [
            r
            for t in threads
            for r in self.k.threads[str(t)]
            if r.id not in claimed and any(f" {u} " in x for u in used for x in self.k.runs[r.id])
        ]
        self.k.same(page, "messages holding the same words", total, self._copies_once(found), line)

    def _someone_else(
        self, page: str, cid: str, part: str, said: str, ids: list[str], total: int, line: str
    ) -> None:
        """The records that point to another user: each listed one is counted, and where the page
        lists only the first, the account's own "this is ..." messages are counted again."""
        ns = [
            number(m[1])
            for m in re.finditer(
                rf"{N} record\(s\) (?:point to someone|give (?:the|an) account's)", said
            )
        ]
        if not ns:
            self.k.unread(page, line, "how many records point to someone else is not read")
            return
        listed = set(ids)
        if "Showing " not in part:  # every lead is listed
            ok = max(ns) <= len(listed) <= sum(ns)
            self.k.same(page, "records that point to someone else", ok, True, f"{ns} {line}")
            return
        persons = {w for x in re.findall(r"shares no part of (.*?)[.(]", said + plain(part))
                   for w in words(x)}  # fmt: skip
        by = [{i for x in run for i in self._named(x, persons)} for run in self._searched_for(part)]
        own = {i for i in listed if i.startswith("msg:")}
        true = own.union(*by)
        self.k.same(page, "records that point to someone else", total, len(true), f"{ns} {line}")
        # each sentence's own: the names of its statements' accounts, and any message listed
        some = [set().union(*c) for k in range(1, len(by) + 1) for c in combinations(by[:8], k)]
        for n in ns:
            ok = any(len(b) <= n <= len(b | own) for b in some)
            self.k.same(page, "records that point to someone else", ok, True, f"{n} {line}")

    def _searched_for(self, part: str) -> list[list[str]]:
        """The accounts the page says it searched for names saved for them, by statement."""
        out = []
        for run in re.findall(r"names saved for (.*?)(?:;|\.?</p>)", part, re.S):
            named = re.findall(r"<span class=\"q\">([^<]*)</span>", run)
            out.append([html.unescape(x) for x in named])
        return out

    def _named(self, label: str, persons: set[str]) -> set[str]:
        """The records that give an account a name sharing no word with the claim's person."""
        c = self.k.c
        rows = c.execute(
            "SELECT id, app, identifier, display_name, device_id FROM accounts"
        ).fetchall()
        mine = [r for r in rows if f"{r[1]} {r[2]}" == label]
        got = {r[0]: r[3] for r in mine}
        got |= {
            i: n
            for i, n, x in c.execute("SELECT id, name, identifier FROM contacts")
            if any(entry_for(x or "", r[1], r[2]) for r in mine)
        }
        owners = {r[0] for r in rows if r[4]}
        ids = {r[0] for r in mine}
        on: dict[str, set[str]] = defaultdict(set)
        for r in self.k.messages:
            a, b = self.k.sides[r.id]
            on[str(r.thread)] |= a | b
        for t, title in c.execute("SELECT id, title FROM threads"):
            if len(others := on[t] - owners) == 1 and others <= ids:
                # a list of who is there is nobody's name
                own = [r[2] for r in rows if r[0] in on[t] & owners]
                if title and "\n" not in title and not any(x in title for x in own):
                    got[t] = title
        # a number alone is no name, nor is an address
        return {
            i
            for i, n in got.items()
            if re.search(r"[^\W\d_]{2}", n or "")
            and "@" not in (n or "")
            and not {w for w in persons & {*words(n)} if not w.isdecimal()}
        }

    # ---- the case

    def cards(self, page: str, text: str) -> None:
        """Each claim's card on the claims page, and the groups the claims stand in."""
        for part in re.split(r"(?=<li class='ncard' id='need-)", text)[1:]:
            part = part.split("</li>", 1)[0]
            cid = plain((re.search(r"<span class='idtag'>([^<]*)", part) or ["", ""])[1])
            t = self.claims.get(cid)
            if t is None:
                self.k.unread(page, cid, "a claim the case does not hold")
                continue
            self.waiting(page, t, part)
            chips = [plain(x) for x in re.findall(r"<span class='chip[^>]*>(.*?)</span>", part)]
            says = {re.sub(r"^\d+ (\w+?)s?\b", r"\1", c): number(c.split()[0])
                    for c in chips if c[:1].isdigit()}  # fmt: skip
            confirm = t.to_confirm if t.held else 0
            true = {
                "rationale withheld": t.withheld,
                "to confirm": confirm,
                "near miss to answer" if t.near == 1 else "near misses to answer": t.near,
                "item not reviewed": t.undecided - confirm,
                "accepted by the AI reviewer, not by you": t.ai_accepted,
                "dismissed by the AI reviewer, not by you": t.ai_dismissed,
                "dismissed": t.dismissed,
            }
            self.k.same(
                page, "what waits on a claim", says, {k: n for k, n in true.items() if n}, cid
            )
        cs = list(self.claims.values())
        by = Counter(t.group for t in cs)
        for n, name in re.findall(
            rf"<span class='n'>{N}</span><span class='name'>(?:<svg.*?</svg>)?<span>([^<]*)</span>",
            text,
        ):
            self.k.same(page, "claims by verdict", number(n), by[name], name)
        for sec in re.split(r"(?=<section class='group' id=')", text)[1:]:
            m = re.search(rf"<h2>.*?<span>([^<]*)</span></h2><span class='count[^']*'>{N}<", sec)
            if m:
                true = sum(t.needs for t in cs) if m[1] == "Needs you" else by[m[1]]
                self.k.same(page, "claims in a group", number(m[2]), true, m[1])
                for show in re.findall(rf"Show {N} claims?<", sec):
                    self.k.same(page, "claims in a group", number(show), true, f"Show {show}")
        flat = plain(text)
        untested = Counter(t.group for t in cs if t.untested and not t.override)
        basis = Counter(t.basis for t in cs if t.group == "Supported" and not t.override)
        for m in re.finditer(rf"{N} not tested\b", flat):
            self.k.same(page, "claims not tested", number(m[1]) in untested.values(), True, m[0])
        for m in re.finditer(rf"{N} code checks\b", flat):
            self.k.same(page, "claims code checks carry", number(m[1]), basis["checked"], m[0])
        m = re.search(rf"aria-label='{N} claims? by verdict: ([^']*)'", text)
        if m:
            says = {k: number(n) for n, k in re.findall(rf"(?:^|; ){N} ([A-Z][a-z]+)", m[2])}
            self.k.same(page, "claims by verdict", (number(m[1]), says), (len(cs), dict(by)), m[0])

    def case(self, page: str, text: str) -> None:
        x = own_words(text)
        cs = list(self.claims.values())
        need = sum(t.needs for t in cs)

        def say(kind: str, rx: str, true: object, where: str = x) -> None:
            self.each(page, kind, rx, where, lambda _: true)

        say("claims that need the reviewer", rf"{N} claims? needs? you", need)
        say("claims", rf"\n{N} claims\n", len(cs))
        found = sum(t.held and t.ai_accepted + t.open_support > 0 for t in cs)
        against = sum(t.held and t.to_confirm > 0 for t in cs)
        say("claims awaiting the reviewer", rf"{N} claim\(s\): support found", found)
        say("contradictions to confirm", rf"{N} claim\(s\): Contradiction found", against)
        left = sum(t.withheld for t in cs)
        say("rationales withheld", rf"{N} model rationale\(s\) withheld and not", left)
        say(
            "rationales withheld",
            rf"{N} model rationales? withheld: .*?{N} acknowledged by the expert, {N} not yet",
            (self.withheld, self.acked, self.withheld - self.acked),
        )
        labels = re.search(r"<table class='summary'>(.*?)</table>", text, re.S)
        if labels:
            says = {
                k: number(n) for k, n in re.findall(rf"<td>([^<]*)</td><td>{N}</td>", labels[1])
            }
            true = Counter(t.finding for t in cs)
            self.k.same(page, "claims by finding", says, dict(true), "the report's summary")
        self.imports(page, text, x)
        self.audit(page, text, x)
        self.run(page, text, x)

    def imports(self, page: str, text: str, x: str) -> None:
        """What each file's import counted: its own record of the tables it read, held against
        the rows the case stores."""
        cov = list(self.coverage.values())
        for sid, payload in self.k.c.execute("SELECT source_id, payload_json FROM source_coverage"):
            counts = json.loads(payload).get("counts") or {}
            for table in ("messages", "calls", "contacts", "accounts"):
                if table in counts:
                    n = self.k.c.execute(
                        f"SELECT COUNT(*) FROM {table} WHERE source_id = ?",  # noqa: S608
                        (sid,),
                    ).fetchone()[0]
                    self.k.same(page, "rows stored at import", counts[table], n, f"{sid} {table}")
        self.each(
            page, "files with a notice", rf"Format notices for {N} files?", x, lambda _: len(cov)
        )
        usable = Usable(self.k.c)
        odd = []
        for sid in sorted(usable.last):
            n = [
                sum(ts is not None and usable(sid, ts) is None for (ts,) in rows)
                for rows in (
                    self.k.c.execute(f"SELECT ts_utc FROM {t} WHERE source_id = ?", (sid,))  # noqa: S608
                    for t in ("messages", "calls")
                )
            ]
            odd += [tuple(x or None for x in n)] * any(n)
        says = [
            tuple(None if v is None else number(v) for v in (m[1], m[2] or m[3]))
            for m in re.finditer(_UNUSED_DATES, x)
        ]
        if says:  # a report with no such line: read_report.py
            self.k.same(page, "records with a date not used", says, odd, "a date before 1990")
        flat = plain(text)
        known = "|".join(re.escape(plain(f)) for f in sorted(self.coverage, key=len, reverse=True))
        named = rf"Mabillon did not read all of ({known or '(?!)'}|\S+) ?: "
        for m in re.finditer(
            named + rf"(?:Unverified format\. )?Imported (?:all )?{N}"
            rf" (?:record|row)s?(?: of {N} (?:record|row)s?)? read from {N}"
            r" (?:record types?|tables?)"
            rf"(?:; {N} parts? of the report not imported)?(?:\. {N} items? to review)?",
            flat,
        ):
            c = next((c for f, c in self.coverage.items() if plain(f) == m[1]), None)
            if c is None:
                self.k.unread(page, m[0], "an import of a file the case does not hold")
                continue
            tables = c.get("tables") or []
            got, read = (sum(t.get(k) or 0 for t in tables) for k in ("rows_imported", "rows_read"))
            says = tuple(number(v) for v in (m[2], m[3] or m[2], m[4], m[5]))
            true = (got, read, len(tables), len(c.get("not_imported") or []))
            self.k.same(page, "records imported", says, true, m[0])
        for part in re.split(r"(?=Mabillon did not read all of)", text)[1:]:
            m = re.match(named, plain(part[:900]))
            c = next((c for f, c in self.coverage.items() if m and plain(f) == m[1]), {})
            self.issues(page, c, part)
            lines = [plain(x) for x in re.split(r"<li>", part.split("</ul>", 1)[0])[1:]]
            if m := re.search(rf"\. {N} items? to review\.", plain(part[:900])):
                # the note on an unverified reader is an item too, printed in a line of its own
                true = len(lines) + (c.get("format_support") == "unverified")
                self.k.same(page, "items to review at import", number(m[1]), true, m[0])
            for line in lines:
                if m := re.search(rf": {N}\.$", line):
                    keys = [k for k, w in _IMPORT_NOTES.items() if line.startswith(w)]
                    true = (c.get("counts") or {}).get(keys[0]) if len(keys) == 1 else keys
                    self.k.same(page, "records an import notes", number(m[1]), true, line)

    def issues(self, page: str, c: dict[str, object], text: str) -> None:
        """Each line on what an import left out or could not read, against the import's record."""
        tables = {t.get("name", "").strip(): t for t in c.get("tables") or ()}  # type: ignore[attr-defined]
        absent = {t["name"]: t.get("records") for t in c.get("not_imported") or ()}  # type: ignore[attr-defined]
        for li in re.findall(r"<li>((?:(?!<li>|</li>).)*)</li>", text, re.S):
            line = plain(li)
            if m := re.match(rf"(.+?) was not imported \({N} records?\)", line):
                self.k.same(page, "records not imported", number(m[2]), absent.get(m[1]), line)
            elif m := re.match(rf"{N} other artifacts in the LEAPP output were not imported", line):
                self.k.same(page, "artifacts not imported", number(m[1]), len(absent), line)
                if k := re.search(rf"Those holding records \({N}\): (.*)", li, re.S):
                    named = k[2].count('<span class="q">')
                    self.k.same(page, "artifacts not imported", number(k[1]), named, line)
            elif m := re.match(rf"In (.+?) ?, {N} (?:records?|rows?) ", line):
                t = tables.get(m[1])
                see = re.search(r"\(see (.*?)(, \.\.\.)?\)$", line)
                at = [y.strip() for y in see[1].split(",")] if see else []
                n = number(m[2])
                sets = [
                    (count, (t or {}).get(where, {}).get(key, []))
                    for tally, where in (
                        ("flag_counts", "flagged_locators"),
                        ("rows_skipped", "skipped_locators"),
                    )
                    for key, count in ((t or {}).get(tally) or {}).items()
                ]
                held = [k for k, locs in sets if at and at == list(locs)[: len(at)]]
                self.k.same(page, "records an import flags", n in held, True, line)
                if see and not see[2]:
                    self.k.same(page, "records an import flags", len(at), n, line)

    def audit(self, page: str, text: str, x: str) -> None:
        """Log entries. The log grows as pages are opened, so a page may state any length from
        the end of the audit run to the length stored now, the same one each time."""
        said: int | None = None
        ran = max(
            (k for k, (_, a) in enumerate(self.log, 1) if a.startswith("pipeline.")), default=0
        )
        for m in re.finditer(rf"(?:^|, ){N} entries\b(?! for| from \()", x, re.M):
            n = number(m[1])
            ok = ran <= n <= len(self.log) and said in (None, n)
            self.k.same(page, "audit log entries", ok, True, f"{m[0]} of {len(self.log)}")
            said = n
            span = re.match(r" from (\S+) to (\S+?)\.? ", x[m.end() :])
            if span and 0 < n <= len(self.log):  # the times of the first entry and the last
                true = (self.log[0][0], self.log[n - 1][0])
                says = (when(span[1]), when(span[2]))
                self.k.same(page, "audit log entries", says, true, f"{m[0]}{span[0]}")
        flags = sum(a.startswith("flag") for _, a in self.log)
        self.each(page, "flags", rf"(?:^|· ){N} flags?\b|\nFlags\n{N}\n", x, lambda _: flags)
        for n, at in re.findall(rf"<tr><td>{N}</td><td>(\d{{4}}-[^<]*)</td>", text):
            t = self.log[number(n) - 1][0] if 0 < number(n) <= len(self.log) else None
            self.k.same(page, "audit log rows", t is not None and when(at) == t, True, f"{n} {at}")
        acts = re.search(r"Expert actions: (.*?)\. Pipeline runs: (.*?)\.(?: |$)", plain(text))
        if acts:
            says = {k: number(n) for k, n in re.findall(rf"([a-z_.]+) {N}(?:,|$)", acts[1])}
            true = Counter(a for (a,) in self.k.c.execute(
                "SELECT action FROM audit_log WHERE actor LIKE 'expert:%' AND action != 'view'"
            ))  # fmt: skip
            self.k.same(page, "expert actions", says, dict(true), acts[0])
            runs = Counter(
                s for (s,) in self.k.c.execute("SELECT status FROM pipeline_runs").fetchall()
            )
            says = {k: number(n) for k, n in re.findall(rf"([a-z_]+) {N}(?:,|$)", acts[2])}
            self.k.same(page, "audit runs", says, dict(runs), acts[0])

    def run(self, page: str, text: str, x: str) -> None:
        """The report's line on the audit run, its models' settings and its letter's lists."""
        c = self.k.c
        ran = c.execute(
            "SELECT payload_json FROM audit_log WHERE action = 'pipeline.claim'"
            " ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        last = json.loads(ran[0]) if ran else {}
        now = c.execute(
            "SELECT pipeline_run_id FROM verdicts ORDER BY decided_at_utc DESC, id DESC LIMIT 1"
        ).fetchone()
        # verdicts run again by the rules alone ask no model and store no evidence
        redone = bool(now) and last.get("run_id", now[0]) != now[0]
        self.each(
            page,
            "what the audit run stored",
            rf"{N} evidence items? stored; {N} answers called a record irrelevant; {N} labels?"
            rf" discarded; {N} reviewer failures?",
            x,
            lambda _: tuple(
                0 if redone else last.get(k)
                for k in (
                    "stored_items",
                    "irrelevant_labels",
                    "dropped_labels",
                    "reviewer_failures",
                )
            ),
        )
        models = re.search(r"<h[23]>Model runs</h[23]>(.*?)</table>", text, re.S)
        for cell in re.findall(r"<td class='mono'>(\{.*?\})</td>", models[1] if models else ""):
            stored = [json.loads(p) for (p,) in c.execute("SELECT params_json FROM model_runs")]
            ok = json.loads(html.unescape(cell)) in stored
            self.k.same(page, "a model's settings", ok, True, html.unescape(cell))
        letter = re.search(r"<pre class='letter'>(.*?)</pre>", text, re.S)
        lists = re.split(
            "(?:Reports produced so far|Files this request covers):", letter[1] if letter else ""
        )
        for part in lists if letter else ():
            says = [int(n) for n in re.findall(r"^ *(\d+)\. ", part, re.M)]
            self.k.same(page, "a letter's list", says, list(range(1, len(says) + 1)), "the letter")

    def sweep(self, page: str, text: str) -> None:
        """Every count of something the page states that no check has read. A count that repeats
        a stored check or statement word for word is the store's own (check_statements.py)."""
        text = _ALONE.sub("", text)
        for line in own_words(text).split("\n"):
            left = unread_part(line)
            for m in _COUNT.finditer(left):
                if self._stored(line, m):
                    self.k.read["counts repeated from a stored check"] += 1
                    continue
                if self._exact(line, m):
                    self.k.read["counts held with their whole line"] += 1
                    continue
                self.k.unread(page, line[max(0, m.start() - 60) :], "a count no check reads")
            left = _TAILS.sub("", left)
            m = _TAIL.search(left)
            if m and not self._stored(line, m) and not self._exact(line, m):
                self.k.unread(page, line[-90:], "a count no check reads")

    def _exact(self, line: str, m: re.Match[str]) -> bool:
        """The count, with the three words on each side of it, stands in a line the word reader
        held whole to what the case gives."""
        before = re.search(r"(?:\S+ ){0,3}$", line[: m.start()])
        after = re.match(r"\S+(?: \S+){0,3}", line[m.start() :])
        said = f"{before[0] if before else ''}{after[0] if after else ''}"
        # a heading and what stands beside it are joined there without a space
        return bool(after) and bool(re.search(rf"(?<![\d,.]){re.escape(said)}(?!\S)", self.exact))

    def _stored(self, line: str, m: re.Match[str]) -> bool:
        after = re.match(r"\S+(?: [^\s~]+){1,2}", line[m.start() :])
        before = re.search(r"[^\s~]+ $", line[: m.start()])
        key = (before[0] if before else "") + (after[0] if after else "")
        if not after:
            return False
        if not hasattr(self, "_texts"):
            c = self.k.c
            got = [x for r in c.execute("SELECT searched, detail FROM check_results") for x in r]
            got += [x for (x,) in c.execute("SELECT text FROM assumptions")]
            got += [  # why a claim was not tested, as the run logged it
                json.loads(x).get("not_tested")
                for (x,) in c.execute(
                    "SELECT payload_json FROM audit_log WHERE action = 'pipeline.claim'"
                )
            ]
            got += [
                r for (x,) in c.execute("SELECT reasons_json FROM verdicts") for r in json.loads(x)
            ]
            self._texts = " ".join(" ".join(x.split()) for x in got if x)
        return key in self._texts


def _zone(name: str) -> ZoneInfo | None:
    try:
        return ZoneInfo(name)
    except (ValueError, KeyError):
        return None
