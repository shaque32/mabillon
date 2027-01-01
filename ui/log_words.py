"""An audit-log entry in one plain sentence, for the review screen only.

The log stores each step as an action id and a JSON payload ("evidence.decide", {"evidence_id":
..., "status": "accepted", ...}). The Audit log and Activity pages say the step in words, and
the Audit log keeps the stored entry, which is what the hash chain covers, one click away under
"Stored entry". Nothing here is stored, hashed or exported.

A sentence uses only fields the code that writes the entry is known to set, and reads every one
with a fallback, so an older or odd entry still gets a row. An action with no sentence here
shows its action id and the start of its data. Text a source or the case holds (a name, a label,
a file name) is cited with q(), a reason or note an expert typed is marked with said() as the
rest of the screen marks it, and the rest is the tool's own words.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable, Iterable
from datetime import date
from typing import NamedTuple, Self

from core import pipeline
from core.audit import claim_search, near_miss, parts_of_claim, zone_hold
from core.audit.checks.claim_date import ClaimWeekdayCheck
from core.casework import jobs
from core.casework.cloud import MINOR_CONTENT
from core.identity.links import CITE_CLOSE, CITE_OPEN
from core.llm.cloud import model_name
from core.report.fmt import e, q, said, typed
from core.review import activity, reworded
from ui import parts as k
from ui import records

DECIDED = {
    "accepted": "Accepted",
    "counsel_accepted": "Accepted, as counsel,",
    "dismissed": "Dismissed",
    "open": "Reopened",
}
ASKED = "Asked again about"  # an audit, once the claim was reworded (core/review/reworded.py)
COUNTED = (("messages", "message"), ("calls", "call"), ("contacts", "contact"))
# a flag's kind (core/review/flags.py KINDS), as the object of "Flagged ..."
FLAGGED = {
    "wrong_label": "a label as wrong",
    "missed_record": "a record as missed",
    "verdict": "disagreement with the verdict",
}
# why the agent's answer was not used (core/audit/testability.py Outcome)
NOT_USED = {
    "invalid": "its answer could not be read",
    "refused": "Mabillon's own checks refused it",
    "outside": "it names something the claim does not",
    "mismatch": "it does not match the signed sheet",
}
# a page by the title it carries; one not listed goes by its name in core/review/activity.py
PAGES = {
    "/": "Case overview",
    "/claims": "Claims",
    "/identities": "People and accounts",
    "/selection": "Quoted messages",
    "/request-letter": "Request letter",
    "/request-letter.txt": "the request letter, as a file",
    "/timeline": "Timeline",
    "/gaps": "Gaps in the records",
    "/flags/summary.json": "the summary of flags, as a file",
    "/activity": "Examiner activity",
    "/activity.csv": "the examiner activity, as a file",
    "/report.html": "the report, as a file",
}
LEFT_OUT = 12  # lines of a document listed in words; its stored entry holds every one
# what core/pipeline.py writes when an audit did not finish
STOPPED = re.compile(r"stopped by (?P<who>.+) after (?P<done>\d+) of (?P<total>\d+) claims")
CLOSED = re.compile(rf"{jobs.CASE_CLOSED} after (?P<done>\d+) of (?P<total>\d+) claims")
FOUND_RUNNING = "found still marked running"
REFUSED_IMPORT = "refused on import: "  # core/casework/cases.py


class Said(NamedTuple):
    """An entry in words, as HTML."""

    head: str  # what happened, as one sentence with its full stop
    # what is read with it wherever it is said: what a search covered, that no model ran
    beside: tuple[str, ...] = ()
    more: tuple[str, ...] = ()  # quieter lines, for a page with room (the Audit log)
    reason: str = ""  # the reason or note the person typed, as they typed it (not HTML)


class Ids:
    """What a sentence calls the things an entry holds by id: here the ids themselves, for a
    page with no names at hand (Activity). The Audit log gives each its name (ui/log_steps.py).
    Every answer is HTML; "" or None where there is nothing to say."""

    at = ""  # the time the entry carries, for the one sentence that says what it stands for
    under = False  # the entry stands under its claim's name, so the claim is "it"

    def told(self, at: str = "", under: bool = False) -> Self:
        """The same names, for one entry (`at` and `under`)."""
        one = copy.copy(self)
        one.at, one.under = at, under
        return one

    def claim(self, claim_id: str) -> str:
        return f"claim {q(claim_id)}"

    def claims(self, claim_ids: Iterable[str]) -> str:
        """Several claims, by their names alone."""
        return ""

    def paragraph(self, paragraph_id: str) -> str:
        """A paragraph of the government's document, by the number printed beside it."""
        return ""

    def file(self, source_id: str) -> str:
        return q(source_id)

    def record(self, record_id: str) -> str:
        """The record and its place: "Message, item1.xlsx, Chats row 948"."""
        return "a record"

    def place(self, record_id: str) -> str:
        """Its place alone: "item1.xlsx, Chats row 948"."""
        return "a record"

    def exhibit(self, exhibit_id: str) -> str:
        return ""

    def pair(self, link_id: str) -> tuple[str, str] | None:
        """The account and the person a link joins."""
        return None

    def stipulation(self, stipulation_id: str) -> str:
        return ""

    def flagged(self, flag_id: str) -> str:
        """The claim a flag was set on."""
        return ""

    def clock(self, at_utc: str) -> str:
        return records.stamp(at_utc)


BY_ID = Ids()


# ---------------------------------------------------------------- reading a payload


def _s(p: dict, key: str) -> str:
    v = p.get(key)
    return v if isinstance(v, str) else ""


def number(p: dict, key: str) -> int | None:
    v = p.get(key)
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def strings(p: dict, key: str) -> list[str]:
    v = p.get(key)
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def claim_in(evidence_id: str, verdict_id: str = "") -> str:
    """The claim id inside an evidence id ("ev:asm:<claim>:<template>:<hash>|<record>|<hash>")
    or a verdict id ("vd:<claim>@<run>"), as core/contracts.py builds them; "" when the id has
    another shape. A claim id may itself hold colons ("claim:para:<hash>:1:7:2")."""
    # the record and its hash are the last two parts; a claim id typed by hand may hold a bar
    head = evidence_id.rsplit("|", 2)[0]
    if head.startswith("ev:asm:"):
        parts = head.removeprefix("ev:asm:").rsplit(":", 2)
        return parts[0] if len(parts) == 3 else ""
    if verdict_id.startswith("vd:") and "@" in verdict_id:
        return verdict_id.removeprefix("vd:").rpartition("@")[0]
    return ""


def claim_of(p: dict) -> str:
    """The id of the claim an entry is about; "" when it names none."""
    if _s(p, "page") == "/claim":
        return _s(p, "id")
    return _s(p, "claim_id") or claim_in(_s(p, "evidence_id"), _s(p, "verdict_id"))


def _claim(p: dict, n: Ids, before: str = "") -> str:
    """The claim an entry is about, as HTML, after a word such as " on "; "" when it names
    none."""
    cid = claim_of(p)
    return f"{before}{'it' if n.under else n.claim(cid)}" if cid else ""


def _which(p: dict, n: Ids) -> str:
    return _claim(p, n) or "a claim"


# ---------------------------------------------------------------- words


def actor(stored: str) -> tuple[str, str]:
    """Who took a step, as HTML: the name as the person typed it, and a quieter note after it
    (a bracketed one they typed, or that counsel is no expert). ("", "") is Mabillon itself."""
    kind, _, name = stored.partition(":")
    if kind == "system":
        return "", ""
    if stored in ("", activity.UNNAMED):
        return "No name entered", ""
    if kind == "counsel" and name:
        return typed(name), "defense lawyer, not an expert"
    role = records.by(stored) == stored or name.strip().casefold() in ("", "mabillon")
    if kind != "expert" or role:
        return typed(stored), ""  # a name that reads as a role, or as the tool, stays as stored
    noted = re.fullmatch(r"(\S.*?) (\(.+\))", name)
    return (typed(noted[1]), typed(noted[2])) if noted else (typed(name), "")


def by_name(stored: str) -> str:
    """The same in a sentence: "Asked for by Pat Examiner"."""
    name, note = actor(stored)
    return f"{name or 'Mabillon'}{f' ({note})' if stored.startswith('counsel:') else ''}"


def _noted(note: str) -> str:
    """A note the tool stored in its own words, with the case's words inside it (marked with
    core/identity/links.cite) shown as cited text."""
    out, rest = [], note
    while CITE_OPEN in rest:
        before, _, after = rest.partition(CITE_OPEN)
        cited, _, rest = after.partition(CITE_CLOSE)
        out.append(e(before) + q(cited))
    return "".join(out) + e(rest)


def _days(first: str, last: str) -> str:
    """ "Mar 10, 2026" or "Mar 10, 2026 to Mar 12, 2026", from two calendar dates."""
    named = []
    for day in dict.fromkeys((first, last)):
        try:
            d = date.fromisoformat(day)
        except ValueError:
            return ""
        named.append(f"{records.MONTHS[d.month - 1]} {d.day}, {d.year}")
    return " to ".join(named)


# ---------------------------------------------------------------- the case and its files


def _case_encrypt(p: dict, n: Ids) -> Said:
    files = number(p, "inputs_encrypted")
    if _s(p, "database") == "already encrypted":
        held = f": {k.count(files, 'more file', 'more files')}" if files is not None else ""
        return Said(f"Finished encrypting the case{held}. Its database was encrypted before.")
    held = f" and {k.count(files, 'file')}" if files is not None else ""
    return Said(f"Encrypted the case: its database{held}.")


def _case_backup(p: dict, n: Ids) -> Said:
    files, to = number(p, "files"), _s(p, "to")
    held = f": {k.count(files, 'file')}" if files is not None else ""
    return Said(f"Backed up the case{held}.", more=(f"To {q(to)}",) if to else ())


def left_out(p: dict) -> tuple[list[dict], list[dict]]:
    """What the reader left out of a document (core/casework/cases.py _left_out): its header and
    footer lines, and its footnote marks."""
    cut = p.get("left_out") if isinstance(p.get("left_out"), list) else []
    cut = [x for x in cut if isinstance(x, dict)]
    marks = [x for x in cut if x.get("why") == "footnote mark"]
    return [x for x in cut if x.get("why") != "footnote mark"], marks


def _case_import(p: dict, n: Ids) -> Said:
    lines, marks = left_out(p)
    more = []
    for what, one, cut in (
        ("headers or footers", "line", lines),
        ("footnote marks", "mark", marks),
    ):
        if not cut:
            continue
        words = [f"page {e(x.get('page'))}, “{q(_s(x, 'text'))}”" for x in cut[:LEFT_OUT]]
        if len(cut) > LEFT_OUT:
            words.append(f"{len(cut) - LEFT_OUT:,} more in the stored entry")
        more.append(f"Left out as {what}, {k.count(len(cut), one)}: {'; '.join(words)}.")
    name = _s(p, "original_name") or _s(p, "source_id")
    return Said(f"Added the file {q(name)} to the case.", more=tuple(more))


# what goes with a file or a person that is removed: one, and several
GONE = {
    "claims_removed": ("claim", "claims"),
    "links_removed": ("link to an account", "links to accounts"),
    "persons_removed": ("person", "people"),
    "stipulations_removed": ("withdrawn stipulation", "withdrawn stipulations"),
    "aliases_removed": ("other name", "other names"),
}


def _gone(p: dict, *fields: str) -> tuple[str, ...]:
    """What went with it, in one quieter line; none when nothing did."""
    gone = [k.count(some, *GONE[field]) for field in fields if (some := len(strings(p, field)))]
    return (f"Gone with it: {k.listed(gone)}.",) if gone else ()


def _remove_file(p: dict, n: Ids) -> Said:
    name, why = q(_s(p, "file_name") or _s(p, "source_id")), _s(p, "reason")
    if why.startswith(REFUSED_IMPORT):
        # Mabillon's own words, which name the file: cited whole, never left as a typed reason
        words = q(why.removeprefix(REFUSED_IMPORT))
        return Said(f"Took the file {name} back out: Mabillon could not use it.", more=(words,))
    gone = _gone(p, "claims_removed", "links_removed", "persons_removed", "stipulations_removed")
    return Said(f"Removed the file {name} from the case.", more=gone, reason=why)


def read_from(p: dict) -> list[str]:
    """What an import read: "1,031 messages", "18 calls", "8 contacts"."""
    counts = p.get("counts") if isinstance(p.get("counts"), dict) else {}
    return [k.count(counts[key], one) for key, one in COUNTED if number(counts, key) is not None]


def _import(p: dict, n: Ids) -> Said:
    counts = ", ".join(read_from(p))
    name = _s(p, "file_name") or _s(p, "source_id")
    return Said(f"Read {q(name)}{f': {counts}' if counts else ''}.")


def _import_rows(p: dict, n: Ids) -> Said:
    """The digest an import logs of the rows it stored (core/ingest/rows_digest.py): for each
    table a row count and one SHA-256. The sentence gives the counts; the hashes, which
    verify-bundle recomputes, are in the stored entry."""
    tables = p.get("tables") if isinstance(p.get("tables"), dict) else {}
    counts = [c for t in tables.values() if isinstance(t, dict) and (c := number(t, "rows"))]
    held = f": {k.count(sum(counts), 'row')} in {k.count(len(counts), 'table')}" if counts else ""
    return Said(f"Logged hashes of the rows stored from {n.file(_s(p, 'source_id'))}{held}.")


def format_notice(p: dict) -> str:
    """The notice the format check stored (core/ingest/tested.py), word for word: that wording
    says what was and was not tested and no more, so this module never says "tested" in words
    of its own. "" for an entry from before the notice was stored."""
    notice, version = _s(p, "notice").strip(), _s(p, "stated_version")
    # In an untested format's notice the stated version is the export's own text, so it is
    # cited, as the report cites it (FormatCheck.parts); a tested format's notice is one fixed
    # wording with nothing of the export's in it.
    if p.get("tested") is True or not version.strip():
        return e(notice)
    cut = f" {_s(p, 'version_kind')} {version} "
    if notice.count(cut) == 1:
        head, tail = notice.split(cut)
        return f"{e(head)} {e(_s(p, 'version_kind'))} {q(version)} {e(tail)}"
    # the version cannot be placed exactly: every run of it is cited, never left as ours
    return q(version).join(e(part) for part in notice.split(version))


def _import_format(p: dict, n: Ids) -> Said:
    source, notice = n.file(_s(p, "source_id")), format_notice(p)
    if notice:
        return Said(f"Checked the export format of {source}. {notice}")
    # an older entry: the format as stated, and "not tested" only where the entry says so
    fmt = " ".join(x for x in (_s(p, "format"), _s(p, "stated_version")) if x)
    untested = ", not tested with Mabillon" if p.get("tested") is False else ""
    return Said(f"Checked the export format of {source}: {q(fmt)}{untested}.")


def _case_event(verb: str) -> Callable[[dict, Ids], Said]:
    def make(p: dict, n: Ids) -> Said:
        days, words = _days(_s(p, "first_day"), _s(p, "last_day")), _s(p, "defined_as")
        more = (f"The document's words: “{q(words)}”",) if words else ()
        return Said(f"{verb} the event {q(_s(p, 'name'))}{f', {days}' if days else ''}.", more=more)

    return make


def _timeline_settings(p: dict, n: Ids) -> Said:
    changed = []
    for key, what, one in (
        ("tolerance_min", "how far a record may be from a stated time", "minute"),
        ("gap_hours", "the shortest quiet stretch listed", "hour"),
    ):
        v = p.get(key)
        if isinstance(v, list) and len(v) == 2 and v[0] != v[1] and isinstance(v[1], int):
            changed.append(f"{what}, from {e(v[0])} to {k.count(v[1], one)}")
    return Said(f"Changed the timeline settings{': ' + '; '.join(changed) if changed else ''}.")


def _set_cloud(p: dict, n: Ids) -> Said:
    if p.get("csam") is True:
        why = f"The case was marked as concerning {MINOR_CONTENT}."
        return Said("Set this case's AI to run on this computer.", (why,))
    if p.get("allowed") is not True:
        return Said("Set this case's AI to run on this computer.")
    stated = _s(p, "attestation")
    more = (f"The statement made then: “{e(stated)}”",) if stated else ()
    claude = model_name(_s(p, "model")) or "Claude"  # an older entry names no model
    return Said(f"Allowed cloud AI for this case: {e(claude)}, through Anthropic.", more=more)


def _bundle_export(p: dict, n: Ids) -> Said:
    more = []
    if isinstance(p.get("scope"), dict):
        more.append("It holds what the verdicts rest on. The stored entry counts what it left out.")
    elif p.get("scope"):
        more.append("It holds the whole case.")
    if p.get("counsel_confirmed") is True:
        more.append("The person exporting it confirmed that counsel had reviewed what it holds.")
    if p.get("encrypted") is True:
        more.append("It opens only with its own passphrase.")
    return Said(f"Exported a reproducibility bundle: {q(_s(p, 'file_name'))}.", more=tuple(more))


def _report_activity(p: dict, n: Ids) -> Said:
    if p.get("include") is True:
        return Said("Put the examiner activity in the report.")
    return Said("Left the examiner activity out of the report.")


# ---------------------------------------------------------------- the claims


def _claim_add(p: dict, n: Ids) -> Said:
    text = _s(p, "text")
    return Said(f"Added {_which(p, n)}{f': {q(text)}' if text else '.'}")


def _claims_proposed(p: dict, n: Ids) -> Said:
    read, made = strings(p, "paragraphs"), strings(p, "claims")
    dropped = len(p["drops"]) if isinstance(p.get("drops"), list) else 0
    what = (n.paragraph(read[0]) if len(read) == 1 else "") or k.count(len(read), "paragraph")
    found = f"proposed {k.count(len(made), 'claim')}" if made else "proposed no claim"
    named = f": {names}" if made and (names := n.claims(made)) else ""
    return Said(
        f"Read {what} of the government's document and {found}{named}.",
        ("Nothing is used until a person accepts it.",) if made else (),
        (f"{k.count(dropped, 'answer')} left out. The stored entry says why.",) if dropped else (),
    )


def _claim_status(p: dict, n: Ids) -> Said:
    was, now = _s(p, "was"), _s(p, "status")
    old, new = _s(p, "was_text"), p.get("text")
    # only an entry that carries new text is a rewording (an accept, a removal and a put back
    # store no text)
    reworded = isinstance(new, str) and new != old
    more = (f"Before: {q(old)}", f"Now: {q(new)}") if reworded and new and old else ()
    if was and now and was != now:
        return Said(f"Changed {_which(p, n)} from {q(was)} to {q(now)}.", more=more)
    return Said(f"{'Reworded' if reworded else 'Changed'} {_which(p, n)}.", more=more)


def _claim_type(p: dict, n: Ids) -> Said:
    was, now = (_s(p, field).replace("_", " ") for field in ("was", "claim_type"))
    back = f" from {q(was)} back to {q(now)}" if was and now else " back"
    return Said(f"Set the type of {_which(p, n)}{back}, the type the AI gave it.")


def _claim_move(p: dict, n: Ids) -> Said:
    was, now = number(p, "from"), number(p, "to")
    places = f" from place {was} to place {now}" if was is not None and now is not None else ""
    return Said(f"Moved {_which(p, n)}{places} in the list.")


# ---------------------------------------------------------------- the audit


def _carries_start(n: Ids) -> str:
    """An audit's last entry is written when it ends but carries its start as its time
    (core/pipeline.py), so the sentence says which time is which."""
    return f"This entry carries the time the audit started{f', {n.clock(n.at)}' if n.at else ''}."


def _pipeline_run(p: dict, n: Ids) -> Said:
    if _s(p, "mode") == "rules_only":
        asked, skipped = _s(p, "requested_by"), p.get("skipped")
        beside = "From the decisions so far; no model ran."
        more = ()
        if isinstance(skipped, dict) and skipped:
            names = n.claims(skipped) or k.listed(map(n.claim, skipped))
            more = (f"Not included: {names}, added or edited since the audit.",)
        return Said(
            "Re-ran the verdicts by the rules.",
            (beside + (f" Asked for by {by_name(asked)}." if asked else ""),),
            more,
        )
    done = _s(p, "finished_at_utc")
    ended = f" It ended at {n.clock(done)}." if done else ""
    return Said("Finished the audit.", (f"{_carries_start(n)}{ended}",))


def _pipeline_halted(p: dict, n: Ids) -> Said:
    why = _s(p, "error")
    if why == FOUND_RUNNING:
        return Said(
            "Found an audit that had not finished when Mabillon last closed, and marked it as "
            "stopped."
        )
    if "stopped" not in p:
        return Said("The verdicts could not be re-run.", (q(why),) if why else ())
    if by := STOPPED.fullmatch(why) or CLOSED.fullmatch(why):
        of = f"{by['done']} of {k.count(int(by['total']), 'claim')}"
        if by.re is CLOSED:
            head = f"The audit stopped after {of}, because the case closed."
        else:
            head = f"{by_name(by['who'])} stopped the audit after {of}."
        return Said(head, (_carries_start(n),))
    # what stopped it is a program's own words, which may quote anything
    head = f"The audit stopped before it finished{f': {q(why)}' if why else ''}."
    return Said(head, (_carries_start(n),))


# the sentences that open the reason a claim was not tested (core/pipeline.py)
_UNTESTED = (pipeline.NOT_TESTED, pipeline.MAYBE_SPOKEN, pipeline.UNSETTLED, pipeline.ERRORED)


def contradicted_first(p: dict) -> bool:
    """Whether a claim's evidence was not labeled because a check had already contradicted it:
    the one reason the code writes (core/pipeline.py settled_by_check)."""
    return "so rule 1a decides this claim (contradicted)" in _s(p, "unlabeled")


def _pipeline_claim(p: dict, n: Ids) -> Said:
    done, total = number(p, "done"), number(p, "total")
    of = f"{done} of {total}" if done is not None and total is not None else ""
    if n.under:
        head = f"Audited{f', {of}' if of else ''}."
    else:
        head = f"Audited{_claim(p, n, ' ')}{f' ({of})' if of else ''}."
    # the entry holds why no check settles it, or why its evidence was not labeled, in long
    # words of core's that quote the case: the row says the part that is always the same, or
    # where the why is
    beside, why = [], _s(p, "not_tested")
    if lead := next((x for x in _UNTESTED if why.startswith(x)), ""):
        beside.append(e(lead))
    elif why.strip():
        beside.append("No check settles it. The stored entry says why.")
    if contradicted_first(p):
        beside.append(
            "Its records were not labeled: a check of the records had already contradicted it."
        )
    elif _s(p, "unlabeled").strip():
        beside.append("Its evidence was not labeled. The stored entry says why.")
    return Said(head, tuple(beside))


def _challenge(p: dict, n: Ids) -> Said:
    c, kind, total = _which(p, n), _s(p, "kind"), number(p, "total")
    if kind == "none":
        return Said(
            f"No search for records against {c} applies to this kind of claim, so nothing was "
            "searched."
        )
    # a count is said with what was searched, in the words the entry stored
    searched = _s(p, "searched").strip()
    beside = (_noted(searched),) if searched else ()
    if kind == "curated":  # this one reads what each file covers: it counts files, not records
        found = ""
        if total is not None:
            part = f"{k.count(total, 'file')} may not hold every record"
            found = f": {part if total else 'none is marked as holding only a part'}"
        return Said(f"Checked what the files behind {c} cover{found}.", beside)
    found = f": {k.count(total, 'record')} found" if total is not None else ""
    return Said(f"Looked for records that speak against {c}{found}.", beside)


def _testability_repair(p: dict, n: Ids) -> Said:
    c, outcome = _which(p, n), _s(p, "outcome")
    if outcome == "proposed":
        return Said(
            f"The agent proposed what to check for {c}.",
            ("Nothing is used until a person accepts it.",),
        )
    why = NOT_USED.get(outcome) or (q(outcome) if outcome else "")
    return Said(
        f"The agent's proposal of what to check for {c} was not used{f': {why}' if why else ''}."
    )


def _claim_search_round(p: dict, n: Ids) -> Said:
    asked = len(p["asked"]) if isinstance(p.get("asked"), list) else 0
    did = {
        "searches": f"asked for {k.count(asked, 'search', 'searches')} of the records",
        "answer": "gave its reading of the records",
        "refused": "gave an answer that Mabillon's checks refused",
        "unusable": "gave a reply Mabillon could not use",
    }.get(_s(p, "reply"), "replied")
    return Said(f"In the claim search for {_which(p, n)}, the AI {did}.")


def _claim_search_answer(p: dict, n: Ids) -> Said:
    parts = p.get("parts") if isinstance(p.get("parts"), list) else []
    if _s(p, "outcome") != "answered":
        return Said(f"The claim search for {_which(p, n)} ended with no answer.")
    return Said(
        f"The AI proposed a reading of the records for {k.count(len(parts), 'part')} of "
        f"{_which(p, n)}.",
        ("Nothing counts until an expert decides it.",),
    )


# an expert's own finding on a part
_SAYS = {
    "shown": "the records show it",
    "differs": "the records say something else",
    "open": "the records do not settle it",
}


def _claim_part(verb: str) -> Callable[[dict, Ids], Said]:
    def told(p: dict, n: Ids) -> Said:
        part = number(p, "part")
        which = f"part {part}" if part is not None else "a part"
        return Said(
            f"{verb} {which} of what the claim search proposed for {_which(p, n)}.",
            reason=_s(p, "reason"),
        )

    return told


def _claim_part_own(p: dict, n: Ids) -> Said:
    said = _claim_part("Decided")(p, n)
    what = f"Their own finding: {_SAYS.get(_s(p, 'says'), 'not given')}."
    return said._replace(beside=(what,))


def _same_event(p: dict, n: Ids) -> Said:
    are = "are" if p.get("same") is True else "are not"
    return Said(
        f"Said that the records under the parts of {_which(p, n)} {are} about the same event.",
        reason=_s(p, "reason"),
    )


def _claim_parts_read(p: dict, n: Ids) -> Said:
    parts = p.get("parts") if isinstance(p.get("parts"), list) else []
    return Said(f"The verdict re-run read {k.count(len(parts), 'part')} of {_which(p, n)}.")


def _testability_confirm(p: dict, n: Ids) -> Said:
    return Said(
        f"Confirmed a failed check on {_which(p, n)}, from what the agent proposed.",
        ("It counts against the claim from the next time the verdicts are re-run.",),
        reason=_s(p, "reason"),
    )


def is_claim_date(p: dict) -> bool:
    """Whether an answer on a near miss is about the claim's own date, and not about a record
    (core/audit/near_miss.py)."""
    return _s(p, "check_name") == ClaimWeekdayCheck.name


def _near_miss_confirm(p: dict, n: Ids) -> Said:
    c = _which(p, n)
    return Said(
        f"Confirmed that the date in {c} is wrong as written."
        if is_claim_date(p)
        else f"Confirmed a near miss on {c}: the claim is about that record, and wrong about it.",
        ("It counts against the claim from the next time the verdicts are re-run.",),
        reason=_s(p, "reason"),
    )


def _near_miss_open(p: dict, n: Ids) -> Said:
    what = "the date in" if is_claim_date(p) else "a near miss on"
    return Said(f"Left {what} {_which(p, n)} open.", reason=_s(p, "reason"))


def _agent(verb: str) -> Callable[[dict, Ids], Said]:
    return lambda p, n: Said(
        f"{verb} the agent's proposal of what to check for {_which(p, n)}.", reason=_s(p, "reason")
    )


def _model(p: dict) -> str:
    return q(name) if (name := _s(p, "model")) else "the cloud model"


def _cloud_sent(p: dict, n: Ids) -> Said:
    request, attempt = p.get("request"), number(p, "attempt") or 1
    what = f"the request again, try {attempt}," if attempt > 1 else "a request"
    to = _model(request if isinstance(request, dict) else {})
    return Said(f"Sent {what} to {to}.", ("The stored entry holds it word for word.",))


def _cloud_received(p: dict, n: Ids) -> Said:
    more = ("The stored entry holds the hash of its text, not the text.",)
    if refused := _s(p, "refused"):
        return Said(f"Did not use the answer from {_model(p)}: {q(refused)}.", more=more)
    read, wrote = number(p, "input_tokens"), number(p, "output_tokens")
    size = f": {read:,} tokens read, {wrote:,} written" if None not in (read, wrote) else ""
    return Said(f"Received the answer from {_model(p)}{size}.", more=more)


# ---------------------------------------------------------------- decisions


def _evidence_decide(p: dict, n: Ids) -> Said:
    if reworded.CHANGED in p:  # an audit's own step, with Mabillon's reason
        more = (e(_s(p, "reason")),)
        return Said(f"{ASKED} an evidence item{_claim(p, n, ' on ')}.", more=more)
    status = _s(p, "status")
    verb = DECIDED.get(status) or f"Set to {q(status or 'no status')}"
    return Said(f"{verb} an evidence item{_claim(p, n, ' on ')}.", reason=_s(p, "reason"))


def _verdict_confirm(p: dict, n: Ids) -> Said:
    verdict, whose = _s(p, "verdict"), _s(p, "override_by")
    stays = f", set by {by_name(whose)}, and stays an expert override" if whose else ""
    more = (f"The verdict was {q(verdict)}{stays}.",) if verdict else ()
    return Said(f"Confirmed the verdict{_claim(p, n, ' on ')}.", more=more, reason=_s(p, "note"))


def _verdict_override(p: dict, n: Ids) -> Said:
    was, now = _s(p, "was"), _s(p, "verdict")
    to = f" to {q(now)}" if now else ""
    # `was` is the verdict stored at that moment: the rules' own on a first override, an
    # earlier override after that
    before = f" (it was {q(was)})" if was and was != now else ""
    head = f"Overrode the verdict{_claim(p, n, ' on ')}{to}{before}."
    return Said(head, reason=_s(p, "note"))


def _verdict_carry(p: dict, n: Ids) -> Said:
    # an override is a decision with a note, as core/review/status.py reads it; `was` is in
    # the entry only when the override differs from the rules' own verdict
    what = "override" if p.get("note") is not None or _s(p, "was") else "confirmed verdict"
    by, verdict, note = _s(p, "confirmed_by"), _s(p, "verdict"), _s(p, "note").strip()
    more = [f"Decided by {by_name(by)}: {q(verdict)}."] if by and verdict else []
    more += [f"“{said(note)}”"] if note else []
    return Said(f"Kept the {what}{_claim(p, n, ' on ')} from the earlier run.", more=tuple(more))


def _rationale(p: dict, n: Ids) -> Said:
    word = f": it uses the word “{q(w)}”" if (w := _s(p, "word")) else ""
    return Said(
        f"Acknowledged that the model's note on a record{_claim(p, n, ' of ')} is not shown{word}."
    )


def _flag_add(p: dict, n: Ids) -> Said:
    kind, better, record = _s(p, "kind"), _s(p, "should_be"), _s(p, "record").strip()
    more = [f"The record: “{said(record)}”"] if record else []
    if better and kind != "missed_record":
        unsure = "Not sure what it should be."
        more.append(unsure if better == "not_sure" else f"It should be {q(better)}.")
    what = FLAGGED.get(kind, "a label or verdict")
    head = f"Flagged {what}{_claim(p, n, ' on ')}."
    return Said(head, more=tuple(more), reason=_s(p, "note"))


def _flag_withdraw(p: dict, n: Ids) -> Said:
    on = n.flagged(_s(p, "flag_id"))
    return Said(f"Withdrew a flag{f' on {on}' if on else ''}.")


# ---------------------------------------------------------------- people, phones and accounts


def without_id(statement: str) -> str:
    """A stipulation's words without the ids in brackets, which the stored entry keeps."""
    return re.sub(r" \((?:dev|person):[^()\s]+\)", "", statement)


def who_that_is(p: dict) -> tuple[str, ...]:
    """What the expert said of who a phone's user is, beyond the name (core/review/actions.py
    stipulate_device_owner): the user of another phone, somebody else, or the same person."""
    also, was = strings(p, "also_used"), _s(p, "name_was")
    others = dict.fromkeys(without_id(x) for x in strings(p, "another_than"))
    return (
        *((f"The same person used {k.listed(q(without_id(x)) for x in also)}.",) if also else ()),
        *(f"Another person than {q(x)}." for x in others),
        *((f"Until then their name was {q(was)}.",) if was else ()),
    )


def _stipulation_confirm(p: dict, n: Ids) -> Said:
    words = q(without_id(_s(p, "statement")))
    return Said(f"Confirmed a stipulation: {words}", more=who_that_is(p))


def _stipulation_withdraw(p: dict, n: Ids) -> Said:
    words = n.stipulation(_s(p, "stipulation_id"))
    return Said(f"Withdrew a stipulation{f': {words}' if words else '.'}")


def _identity_link(p: dict, n: Ids) -> Said:
    account, person = n.pair(_s(p, "link_id")) or ("an account", "a person")
    return Said(f"Linked {account} to {person}.", reason=_s(p, "note"))


def _identity_decide(p: dict, n: Ids) -> Said:
    was, now, pair = _s(p, "was"), _s(p, "status"), n.pair(_s(p, "link_id"))
    link = f"the link between {pair[0]} and {pair[1]}" if pair else "an identity link"
    before = f" (it was {q(was)})" if was else ""
    return Said(f"Set {link} to {q(now)}{before}.", reason=_s(p, "note"))


def _identity_propose(p: dict, n: Ids) -> Said:
    added, removed = strings(p, "added"), strings(p, "removed")
    names = "a name behind it" if len(removed) == 1 else "the names behind them"
    back = f"Took back {k.count(len(removed), 'proposed link')}: {names} changed."
    if not added:
        return Said(back)
    named = "; ".join(f"{pair[0]} and {pair[1]}" for x in added if (pair := n.pair(x)))
    return Said(
        f"Proposed {k.count(len(added), 'link')} between an account and a person.",
        ("Each stays proposed until an expert confirms it.",),
        tuple(x for x in (named, back if removed else "") if x),
    )


def _person_remove(p: dict, n: Ids) -> Said:
    gone, phone = _gone(p, "links_removed", "aliases_removed"), without_id(_s(p, "user_of"))
    # a phone's user whom another one replaced (core/review/actions.py _let_go)
    why = f", whom the case had only as the user of {q(phone)}" if phone else ""
    return Said(f"Removed the person {q(_s(p, 'name'))}{why}.", more=gone)


def _document_names(what: str) -> Callable[[dict, Ids], Said]:
    """The names the document gives a phone or a number; an empty list takes them back."""

    def make(p: dict, n: Ids) -> Said:
        of, names = q(_s(p, what)), k.listed(q(x) for x in strings(p, "names"))
        if not names:
            return Said(f"Took back what the document calls {of}.")
        return Said(f"Recorded what the document calls {of}: {names}.")

    return make


def _device_timezone(p: dict, n: Ids) -> Said:
    phone, zone = q(_s(p, "label")), _s(p, "zone")
    if not zone:
        return Said(f"Took back the time zone given for {phone}.")
    if said := _s(p, "file_says"):
        return Said(
            f"Gave {phone} the time zone {q(zone)}; its file says {q(said)}, which Mabillon does "
            "not read."
        )
    return Said(f"Gave {phone} the time zone {q(zone)}, which its extraction does not record.")


def _zone_answer(p: dict, n: Ids) -> Said:
    # the signed question and answer (core/audit/zone_hold.py), as the case's pages ask it
    words = dict(zone_hold.CHOICES).get(_s(p, "answer"), _s(p, "answer"))
    question = zone_hold.QUESTION.format(zone=_s(p, "zone") or "its stated zone")
    phone = _s(p, "label") or _s(p, "device_id")
    return Said(f"Answered \u201c{e(question)}\u201d for {q(phone)}: \u201c{e(words)}\u201d.")


def _rename(p: dict, n: Ids) -> Said:
    before, after = by_name(_s(p, "from")), by_name(_s(p, "to"))
    return Said(f"Changed the reviewer's name from {before} to {after}.")


# ---------------------------------------------------------------- exhibits and pages


def exhibit_searched(p: dict, n: Ids, whose: str) -> str:
    """The end of "Searched ..." and "Mabillon searched ...": the files, and how many of the
    exhibit's messages were found. "not found" is said only against files named here."""
    files = k.listed(n.file(s) for s in strings(p, "source_ids"))
    found, missing = number(p, "excerpts_found"), number(p, "excerpts_not_found")
    counts = ""
    if found is not None and missing is not None:
        counts = f": {found} of {found + missing} found"
        counts += f", {missing} not found in those files" if missing and files else ""
    return f"{files or 'files this entry does not name'} for {whose}{counts}."


def _exhibit_match(p: dict, n: Ids) -> Said:
    if n.under:
        return Said(f"Searched {exhibit_searched(p, n, 'its messages')}")
    label = n.exhibit(_s(p, "exhibit_id"))
    return Said(f"Searched {exhibit_searched(p, n, f'the messages in {label or "an exhibit"}')}")


def page_name(p: dict, n: Ids) -> str:
    """The page a view opened, by its title, with the claim, record or exhibit it showed."""
    page, ident = _s(p, "page"), _s(p, "id")
    if page == "/claim" and ident:
        named = n.claim(ident).removeprefix("claim ")
        return named if named.startswith("a claim ") else f"claim {named}"
    if page == "/evidence":
        on = f" on {n.claim(cid)}" if (cid := _s(p, "claim_id")) else ""
        return f"{n.record(_s(p, 'record_id'))}{on}"
    if page == "/exhibit":
        return n.exhibit(ident) or "an exhibit"
    if page == "/exhibit/match":
        # xm:exc:<exhibit id>#<its message>|<record id> (core/restore/store.py)
        excerpt, _, record = ident.partition("|")
        exhibit, _, message = excerpt.removeprefix("xm:exc:").partition("#")
        label = n.exhibit(exhibit) or "an exhibit"
        return f"message {e(message)} of {label}, next to {n.place(record)}"
    if page == "/selection/context":
        return f"the messages around {n.place(ident)}"
    query = p.get("query") if isinstance(p.get("query"), dict) else {}
    about = f" for {n.claim(cid)}" if (cid := _s(query, "claim")) else ""
    return e(PAGES.get(page) or activity.PAGES.get(page) or page) + about


SENTENCES: dict[str, Callable[[dict, Ids], Said]] = {
    "case.create": lambda p, n: Said(f"Created the case {q(_s(p, 'name'))}."),
    "case.import": _case_import,
    "case.remove_file": _remove_file,
    "case.wipe_removed": lambda p, n: Said("Wiped the removed file's rows from the case."),
    "case.backup": _case_backup,
    "case.encrypt": _case_encrypt,
    "case.passphrase": lambda p, n: Said("Changed the case's passphrase."),
    "case.recovery_key": lambda p, n: Said(
        "Replaced the case's recovery key.", ("The old one no longer opens the case.",)
    ),
    "case.event.add": _case_event("Added"),
    "case.event.remove": _case_event("Removed"),
    "import": _import,
    "import.format": _import_format,
    "import.rows": _import_rows,
    "claim.add": _claim_add,
    "claim.status": _claim_status,
    "claim.type": _claim_type,
    "claim.move": _claim_move,
    "claims.proposed": _claims_proposed,
    "stipulation.confirm": _stipulation_confirm,
    "stipulation.withdraw": _stipulation_withdraw,
    "exhibit_add": lambda p, n: Said(f"Added the exhibit {q(_s(p, 'label'))}."),
    "exhibit_remove": lambda p, n: Said(f"Removed the exhibit {q(_s(p, 'label'))}."),
    "exhibit_match": _exhibit_match,
    "set_cloud": _set_cloud,
    "cloud.sent": _cloud_sent,
    "cloud.received": _cloud_received,
    "pipeline.run": _pipeline_run,
    "pipeline.claim": _pipeline_claim,
    "pipeline.halted": _pipeline_halted,
    "challenge.query": _challenge,
    "testability.repair": _testability_repair,
    "testability.accept": _agent("Accepted"),
    "testability.reject": _agent("Rejected"),
    "testability.confirm": _testability_confirm,
    near_miss.CONFIRM_ACTION: _near_miss_confirm,
    near_miss.OPEN_ACTION: _near_miss_open,
    claim_search.ROUND_ACTION: _claim_search_round,
    claim_search.ANSWER_ACTION: _claim_search_answer,
    claim_search.ACCEPT_ACTION: _claim_part("Accepted"),
    claim_search.REJECT_ACTION: _claim_part("Rejected"),
    parts_of_claim.REOPEN_ACTION: _claim_part("Took back the decision on"),
    parts_of_claim.OVERRULE_ACTION: _claim_part_own,
    parts_of_claim.SAME_EVENT_ACTION: _same_event,
    parts_of_claim.PARTS_ACTION: _claim_parts_read,
    "evidence.decide": _evidence_decide,
    "rationale.acknowledge": _rationale,
    "verdict.confirm": _verdict_confirm,
    "verdict.override": _verdict_override,
    "verdict.carry": _verdict_carry,
    "identity.link": _identity_link,
    "identity.decide": _identity_decide,
    "identity.propose": _identity_propose,
    "person.add": lambda p, n: Said(f"Added the person {q(_s(p, 'name'))}."),
    "person.remove": _person_remove,
    "person.alias.add": lambda p, n: Said(
        f"Added another name for {q(_s(p, 'name'))}: {q(_s(p, 'alias'))}."
    ),
    "person.alias.remove": lambda p, n: Said(
        f"Removed another name for {q(_s(p, 'name'))}: {q(_s(p, 'alias'))}."
    ),
    "name.set_aside": lambda p, n: Said(
        f"Set aside the name {q(_s(p, 'name'))}: {e(_s(p, 'why'))}."
    ),
    "name.take_back": lambda p, n: Said(
        f"Put the name {q(_s(p, 'name'))} back among those to place."
    ),
    "device.names": _document_names("label"),
    "device.timezone": _device_timezone,
    zone_hold.ANSWER_ACTION: _zone_answer,
    "account.names": _document_names("identifier"),
    "flag.add": _flag_add,
    "flag.withdraw": _flag_withdraw,
    "timeline.settings": _timeline_settings,
    "report.activity": _report_activity,
    "bundle.export": _bundle_export,
    "reviewer.rename": _rename,
    "view": lambda p, n: Said(f"Opened {page_name(p, n)}."),
}


# the payload fields that hold a person's reason for a step, or a claim's words
LONG = ("reason", "note", "text")


def tell(action: str, payload: object, names: Ids = BY_ID) -> Said | None:
    """The entry in words; None when this module has no sentence for the action or the payload
    is not a JSON object (the caller then shows the action id and the data)."""
    make = SENTENCES.get(action)
    return make(payload, names) if make is not None and isinstance(payload, dict) else None


def sentence(action: str, payload: object, brief: bool = False) -> str:
    """The entry as one sentence, as HTML; "" where tell() has none. brief: without the reason a
    person gave or a claim's words, for a list of steps (Activity) whose rows should stay one
    line; the Audit log says both."""
    if brief and isinstance(payload, dict):
        # the words go, but not the fact that there were any (a sentence may turn on it)
        payload = {
            key: "" if key in LONG and isinstance(v, str) else v for key, v in payload.items()
        }
    entry = tell(action, payload)
    if entry is None:
        return ""
    reason = entry.reason.strip()
    head = f"{entry.head.removesuffix('.')}: {said(reason)}" if reason else entry.head
    return " ".join((head, *entry.beside))
