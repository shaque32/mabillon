"""An audit-log entry in one plain sentence, for the review screen only.

The log stores each step as an action id and a JSON payload ("evidence.decide", {"evidence_id":
..., "status": "accepted", ...}). The Audit log and Activity pages say the step in words and
keep the stored entry, which is what the hash chain covers, in the row's "Full entry" fold.
Nothing here is stored, hashed or exported.

A sentence uses only fields the code that writes the entry is known to set, and reads every one
with a fallback, so an older or odd entry still gets a row. An action with no sentence here
shows its action id, as the page did before. Text a source or the case holds (a name, a label,
a file name) is cited with q(), a reason or note an expert typed is marked with said() as the
rest of the screen marks it, and the rest is the tool's own words.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from core.identity.links import CITE_CLOSE, CITE_OPEN
from core.report.fmt import e, q, said
from ui import records

DECIDED = {
    "accepted": "Accepted",
    "counsel_accepted": "Accepted, as counsel,",
    "dismissed": "Dismissed",
    "open": "Reopened",
}
COUNTED = (("messages", "message"), ("calls", "call"), ("contacts", "contact"))
# a flag's kind (core/review/flags.py KINDS), as the object of "Flagged ..."
FLAGGED = {
    "wrong_label": "a label as wrong",
    "missed_record": "a record as missed",
    "verdict": "disagreement with the verdict",
}


def _s(p: dict, key: str) -> str:
    v = p.get(key)
    return v if isinstance(v, str) else ""


def _n(p: dict, key: str) -> int | None:
    v = p.get(key)
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _claim_in(evidence_id: str, verdict_id: str) -> str:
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


def _claim(p: dict) -> str:
    """The claim an entry is about, as HTML (" claim C20"); "" when the entry names none. The
    id is the case's own text, so it is cited."""
    cid = _s(p, "claim_id") or _claim_in(_s(p, "evidence_id"), _s(p, "verdict_id"))
    return f" claim {q(cid)}" if cid else ""


def _on(p: dict) -> str:
    c = _claim(p)
    return f" on{c}" if c else ""


def _for(p: dict) -> str:
    c = _claim(p)
    return f" for{c}" if c else ""


def _reason(p: dict, key: str = "reason") -> str:
    """The reason or note the person typed, as their own words (said(), not cited evidence)."""
    text = _s(p, key).strip()
    return f": {said(text)}" if text else "."


def _noted(note: str) -> str:
    """A note the tool stored in its own words, with the case's words inside it (marked with
    core/identity/links.cite) shown as cited text."""
    out, rest = [], note
    while CITE_OPEN in rest:
        before, _, after = rest.partition(CITE_OPEN)
        cited, _, rest = after.partition(CITE_CLOSE)
        out.append(e(before) + q(cited))
    return "".join(out) + e(rest)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _evidence_decide(p: dict) -> str:
    status = _s(p, "status")
    verb = DECIDED.get(status) or f"Set to {q(status or 'no status')}"
    return f"{verb} an evidence item{_on(p)}{_reason(p)}"


def _import(p: dict) -> str:
    counts = p.get("counts") if isinstance(p.get("counts"), dict) else {}
    parts = [_plural(counts[k], w) for k, w in COUNTED if _n(counts, k) is not None]
    name = _s(p, "file_name") or _s(p, "source_id")
    return f"Read {q(name)}" + (f": {', '.join(parts)}." if parts else ".")


def _import_rows(p: dict) -> str:
    """The digest an import logs of the rows it stored (core/ingest/rows_digest.py): for each
    table a row count and one SHA-256. The sentence gives the counts; the hashes, which
    verify-bundle recomputes, are in the fold."""
    tables = p.get("tables") if isinstance(p.get("tables"), dict) else {}
    counts = [n for t in tables.values() if isinstance(t, dict) and (n := _n(t, "rows"))]
    said_rows = f": {_plural(sum(counts), 'row')} in {_plural(len(counts), 'table')}."
    return f"Logged hashes of the rows stored from {q(_s(p, 'source_id'))}" + (
        said_rows if counts else "."
    )


def _import_format(p: dict) -> str:
    """The format check, in the notice the entry stored (core/ingest/tested.py), word for
    word: that wording says what was and was not tested and no more, so this module never says
    "tested" in words of its own."""
    source = q(_s(p, "source_id"))
    notice, version = _s(p, "notice").strip(), _s(p, "stated_version")
    if not notice:
        # an entry from before the notice was stored: the format as stated, and "not tested"
        # only where the entry says so
        fmt = " ".join(x for x in (_s(p, "format"), version) if x)
        untested = ", not tested with Mabillon" if p.get("tested") is False else ""
        return f"Checked the export format of {source}: {q(fmt)}{untested}."
    # In an untested format's notice the stated version is the export's own text, so it is
    # cited, as the report cites it (FormatCheck.parts); a tested format's notice is one fixed
    # wording with nothing of the export's in it.
    cut = f" {_s(p, 'version_kind')} {version} "
    if p.get("tested") is True or not version.strip():
        said_notice = e(notice)
    elif notice.count(cut) == 1:
        head, tail = notice.split(cut)
        said_notice = f"{e(head)} {e(_s(p, 'version_kind'))} {q(version)} {e(tail)}"
    else:
        # the version cannot be placed exactly: every run of it is cited, never left as ours
        said_notice = q(version).join(e(part) for part in notice.split(version))
    return f"Checked the export format of {source}. {said_notice}"


def _pipeline_run(p: dict) -> str:
    if _s(p, "mode") == "rules_only":
        return "Re-ran the verdict rules on the stored evidence. No model ran."
    # the entry is written when the run ends but carries the run's start as its time
    # (core/pipeline.py), so the sentence says which time is which
    done = _s(p, "finished_at_utc")
    if not done:
        return "Ran an audit. This entry's time is when it started."
    return f"Ran an audit: started at this entry's time, finished {records.stamp(done)}."


def _pipeline_claim(p: dict) -> str:
    done, total = _n(p, "done"), _n(p, "total")
    of = f" ({done} of {total})" if done is not None and total is not None else ""
    # the entry holds why nothing was checked, or why its evidence was not labeled, in long
    # words of core's that quote the case: the row says that it happened and where the why is
    gaps = [
        words
        for key, words in (
            ("not_tested", "Nothing was checked for it"),
            ("unlabeled", "Its evidence was not labeled"),
        )
        if _s(p, key).strip()
    ]
    why = f" {'. '.join(gaps)}. The full entry says why." if gaps else ""
    return f"Audited{_claim(p)}{of}.{why}"


def _challenge(p: dict) -> str:
    if _s(p, "kind") == "none":
        return f"No counter-search applies{_for_or_to(p)}."
    total = _n(p, "total")
    found = f": {_plural(total, 'record')} found" if total is not None else ""
    # nothing found is said with what was searched, in the words the entry stored
    searched = _s(p, "searched").strip() if total == 0 else ""
    return f"Ran the counter-search{_for(p)}{found}." + (f" {_noted(searched)}" if searched else "")


def _for_or_to(p: dict) -> str:
    c = _claim(p)
    return f" to{c}" if c else ""


def _testability_repair(p: dict) -> str:
    outcome = _s(p, "outcome")
    if outcome == "proposed":
        return (
            f"The testability step proposed what to check{_for(p)}. Nothing is used until accepted."
        )
    return f"The testability step ran{_for(p)}" + (f": {q(outcome)}." if outcome else ".")


def _claim_search_round(p: dict) -> str:
    asked = p.get("asked") if isinstance(p.get("asked"), list) else []
    did = {
        "searches": f"asked for {len(asked)} search{'' if len(asked) == 1 else 'es'}",
        "answer": "answered",
        "refused": "gave an answer that code's checks refused",
        "unusable": "gave a reply code could not use",
    }.get(_s(p, "reply"), "replied")
    return f"Claim search{_for(p)}: the model {did}."


def _claim_second_reading(p: dict) -> str:
    read = p.get("read") if isinstance(p.get("read"), list) else []
    if _s(p, "reply") != "read":
        return f"Claim search{_for(p)}: the second reading gave a reply code could not use."
    doubted = sum(1 for x in read if isinstance(x, dict) and x.get("says") == "doubt")
    return (
        f"Claim search{_for(p)}: the model read {_plural(len(read), 'part')} of the answer again "
        f"and doubted {doubted}."
    )


def _claim_search_answer(p: dict) -> str:
    parts = p.get("parts") if isinstance(p.get("parts"), list) else []
    if _s(p, "outcome") != "answered":
        return f"The claim search{_for(p)} ended with no answer."
    return (
        f"The claim search{_for(p)} proposed what the records show for "
        f"{_plural(len(parts), 'part')}. It changes no verdict."
    )


def _claim_part(p: dict) -> str:
    n = _n(p, "part")
    return f"part {n if n is not None else ''} of the claim search{_for(p)}".replace("  ", " ")


def _exhibit_match(p: dict) -> str:
    found, missing = _n(p, "excerpts_found"), _n(p, "excerpts_not_found")
    # the files that were searched, so "not found" is read against them
    ids = p.get("source_ids") if isinstance(p.get("source_ids"), list) else []
    of = " of " + ", ".join(q(s) for s in ids if isinstance(s, str)) if ids else ""
    if found is None or missing is None:
        return f"Matched an exhibit against the records{of}."
    # "not found" is said only against the files the entry names
    where = " in those files" if of else " in the files searched, which this entry does not name"
    return (
        f"Matched an exhibit against the records{of}: {_plural(found, 'excerpt')} found, "
        f"{missing} not found{where}."
    )


def _claim_status(p: dict) -> str:
    was, now = _s(p, "was"), _s(p, "status")
    which = _claim(p) or " a claim"
    if was and now and was != now:
        return f"Changed{which} from {q(was)} to {q(now)}."
    # the same status twice: a second rewording changes only the text. Only an entry that
    # carries new text is a rewording (an accept, a removal and a put back store no text).
    if isinstance(p.get("text"), str) and p["text"] != _s(p, "was_text"):
        return f"Reworded{which}."
    return f"Changed{which}."


def _claim_move(p: dict) -> str:
    was, now = _n(p, "from"), _n(p, "to")
    places = f" from place {was} to place {now}" if was is not None and now is not None else ""
    return f"Moved{_claim(p) or ' a claim'}{places} in the list."


def _verdict_carry(p: dict) -> str:
    # an override is a decision with a note, as core/review/status.py reads it; `was` is in
    # the entry only when the override differs from the rules' own verdict
    what = "override" if p.get("note") is not None or _s(p, "was") else "confirmed verdict"
    return f"Kept the {what}{_on(p)} from the earlier run."


def _identity_decide(p: dict) -> str:
    was, now = _s(p, "was"), _s(p, "status")
    change = f"Set an identity link to {q(now)}" + (f" (it was {q(was)})" if was else "")
    return change + _reason(p, "note")


def _verdict_override(p: dict) -> str:
    was, now = _s(p, "was"), _s(p, "verdict")
    to = f" to {q(now)}" if now else ""
    return (
        f"Overrode the verdict{_on(p)}{to}"
        # `was` is the verdict stored at that moment: the rules' own on a first override, an
        # earlier override after that
        + (f" (it was {q(was)})" if was and was != now else "")
        + _reason(p, "note")
    )


def _flag_add(p: dict) -> str:
    what = FLAGGED.get(_s(p, "kind"), "a label or verdict")
    return f"Flagged {what}{_on(p)}."


def _view(p: dict) -> str:
    return f"Opened the page {q(_s(p, 'page'))}."


SENTENCES: dict[str, Callable[[dict], str]] = {
    "case.create": lambda p: f"Created the case {q(_s(p, 'name'))}.",
    "case.import": lambda p: f"Added the file {q(_s(p, 'original_name'))} to the case.",
    "import": _import,
    "import.format": _import_format,
    "import.rows": _import_rows,
    "claim.add": lambda p: f"Added{_claim(p) or ' a claim'}.",
    "claim.status": _claim_status,
    "claim.move": _claim_move,
    "stipulation.confirm": lambda p: f"Confirmed a stipulation: {q(_s(p, 'statement'))}",
    "stipulation.withdraw": lambda p: "Withdrew a stipulation.",
    "exhibit_add": lambda p: f"Added the exhibit {q(_s(p, 'label'))}.",
    "exhibit_remove": lambda p: f"Removed the exhibit {q(_s(p, 'label'))}.",
    "exhibit_match": _exhibit_match,
    "pipeline.run": _pipeline_run,
    "pipeline.claim": _pipeline_claim,
    "challenge.query": _challenge,
    "testability.repair": _testability_repair,
    "testability.accept": lambda p: f"Accepted the proposed check{_for(p)}{_reason(p)}",
    "testability.reject": lambda p: f"Rejected the proposed check{_for(p)}{_reason(p)}",
    "claim_search.round": _claim_search_round,
    "claim_search.second_reading": _claim_second_reading,
    "claim_search.answer": _claim_search_answer,
    "claim_search.accept": lambda p: f"Accepted {_claim_part(p)}{_reason(p)}",
    "claim_search.reject": lambda p: f"Rejected {_claim_part(p)}{_reason(p)}",
    "evidence.decide": _evidence_decide,
    "verdict.confirm": lambda p: f"Confirmed the verdict{_on(p)}{_reason(p, 'note')}",
    "verdict.override": _verdict_override,
    "verdict.carry": _verdict_carry,
    "identity.link": lambda p: f"Linked an account to a person{_reason(p, 'note')}",
    "identity.decide": _identity_decide,
    "person.add": lambda p: f"Added the person {q(_s(p, 'name'))}.",
    "person.remove": lambda p: f"Removed the person {q(_s(p, 'name'))}.",
    "flag.add": _flag_add,
    "flag.withdraw": lambda p: "Withdrew a flag.",
    "view": _view,
}


# the payload fields that hold a person's reason for a step
REASONS = ("reason", "note")


def sentence(action: str, payload: object, brief: bool = False) -> str:
    """The entry as one sentence, as HTML; "" when this module has no sentence for the action
    or the payload is not a JSON object (the caller then shows the action id). brief: without
    the reason a person gave, for a list of steps (Activity) whose rows should stay one line;
    the Audit log says the reason."""
    make = SENTENCES.get(action)
    if make is None or not isinstance(payload, dict):
        return ""
    if brief:
        # the reason's words go, but not the fact that one was given (a sentence may turn on it)
        payload = {k: "" if k in REASONS and v is not None else v for k, v in payload.items()}
    return make(payload)


def say(action: str, payload_json: str) -> str:
    """sentence(), for an entry's payload as the log stores it."""
    try:
        return sentence(action, json.loads(payload_json))
    except ValueError:
        return ""
