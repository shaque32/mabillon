"""The report, read whole: every section in its order, every table row by row, every claim's block
and its entry in the appendix, each compared with what the case stores.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose. The
Timeline, the quiet stretches, the Selection audit and the leads print the screen's rows in the
report's form: their own readers (read_timeline.py, read_selection.py, read_leads.py) read them.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timedelta

from eval.fidelity import no_answers, read_exhibits
from eval.fidelity.case_accounts import same_name
from eval.fidelity.case_facts import utc
from eval.fidelity.case_timeline import moved
from eval.fidelity.case_words import Assumption, Claim, Item, shown
from eval.fidelity.claim_state import CONFIRM, SUPPORT
from eval.fidelity.import_lines import headline, lines, many, see, zone_words
from eval.fidelity.near_misses import steps
from eval.fidelity.not_tested import NOT_SET_UP
from eval.fidelity.page_tree import Node
from eval.fidelity.read_search import (
    PARTS_HEAD,
    PARTS_HEADS,
    answer_faults,
    given_parts,
    parts_rows,
    rests,
    step,
)
from eval.fidelity.read_selection import unplaced
from eval.fidelity.read_timeline import AS_WRITTEN, NOT_FOUND, summary
from eval.fidelity.read_words import CASE_NAME, GO, PageReader, bare, rule

Cells = list[list[str]]
Part = str | tuple[list[str], Cells] | list[str]  # a line, a table (heads, rows) or a list's lines

HEADS = {
    "assumptions": "Assumption|Kind|Core|Tier at creation|Covered (computed by the rules)",
    "checks": "Check|Outcome|What was searched|Detail",
    "items": "Evidence|Stance|Tier|Review|Source",
    "trace": "Core assumption||Evidence, check or stipulation|Proposed by|Expert step",
}
WIDER = {"native messages": "iMessages and SMS"}
HOLDINGS = (
    "Mabillon checks claims against records on the phones. When no check settles one,"
    " compare the claim with what this case holds:"
)
TIERS = (
    "Each item carries a tier saying where it comes from.",
    "observed: Read straight from the extraction.",
    "derived: Worked out by code from observed records, such as a local time.",
    "inferred: A model's reading, such as a label on a record.",
    "ai_reviewed: Accepted by the AI reviewer. It never counts as confirmed.",
    "counsel_reviewed: Accepted by the named defense lawyer, as work product. It never counts as"
    " confirmed.",
    "confirmed: Accepted by a human expert.",
)
KINDS = {
    "ufdr": "Cellebrite UFDR",
    "cellebrite_excel": "Cellebrite Excel export",
    "cellebrite_pdf": "Cellebrite PDF report",
    "cellebrite_html": "Cellebrite HTML report",
    "axiom": "Magnet AXIOM report",
    "leapp": "iLEAPP or ALEAPP output",
    "raw_zip": "Raw ZIP",
    "govdoc": "Government document",
    "synthetic": "Synthetic",
}
COVERAGE = {
    "curated_report": "Curated report (examiner-selected; cannot show absence)",
    "full_extraction": "Full extraction",
    "unknown": "Not known (cannot show absence)",
}
EXTRACTION = {
    "logical": "Logical",
    "file_system": "File system",
    "physical": "Physical",
    "not_applicable": "Not applicable",
    "unknown": "Not known",
}
DRAWN = timedelta(seconds=10)  # the most a report takes to draw: 5 s on the three public phones
UNREADABLE = "(this tracer cannot read a case with {})"
# what a limit may not say, in place of the words it has where they are true


@rule("report", "body")
def _report(r: PageReader, n: Node) -> object:
    """The sections there are, in order, and each one's own lines and tables."""
    r.log_length = _logged(r, n)
    kids = [k for k in n.kids if isinstance(k, Node)]
    at = [i for i, k in enumerate(kids) if k.tag == "h2"]
    parts_of = {k: f(r) if f is not None else [] for k, f in SECTIONS}
    want = [k for k, _ in SECTIONS if parts_of[k] is not None]
    r.each(n, [kids[i] for i in at], want)
    _fill(r, n, kids[: at[0] if at else len(kids)], _opening(r))
    said = {r.said(kids[i]): (i, j) for i, j in zip(at, [*at, len(kids)][1:], strict=True)}
    for head in want:
        i, j = said.get(bare(head), (0, 0))
        if (parts := parts_of[head]) and j:
            shared = head in SHARED or (head == "Context Restore" and r.exhibits.all)
            rest = i + 1 + len(parts) if shared else j
            _fill(r, n, kids[i + 1 : min(rest, j)], parts)
            if head == "Context Restore" and r.exhibits.all:
                read_exhibits.read(r, n, kids[i + 1 + len(parts) : j])
    return GO


def _fill(r: PageReader, box: Node, kids: list[Node], parts: list[Part]) -> None:
    """These elements are these lines, tables and lists, in order."""
    kids = [k for k in kids if id(k) not in r.done]
    for k, part in zip(kids, parts, strict=False):
        if isinstance(part, str):
            r.same(k, part)
        elif isinstance(part, list):
            r.each(k, [x for x in k.kids if isinstance(x, Node)], part)
            r.rest(k)
        else:
            heads, rows = part
            r.each(k, k.find("th"), heads)
            r.cells(k, [x for x in k.find("tr") if x.one("td")], rows)
            r.rest(k)
    r.each(box, kids[len(parts) :], [])
    for part in parts[len(kids) :]:
        r.fault("missing text", box, "", part if isinstance(part, str) else str(part)[:300])


# ---------------------------------------------------------------- the opening


def _logged(r: PageReader, n: Node) -> int:
    """How long the audit log was when the report was made: a report is made when its page is
    opened, which is the next entry of the log."""
    m = re.search(r"Audit log ([\d,]+) entries from ", r.said(n))
    said = int(m[1].replace(",", "")) if m else 0
    return said if said in r.words.reported else len(r.words.log)


def _log(r: PageReader) -> list[tuple[int, str, str, str, str, str]]:
    return r.words.log[: r.log_length]


def _run(r: PageReader) -> dict:
    """The run the report shows, with what its last entry of the log says of it."""
    if r.words.run is None:
        return {}
    rid, started, pipeline, contracts, rules, config, _note = r.words.run
    said = r.words.run_logs.get(rid, {})
    return {
        **said,
        "id": rid,
        "started": started,
        "pipeline": pipeline,
        "contracts": contracts,
        "rules": rules,
        "config": json.loads(config or "{}"),
    }


def _build(run: dict) -> str:
    """The release and commit the run used."""
    b = run["config"].get("build")
    if not isinstance(b, dict) or not b.get("commit") or b.get("dirty") is not False:
        return UNREADABLE.format("a build it does not know")
    said = f"{b['release']}, commit {b['commit'][:12]}"
    first = run["config"].get("evidence_build", b)
    if first == b:
        return said
    if not isinstance(first, dict) or not first.get("commit") or first.get("dirty") is not False:
        return UNREADABLE.format("labels from a build it does not know")
    return f"{said}; its evidence and labels from {first['release']}, commit {first['commit'][:12]}"


def _redone(run: dict) -> str:
    """What the report says of a run that decided the verdicts again after an examiner's review:
    from which run, by whom, and that no model was asked."""
    x = run["config"]
    if x.get("mode") != "rules_only":
        return ""
    return (
        " This run re-decided the verdicts with the rules only, after expert review, from"
        f" {x['from_run']}; its evidence came from {x['evidence_from_run']} and no model was"
        f" called. Requested by {x['requested_by']}."
    )


def _made(r: PageReader, logged: list[tuple[int, str, str, str, str, str]]) -> str:
    """The minute the report was made: its log entry's, or the minute it was begun in, which is at
    most DRAWN before that entry and never before the entry in front of it."""
    first, last = (datetime.fromisoformat(x[1]) for x in (logged[0], logged[-1]))
    due = [f"{t:%Y-%m-%d %H:%M}" for t in (last, min(last, max(first, last - DRAWN)))]
    line = r.root.find("p", "made")
    m = re.search(r" · made ([\d-]{10} [\d:]{5}) UTC", r.said(line[0]) if line else "")
    return m[1] if m and m[1] in due else due[0]


def _opening(r: PageReader) -> list[Part]:
    log, run = r.words.log, _run(r)
    made = log[r.log_length] if r.log_length < len(log) else None
    who = made[2].removeprefix("expert:") if made else ""
    at = _made(r, log[max(r.log_length - 1, 0) : r.log_length + 1]) if made else ""
    line = " · ".join(r.words.docs.values()) + f" · report {r.report_version}"
    if run:
        line += (
            f" · Mabillon {_build(run)} · pipeline {run['pipeline']} · rules {run['rules']}"
            f" · quote check {run['config'].get('quote_check')}"
        )
    out: list[Part] = [
        "Back to the case · Save this report (HTML)",
        "Mabillon claims report",
        f"Case {r.facts.case} · prepared by {who} · made {at} UTC",
        line,
    ]
    claims = _claims(r)
    s = r.states
    if changed := r.words.history.changed:
        out.append(
            f"The verdicts are out of date. {changed[0].upper()}{changed[1:]} after the audit, and"
            " the verdicts do not reflect that yet. Run the full audit again."
        )
    if late := s.decided_after:
        out.append(
            f"{late} expert evidence decisions were made after this run. The review column shows"
            " them, but the verdicts do not reflect them yet."
            f" {'Run the full audit again' if changed else 'Re-run the verdicts'}."
        )
    waits = sum(1 for c in claims if _open(c) and s.support(c))
    if waits:
        out.append(
            f"{waits} claim(s): support found, waiting for the expert to agree. They stay unproven"
            " until an expert accepts their key evidence."
        )
    if against := sum(1 for c in claims if s.to_confirm(c)):
        out.append(
            f"{against} claim(s): {CONFIRM}. Each becomes contradicted once an expert confirms the"
            " contradicting record."
        )
    read = r.words.history.read
    if held := sum(it.id not in read for _, it, _ in _withheld(r)):
        out.append(
            f"{held} model rationale(s) withheld and not yet acknowledged by the expert. Each uses"
            " a word Mabillon does not print; the items are listed under Withheld model"
            " rationales."
        )
    return out


def _claims(r: PageReader) -> list[Claim]:
    return [r.words.claims[i] for i in r.words.order]


def _open(c: Claim) -> bool:
    return c.verdict is not None and c.verdict.verdict == "unproven" and c.verdict.note is None


def _summary(r: PageReader) -> list[Part]:
    tally = Counter(r.states.label(c) for c in _claims(r))
    return [(["Finding", "Claims"], [[k, str(v)] for k, v in sorted(tally.items())])]


def _withheld(r: PageReader) -> list[tuple[Claim, Item, str]]:
    return [(c, it, word) for c in _claims(r) for it in c.items if (word := r.states.withheld(it))]


def _withheld_part(r: PageReader) -> list[Part] | None:
    held = _withheld(r)
    if not held:
        return None
    n, read = len(held), r.words.history.read
    done = sum(it.id in read for _, it, _ in held)
    return [
        f"{n} model rationale{'' if n == 1 else 's'} withheld: each uses a word Mabillon does not"
        " print, so the item shows a notice instead and needs expert review."
        f" {done} acknowledged by the expert, {n - done} not yet. The expert acknowledges each one"
        " before confirming or overriding the claim's verdict; each acknowledgment is an audit-log"
        " entry naming the item, the word and the SHA-256 of the rationale, never its text.",
        (
            ["Claim", "Evidence item", "Stance", "Word", "Rationale SHA-256", "Acknowledged"],
            [
                [
                    c.id,
                    it.id,
                    it.stance,
                    word,
                    hashlib.sha256(it.rationale.encode()).hexdigest(),
                    "by {} (audit log entry {})".format(*read[it.id])
                    if it.id in read
                    else "not yet",
                ]
                for c, it, word in held
            ],
        ),
    ]


# ---------------------------------------------------------------- limitations


TOO_LATE = (
    "The audit in this report ran before this was said, so it used only what had been said by then."
)


def _who_else(r: PageReader, x: dict, owned: list[dict]) -> str:
    """The other phones a phone's user used, and whether the case has somebody else by the name."""
    f, me = r.facts, x["person_id"]
    used: dict[str, list[str]] = {}
    for y in sorted(owned, key=lambda y: y["id"]):
        if y["subject_id"] != x["subject_id"]:
            phone = f"{f.phones[y['subject_id']].label} ({y['subject_id']})"
            used.setdefault(y["person_id"], []).append(phone)
    out = f" The expert said the same person used {' and '.join(used[me])}." if me in used else ""
    alike = [p for p, n in sorted(f.people.items()) if p != me and same_name(n, f.people[me])]
    if alike and not used.keys() & set(alike):
        return f"{out} The case has another person of this name."
    each = [
        f" Another person of this name used {' and '.join(used[p])}." for p in alike if p in used
    ]
    return out + "".join(each)


def _limits(r: PageReader) -> list[Part]:
    w, f = r.words, r.facts
    out = [" ".join(TIERS)]
    owned = [x for x in w.stipulations if x["status"] == "confirmed"]
    gone = [x for x in w.stipulations if x["status"] == "rejected"]

    def rests(at: str, words: str) -> str:
        """What the audit did with something an expert said; it read nothing said after it began."""
        return TOO_LATE if w.history.since(at) else words

    for x in owned:
        out.append(
            f"Device ownership is a stipulation, not a finding. {x['decided_by']} stipulated on"
            f" {x['decided_at_utc']}: {x['statement']}{_who_else(r, x, owned)} Mabillon did not"
            " verify who used the phone."
            " Every finding that names this person rests on the stipulation."
        )
    if not owned:
        out.append(
            f"No device-ownership stipulation {'stands' if gone else 'was recorded'}. Findings that"
            " name a person do not establish who used each phone."
        )
    for x in gone:
        if utc(x["decided_at_utc"]) > utc(w.run[1]):
            out.append(
                "A device-ownership stipulation was withdrawn after the verdicts were set."
                f" {x['decided_by']} withdrew on {x['decided_at_utc']}: {x['statement']} A verdict"
                " in this report may rest on it until a new full audit has run."
            )
    said = {a: {} for a in ("device.names", "device.timezone")}
    for _, at, by, action, payload, _ in _log(r):
        if action in said:
            d = json.loads(payload)
            said[action][d["device_id"]] = (d, by, at)
        elif action in ("account.names", "person.alias", "event.define"):
            out.append(UNREADABLE.format(action))
    for d, (x, by, at) in sorted(said["device.names"].items()):
        out.append(
            f"Which phone the document means is an expert statement, not a finding. {by} said on"
            f" {at} that the document's {', '.join(x['names'])} is {f.phones[d].label} ({d})."
            " Mabillon did not verify it. "
            + rests(at, "Every claim that names the phone this way was audited on that device.")
        )
    aside = []  # each given zone of a phone that its import found to have changed zone
    for d, (x, by, at) in sorted(said["device.timezone"].items()):
        if not x["zone"]:  # cleared, as when its file was removed
            continue
        phone = f"{f.phones[d].label} ({d})"
        if x["zone"] and moved(w.coverage.get(f.phones[d].source, {})):
            aside.append(
                f"A time zone the expert gave a phone was set aside. {by} said on {at} that {phone}"
                f" kept time in {x['zone']}; Mabillon did not read it, because the phone recorded"
                " more than one time zone or a change of zone, so no one zone places all its"
                " records and a timed claim on it is not tested."
            )
        elif x["zone"] and d in r.zones.given:  # else for a file that was removed
            said_so = "records no time zone"
            if words := " ".join(zone_words(f.db, f.phones[d].source)):
                said_so = f"states its time zone as {words}, which Mabillon does not read"
            out.append(
                "The phone's time zone is an expert statement, not a finding. The extraction of"
                f" {phone} {said_so}; {by} said on {at} that it kept time in"
                f" {x['zone']}. Mabillon did not verify it. "
                + rests(at, "Every time range on this phone was read in that zone.")
            )
    out += aside + r.zones.limits()
    for x in w.links:
        if x["status"] == "confirmed":
            app, ident, _, _ = f.accounts[x["account_id"]]
            shown = f" (shown by name only, {x['account_id']})" * f.by_name(x["account_id"])
            covers = r.people.covers(x["account_id"])
            covers = f" It covers {covers}." if covers else ""
            out.append(
                f"Who uses an account is an expert decision, not a finding. {x['decided_by']}"
                f" confirmed on {x['decided_at_utc']} that {app} {ident}{shown} is used by"
                f" {w.history.meant(x, f.name(x['person_id']))}.{covers} Mabillon did not verify"
                " it. "
                + rests(
                    x["decided_at_utc"],
                    "Every check that ties this person to that account rests on it.",
                )
            )
    sources = sorted(f.sources.values(), key=lambda s: s.id)
    for s in sources:
        if s.fidelity == "curated_report":
            out.append(
                f"{s.file} is an examiner-curated report. Records the examiner left out were not"
                " available to Mabillon, so no absence finding can rest on it."
            )
        elif s.fidelity == "unknown" and s.kind != "govdoc":
            out.append(
                f"The coverage of {s.file} is not known, so no absence finding can rest on it."
            )
    out += _notices(r, {s.id for s in sources})
    for sid, p in sorted(w.coverage.items()):
        out += _import(r, f.sources[sid].file, p, r.zones.to_set(sid))
        out += _dates(r, sid)
    return [[*out, *_meanings(r)]]


def _notices(r: PageReader, sources: set[str]) -> list[str]:
    """What the import said of the format of each of these files."""
    last = {d["source_id"]: d["notice"] for d in r.words.notices}
    return [f"{last[s]} File {r.file_of(s)}." for s in sorted(last) if s in sources]


def _dates(r: PageReader, sid: str) -> list[str]:
    """The file's messages and calls with a date that cannot be their own (usable.py)."""
    odd = [
        x
        for kind in ("message", "call")
        for x in r.facts.recs.values()
        if x.kind == kind and x.source == sid and x.stored and not x.utc
    ]
    if not odd:
        return []
    kinds = Counter(x.kind for x in odd)
    held = " and ".join(many(n, kind) for kind, n in kinds.items())
    have, their = ("has", "its") if len(odd) == 1 else ("have", "their")
    return [
        f"In {r.facts.sources[sid].file}, {held} {have} a date before 1990 or more than two days"
        f" after the import. Mabillon does not use it as {their} time, so a claim about a time can"
        " stay open." + see([x.locator for x in odd])
    ]


def _import(r: PageReader, file: str, p: dict, zone: list[str]) -> list[str]:
    out = []
    if p.get("format_support") == "unverified":
        out.append(
            {
                "leapp": f"{file} was read with Mabillon's iLEAPP and ALEAPP reader, which is not"
                " yet verified. It was built from LEAPP's published source and run on public test"
                " phones only, never on case data, and reads only the messages, calls and contacts"
                " tables. Each record cited from this file should be compared with the same record"
                " in the LEAPP report or LAVA before it is relied on.",
                "ufdr": f"{file} was read with Mabillon's UFDR reader, which is not yet verified:"
                " its record counts have not been compared with Cellebrite Reader's own. Each"
                " record cited from this file should be compared with the same record in Cellebrite"
                " Reader before it is relied on.",
            }.get(str(p.get("importer")), UNREADABLE.format("this kind of file"))
        )
    if left := lines(p, r.services_told, zone):
        out.append(
            f"Mabillon did not read all of {file}: {headline(p, zone)} Records in the parts"
            " listed here are not in the evidence Mabillon reviewed, and times it could not read"
            " are not used."
            f" {' '.join(left)}"
        )
    return out


def _meanings(r: PageReader) -> list[str]:
    """What the findings this report prints mean."""
    used = {r.states.label(c) for c in _claims(r)}
    expert, checked = "Supported (expert-confirmed)", "Supported by the records (code checks)"
    line = (
        f"{expert} means an expert accepted every supporting item the finding stands on. "
        if expert in used
        else ""
    )
    line += "Under the current rules no claim reaches supported on AI review alone."
    if checked in used:
        line += (
            f" {checked} means every core assumption of the claim passed Mabillon's deterministic"
            " checks against the records, which the finding cites. No model label and no reviewer"
            " was used, and no expert has confirmed it. A model's label that nobody reviewed may"
            " still be listed beside a time the check worked out from the records; it does not set"
            " the status, and you can review it. It is offered only for communication, timing and"
            " count claims."
        )
    out = [line]
    if SUPPORT in used:
        out.append(
            f"{SUPPORT} means Mabillon found records it reads as supporting the claim and no expert"
            " has accepted or dismissed them yet. Until an expert does, the verdict is unproven."
            " The labels are model output and can be wrong, so the expert checks each item. The"
            " AI reviewer's acceptances only sort evidence for the expert; they never make a"
            " claim supported."
        )
    if CONFIRM in used:
        out.append(
            f"{CONFIRM} means Mabillon found records it reads as contradicting a core assumption of"
            " the claim. A contradiction found by the stance labeler counts once an expert confirms"
            " it, with a reason recorded in the audit log; until then the verdict is unproven. A"
            " failed deterministic check contradicts a claim without this step, unless the check"
            " failed on an assumption the testability agent proposed: that failure counts once an"
            " expert confirms it."
        )
    return [
        *out,
        "Unproven means the evidence Mabillon reviewed does not establish the claim. It does not"
        " mean the claim is false.",
        "A search that finds nothing does not show that something did not happen. Each check states"
        " what was searched and what the source covered (see Searches and coverage).",
        "Stance labels are model output. Every quote shown was checked by code to appear verbatim"
        " in the record; labels whose quotes failed were discarded.",
        "Times are stored in UTC. The raw value from the report is shown beside each one, because"
        " report display offsets can differ from the phone's own time zone.",
    ]


# ---------------------------------------------------------------- the claims


@rule("report", "div.claim")
def _claim(r: PageReader, n: Node) -> object:
    """One claim's block, whole; its leads are read by their own rules."""
    blocks = r.root.find("div", "claim")
    k = blocks.index(n)
    if k == 0 and len(blocks) != len(r.words.order):
        r.fault("missing text", n, f"{len(blocks)} claims", f"{len(r.words.order)} claims")
    c = r.words.claims.get(r.words.order[k]) if k < len(r.words.order) else None
    if c is None or n.attrs.get("id") != c.id:
        r.fault("wrong text", n, n.attrs.get("id", ""), f"claim {c.id if c else 'none'}")
        return GO
    kids = [x for x in n.kids if isinstance(x, Node)]
    leads = next((i for i, x in enumerate(kids) if x.is_a("div", "alts")), len(kids))
    if leads < len(kids):
        r.same(kids[leads - 1], "Other explanations to check")
    _fill(r, n, kids[: leads - 1] if leads < len(kids) else kids, _block(r, c))
    for g in given_parts(r, c):
        answer_faults(r, n, c, g.part)
    rows = [x for x in n.find("tr") if x.attrs.get("id", "").startswith("ev:")]
    ids = [it.id for it in _cited(c)]
    if [x.attrs["id"] for x in rows] != ids:
        r.fault("wrong text", n, "the rows of other items", " ".join(ids))
    if n.one("span", "verdict") is None:
        r.fault("missing text", n, "", r.states.label(c))
    return GO


def _check_decided(c: Claim, stale: bool = False) -> str:
    """Why no record went to the model: a failed check had decided the claim."""
    v = c.verdict
    said = "A check on the phone records failed on a core part of this claim, so the"
    if v is not None and v.verdict == "contradicted" and not stale:
        said += " verdict rules contradict it whatever the evidence says."
    else:
        said += " audit contradicted it."
        said += " An expert set the verdict instead." * (v is not None and v.note is not None)
    cite = sum(k.outcome == "fail" and bool(k.records) for k in c.checks)
    if not cite:
        return f"{said} The model was not asked to label any evidence."
    what = "What each failed check cites" if cite > 1 else "What that check cites"
    return f"{said} {what} is the evidence; the model was not asked to label any."


def _cited(c: Claim) -> list[Item]:
    return [x for x in c.items if x.stance != "irrelevant"]


def _block(r: PageReader, c: Claim) -> list[Part]:
    s, v, run = r.states, c.verdict, _run(r)
    by = "(model-proposed)" if c.proposed else "by the expert"
    out: list[Part] = [
        f"{c.id} · {r.place_of(c.paragraph)} · {c.kind} · claim {c.status} {by}",
        c.text,
        s.label(c),
        *s.wrong_date(c),
    ]
    out += [f"{topic}: {text}" for topic, text in s.gap_lines(c)]
    recs = [r.facts.recs[i] for k in c.checks for i in k.records if i in r.facts.recs]
    rests = {x.source for x in c.items} | {i for k in c.checks for i in k.sources}
    out += _notices(r, rests | {f.source for f in recs})
    apps = {a for x in c.assumptions for a in x.params.get("channels") or ()}
    held = [r.facts.recs[x.record] for x in _cited(c)] + recs
    apps |= {f.app for f in held if f.kind == "message"}
    for app in sorted(apps, key=lambda a: (a.casefold(), a)):
        if app.casefold() in WIDER:
            out.append(
                f"{app} holds {WIDER[app.casefold()]} together."
                + (
                    " Unless a record's own line says which service it was stored as, it may be"
                    " either"
                    if r.services_told
                    else " Its records do not say which kind a message is, so a record from"
                    f" {app} may be either"
                )
                + ", whatever word the claim uses."
            )
    if v is None:
        return [*out, UNREADABLE.format("a claim that has no verdict")]
    if _open(c) and s.support(c):
        out.append(
            "Mabillon found supporting evidence: 0 item(s) accepted by the AI reviewer and"
            f" {s.support(c)} not reviewed, waiting for an expert to agree or disagree. Until an"
            " expert accepts the key evidence, the claim stays unproven."
        )
    if s.to_confirm(c):
        out += [t.removeprefix(f"{CONFIRM}. ") for _, t in s.needs(c) if t.startswith(CONFIRM)]
    out += steps(s.near_waiting(c))
    if edited := r.words.history.edited.get(c.id):
        out.append(f"The claim {edited} changed after this audit. Run the full audit again.")
    dates = s.wrong_date(c)  # said under the verdict already
    out.append([x for x in s.why(c) if x not in dates])
    out.append(
        "The rules' exact words, the rule version and run, and how each core assumption was"
        f" covered: Appendix, {c.id}."
    )
    out += [signed] if (signed := s.signoff(c)) else []
    out += [x for x, _ in r.zones.lines(r.zones.held(c))]
    if c.assumptions:
        out.append(
            (
                HEADS["assumptions"].split("|"),
                [
                    [shown(a.text), a.kind, "yes" if a.core else "no", a.tier, r.cover(c, a)]
                    for a in c.assumptions
                ],
            )
        )
    if c.checks:
        out.append(
            (
                HEADS["checks"].split("|"),
                [
                    [f"{k.name} {k.version}", k.outcome, shown(k.searched), shown(k.detail)]
                    for k in c.checks
                ],
            )
        )
    if (run.get("unlabeled") or {}).get(c.id):
        out.append(_check_decided(c, s.overtaken(c)))
    if ids := r.unanswered(c):
        recs = [r.facts.recs[i] for i in ids[: no_answers.SHOWN]]
        out.append(no_answers.told(len(ids)))
        out.append([f"{r.facts.exported(f)} · {f.id}" for f in recs] + no_answers.more(len(ids)))
    if s.untested(c):
        out += [(run.get("not_tested") or {}).get(c.id) or NOT_SET_UP, HOLDINGS, r.held_files()]
    if parts := parts_rows(r, c):
        out += [PARTS_HEAD, (PARTS_HEADS, parts)]
    cited = _cited(c)
    if cited:
        out.append((HEADS["items"].split("|"), [_item(r, x) for x in cited]))
    elif not ids and not parts:
        out.append("No relevant evidence items were stored for this claim.")
    if hidden := len(c.items) - len(cited):
        out.append(f"{hidden} retrieved records were labeled irrelevant.")
    return out


DID = {"accepted": "Accepted", "dismissed": "Dismissed", "open": "Reopened"}


def _said_of(it: Item) -> str:
    """An examiner's last word on a record, with their reason as they wrote it."""
    if not it.reviews:
        return "Not reviewed"
    kind, by, status, reason, _ = it.reviews[-1]
    if kind != "expert":
        return UNREADABLE.format("a review that is not an expert's")
    if it.again:
        return f"{_not_for_these(it)} this item."
    return f"{DID[status]} by {by}: {reason}"


def _not_for_these(it: Item) -> str:
    """A decision that was made for other words than the claim's."""
    assert it.again is not None  # noqa: S101 - the callers ask
    kind, by, status, _, _ = it.reviews[-2]
    if kind != "expert" or status not in ("accepted", "dismissed"):
        return UNREADABLE.format("a review that is not an expert's")
    return f"Not reviewed: {it.again.since} after {by} {status}"


def _step(it: Item, decided: str) -> str:
    """What became of a model's label, and whether that was after the verdict on the page."""
    if not it.reviews:
        return "Not reviewed: model proposed, no expert has decided it"
    kind, by, status, _, at = it.reviews[-1]
    if kind != "expert":
        return UNREADABLE.format("a review that is not an expert's")
    if it.again:
        return f"{_not_for_these(it)} it"
    did = "confirmed" if status == "accepted" else DID[status].lower()
    return f"Expert {did}: {by}{' (after this verdict was decided)' * (at > decided)}"


def _item(r: PageReader, it: Item) -> list[str]:
    """One evidence row: the quote, its record as exported, the label and its place."""
    f = r.facts.recs[it.record]
    note = r.label_note(it)
    if held := r.withheld(it):
        note = f"{note.split('. ')[0]}. {held.partition(' Acknowledge the withheld')[0]}"
    if it.id in r.words.challenged:
        note += " Found by the challenge step: code's counter-searches found this record."
    return [
        f"{it.quote} {r.facts.exported(f)}{r.beside(it)} {note}",
        it.stance,
        it.shown_tier,
        _said_of(it),
        f"{f.source} {f.locator} {it.record}",
    ]


# ---------------------------------------------------------------- the appendix


@rule("report", "div.claim-ids")
def _ids(r: PageReader, n: Node) -> object:
    """One claim's reasons as stored, and what each core part's cover rests on."""
    blocks = r.root.find("div", "claim-ids")
    k = blocks.index(n)
    c = r.words.claims.get(r.words.order[k]) if k < len(r.words.order) else None
    if k == 0 and len(blocks) != len(r.words.order):
        r.fault("missing text", n, f"{len(blocks)} claims", f"{len(r.words.order)} claims")
    if c is None or n.attrs.get("id") != f"ids-{c.id}" or c.verdict is None:
        r.fault("wrong text", n, n.attrs.get("id", ""), f"claim {c.id if c else 'none'}")
        return GO
    v, run = c.verdict, _run(r)
    parts: list[Part] = [
        f"{c.id} · back to the claim",
        [shown(x) for x in v.reasons],
        f"Rule version {v.rules}, decided {v.at} in {run['id']}.",
        "How this verdict was reached",
        f"Models propose labels; the verdict rules decide (rules {v.rules}); an expert confirms."
        " Review status is shown as it is now.",
    ]
    if v.note is not None:
        parts.append(
            "The expert set this verdict by override, with the note above. The rows show what the"
            " rules found."
        )
    rows = _trace(r, c)
    if rows:
        parts.append((HEADS["trace"].split("|"), rows))
    else:
        parts.append("The verdict relies on no evidence, check or stipulation.")
    _fill(r, n, [x for x in n.kids if isinstance(x, Node)], parts)
    for a in n.find("a"):
        if a.attrs.get("href", "").removeprefix("#") not in (c.id, *(x.id for x in c.items)):
            r.fault("wrong text", a, a.attrs.get("href", ""), f"claim {c.id} or its item")
    return None


def _trace(r: PageReader, c: Claim) -> Cells:
    """Each core part with what the rules relied on for it, or what was found and not used."""
    v = c.verdict
    assert v is not None  # noqa: S101 - the caller has one
    items, checks = {x.id: x for x in c.items}, {k.id: k for k in c.checks}
    parts = {a.id: a for a in c.assumptions}
    stips = {x["id"]: x for x in r.words.stipulations}
    proposed = {g.id: g.part for g in given_parts(r, c)}
    used = [
        i for k in ("evidence", "checks", "stipulations", "parts") for i in v.cited.get(k) or ()
    ]
    r.states.why(c)
    alike = r.states.numbered  # the lines' numbers, beside the ids they stand for

    def row(label: str, i: str, relied: bool = True) -> list[str]:
        lead = "Relied on" if relied else "Found, not relied on"
        if i in items:
            it = items[i]
            who = r.label_note(it).split(". ")[0].rstrip(".")
            return [
                label,
                lead,
                f"Evidence {i}: {it.stance}, record {it.record}"
                + (f", {alike[it.record]}" if it.record in alike else ""),
                f"{who}: model proposed",
                _step(it, v.at),
            ]
        if i in checks:
            k = checks[i]
            return [
                label,
                lead,
                f"Check {k.name} {k.version}: {k.outcome}",
                "Code (deterministic, no model)",
                f"Expert confirmed: {said[1]}"
                if (said := r.words.history.answers.get(i)) and said[0] and i in used
                else "None needed: a code result anyone can re-run",
            ]
        if i in proposed:
            p = proposed[i]
            return [
                label,
                lead,
                f"Part of the claim {p.words}: {rests(p)}",
                f"Labeled by {r.words.search.model} ({r.words.search.where}): model proposed",
                step(p),
            ]
        x = stips.get(i)
        if x is None:
            return [label, lead, i, "not recorded", ""]
        said = f"Expert {x['status']}: {x['decided_by'] or 'not decided'}"
        return [label, lead, f"Stipulation: {x['statement']}", "The expert", said]

    out: Cells = []
    listed: set[str] = set()
    for aid, (covered, tier) in v.coverage.items():
        a: Assumption | None = parts.get(aid)
        how = f"covered at {tier or '?'}" if covered else "not covered"
        label = f"{shown(a.text) if a else aid} {how}"
        cited = v.cites.get(aid) or []
        out += [row(label, i) for i in cited]
        listed.update(cited)
        if covered:
            continue
        found = [k.id for k in c.checks if k.assumption == aid]
        found += [x.id for x in _cited(c) if x.assumption == aid]
        found = [i for i in found if i not in listed]
        out += [row(label, i, i in used) for i in found]
        listed.update(found)
        if not cited and not found:
            out.append([label, "Nothing found", "", "", ""])
    for i in dict.fromkeys(used):
        if i not in listed:
            aid = items[i].assumption if i in items else checks[i].assumption if i in checks else ""
            out.append(row(shown(parts[aid].text) if aid in parts else "Cited by the verdict", i))
    return out


def _appendix(r: PageReader) -> list[Part]:
    return [
        "Each claim's reasons as the verdict rules stored them, word for word, with every case id,"
        " the rule version and run, and how each core assumption was covered. The claims above give"
        " the same reasons in plain lines."
    ]


# ---------------------------------------------------------------- the sections after the claims


def _searches(r: PageReader) -> list[Part]:
    rows = []
    for c in _claims(r):
        for k in c.checks:
            a = r.words.assumptions[k.assumption]
            if a.kind != "completeness":
                continue
            held = [r.facts.sources[s] for s in k.sources]
            where = "; ".join(f"{s.file} ({s.fidelity})" for s in held) or "none named"
            rows.append(
                [c.id, shown(a.text), f"{k.name} {k.version}", k.outcome, shown(k.searched), where]
            )
    heads = "Claim|Assumption|Check|Outcome|What was searched|Sources (coverage)".split("|")
    return [
        "Absence and count findings rest on searches. A search that finds nothing shows only that"
        " the searched records do not contain it; records a source never held, or that an examiner"
        " left out of a curated report, were not searched.",
        (heads, rows) if rows else "No absence or count check ran in this audit.",
    ]


def _timeline(r: PageReader) -> list[Part]:
    if not r.timeline.rows:
        return [
            "The government document states no date Mabillon could read."
            if r.words.docs
            else "No government document is imported, so there are no dates to compare."
        ]
    return [
        f"{summary(r)} Tolerance {r.timeline.minutes} min. Code reads the dates and ties a record"
        " to a statement only by the quoted words or call number in the same sentence. These"
        " findings do not change any verdict.",
        AS_WRITTEN,
    ]


def _quiet(r: PageReader) -> list[Part]:
    threads = sum(g.scope == "thread" for g in r.quotes.counts.stretches(r.hours))
    more = f" {threads} more stretches inside single threads are listed on the review screen."
    return [
        f"Stretches of at least {r.hours} h with no records, on each phone and in each app, where"
        f" the series' own pace would put at least 8 records. {NOT_FOUND}{more if threads else ''}",
        *_other_zone(r),
    ]


def _other_zone(r: PageReader) -> list[str]:
    """The phones the examiner said were in another zone, whose quiet stretches the report does
    not set beside the document's times."""
    f = r.facts
    kept = sorted(sid for sid, s in f.sources.items() if s.kind != "govdoc")
    names = [f.phone_of[sid].label for sid in kept if r.zones.denied(sid)]
    if not names or not r.timeline.rows:
        return []
    were, their = ("was", "its") if len(names) == 1 else ("were", "their")
    return [
        f"{', '.join(names)} {were} in another time zone than stated, by the examiner's answer, so"
        f" {their} quiet stretches are not matched to dates in the document."
    ]


def _restore(r: PageReader) -> list[Part]:
    return [
        "Messages the government quotes in its exhibits, found in the extraction and shown in their"
        " own conversations. Code finds and verifies every match; no model decides one. Context can"
        " weaken or strengthen the government's reading.",
        *([] if r.exhibits.all else ["No exhibit was added to this case."]),
    ]


def _sources(r: PageReader) -> list[Part]:
    rows = [
        [
            f"{file} {sid}",
            KINDS.get(kind, kind),
            COVERAGE.get(fidelity, fidelity),
            EXTRACTION.get(extraction, extraction),
            sha,
            f"{tool or ''} {version or ''}",
        ]
        for sid, kind, fidelity, extraction, file, sha, tool, version in r.facts.db.execute(
            "SELECT id, kind, fidelity, extraction_type, file_name, sha256, tool_name,"
            " tool_version FROM sources ORDER BY id"
        )
    ]
    return [("File|Kind|Coverage|Extraction|SHA-256|Tool".split("|"), rows)]


def _names(r: PageReader) -> list[Part] | None:
    """Each id the report shows by name, once, with that name."""
    used: dict[str, str] = {}
    for n in r.root.all():
        title = n.attrs.get("title", "")
        if CASE_NAME.match(title) and not r.said_plain(r.raw(n)).startswith("Stipulated: "):
            used[title] = r.facts.name(title) or ""
    if not used:
        return None
    rows = sorted(used.items(), key=lambda x: (x[1].lower(), x[0]))
    return [
        "Claims, checks and verdict traces name people, phones and accounts as the case names them."
        " Each name stands for the case id below, which the rules and the audit log use.",
        (["Name", "Case id"], [[name, i] for i, name in rows]),
    ]


def _model_runs(r: PageReader) -> list[tuple]:
    return sorted(r.words.runs.values(), key=lambda x: (x[1], x[0]))


def _again(r: PageReader) -> list[Part]:
    run = _run(r)
    out = []
    if run:
        out.append(
            "Every verdict re-derives from the recorded labels, check results and expert decisions"
            f" under rules {run['rules']}. A reproducibility bundle (made with export-bundle,"
            " checked with verify-bundle) lets another examiner check that offline."
        )
    for _, purpose, name, sha, _, params, _ in _model_runs(r):
        head = f"{purpose.capitalize()}: "
        if str(sha).startswith("api:"):
            model = json.loads(params or "{}").get("api_model") or name
            head += (
                f"Labels from a hosted model (Anthropic, {model}). They cannot be regenerated"
                " exactly; the recorded labels and rules are reproducible."
            )
        else:
            head += UNREADABLE.format("a local model")
        out.append(head)
    return [list(dict.fromkeys(out)) or ["No audit has run and no model run is recorded."]]


def _versions(r: PageReader) -> list[Part]:
    run, rows = (
        _run(r),
        [["Report", r.report_version], ["Other explanations (code)", r.leads_version]],
    )
    if run:
        first = r.words.configs.get(r.words.first_run, {})  # the audit that asked the model
        step = first.get("challenge")
        rows += [
            ["Mabillon build", _build(run)],
            ["Mabillon pipeline", run["pipeline"]],
            ["Contracts", run["contracts"]],
            ["Verdict rules", run["rules"]],
            ["Quote check", str(run["config"].get("quote_check"))],
            ["Challenge step", f"ran ({step})" if step else "skipped for this run"],
        ]
        if isinstance(cloud := run["config"].get("cloud"), dict):
            rows.append(["Case's model", str(cloud.get("why", ""))])
    rows += [
        [f"Importer for {s}", f"{p['importer']} {p['importer_version']}"]
        for s, p in sorted(r.words.coverage.items())
    ]
    rows.append(
        [
            "Forwarded marks",
            "on the record, with the original author when the extraction names one",
        ]
    )
    rows.append(
        [
            "Model contradictions without an expert",
            "none: every model contradiction counts once an expert confirms it"
            f" (rules {run.get('rules')})",
        ]
    )
    for _, purpose, name, sha, prompt, _, seed in _model_runs(r):
        said = "not recorded" if seed is None else seed
        rows.append(
            [f"Model for {purpose}", f"{name}, prompt {prompt}, SHA-256 {sha}, seed {said}"]
        )
    return [(["Part", "Version"], rows)]


def _run_part(r: PageReader) -> list[Part]:
    run = _run(r)
    if not run:
        return [UNREADABLE.format("no run")]
    if run["config"].get("mode") not in (None, "rules_only") or run.get("fake"):
        return [UNREADABLE.format("this kind of run")]
    if run["config"].get("mode") == "rules_only" and run.get("skipped"):
        return [UNREADABLE.format("claims whose verdict was not decided again")]
    stored = 0 if _redone(run) else len(r.words.items)
    out: list[Part] = [
        f"Run {run['id']}, started {run['started']}. Mabillon {_build(run)}, pipeline"
        f" {run['pipeline']}, contracts {run['contracts']}, rule version {run['rules']}, quote"
        f" check {run['config'].get('quote_check')}. {stored} evidence items stored;"
        f" {run.get('irrelevant_labels')} answers called a record irrelevant;"
        f" {run.get('dropped_labels')} labels discarded; {run.get('reviewer_failures')} reviewer"
        f" failures counted as dismissals.{_redone(run)}",
        (["Step", "Component"], [[k, str(v)] for k, v in sorted(run["components"].items())]),
    ]
    if r.words.runs:
        heads = "Id|Purpose|Model|Model SHA-256|Prompt|Parameters|Seed".split("|")
        rows = [["" if v is None else str(v) for v in x] for _, x in sorted(r.words.runs.items())]
        out += ["Model runs", (heads, rows)]
    return out


def _audit(r: PageReader) -> list[Part]:
    """The log in numbers, its chain worked out again, and each of the experts' entries."""
    log, prev, whole = _log(r), "", True
    for _, at, actor, action, payload, sha in log:
        said = json.dumps([prev, at, actor, action, payload], ensure_ascii=False)
        prev = hashlib.sha256(said.encode()).hexdigest()
        whole = whole and prev == sha
    mine = [x for x in log if x[2].startswith("expert:") and x[3] != "view"]
    done = ", ".join(f"{k} {v}" for k, v in sorted(Counter(x[3] for x in mine).items()))
    states = Counter(s for (s,) in r.facts.db.execute("SELECT status FROM pipeline_runs"))
    rows = []
    for seq, at, actor, action, payload, _ in mine:
        p = json.loads(payload)
        if action.startswith("flag."):
            p = {k: v for k, v in p.items() if k in _FLAG}
        said = "; ".join(f"{k}: {v}" for k, v in p.items() if v not in (None, ""))
        rows.append([str(seq), at, actor, action, said])
    return [
        f"{len(log)} entries from {log[0][1]} to {log[-1][1]}. Hash chain"
        f" {'verified' if whole else 'FAILED VERIFICATION'}. Last hash {log[-1][5]}.",
        f"Experts: {', '.join(sorted({x[2] for x in mine})) or 'none'}. Expert actions:"
        f" {done or 'none'}. Pipeline runs:"
        f" {', '.join(f'{k} {v}' for k, v in sorted(states.items())) or 'none'}.",
        ("#|When (UTC)|Expert|Action|Details".split("|"), rows),
    ]


_FLAG = ("flag_id", "claim_id", "kind", "evidence_id", "should_be")


def _activity(r: PageReader) -> list[Part]:
    if any(x[3] == "activity.report" for x in _log(r)):
        return [UNREADABLE.format("the examiner's activity in its report")]
    return [
        "Not included. This case leaves examiner activity (pages opened and time on them) out of"
        " the report, as Mabillon does unless the expert includes it. The audit log keeps every"
        " page view."
    ]


# the report's sections in order: what each holds before its own rows, None where another
# reader or a rule of this module reads it all
SECTIONS = (
    ("Summary", _summary),
    ("Withheld model rationales", _withheld_part),
    ("Limitations", _limits),
    ("Claims", None),
    ("Searches and coverage", _searches),
    ("Timeline check", _timeline),
    ("Quiet stretches", _quiet),
    ("Context Restore", _restore),
    ("Selection audit", None),
    ("Sources", _sources),
    ("Names used in this report", _names),
    ("What can be checked again", _again),
    ("Versions", _versions),
    ("Run", _run_part),
    ("Audit log", _audit),
    ("Examiner activity", _activity),
    ("Appendix: each verdict's exact rule text and ids", _appendix),
)


# after their first lines, these hold rows that other rules read
SHARED = ("Timeline check", "Quiet stretches", SECTIONS[-1][0])


@rule("report", "table")
def _table(r: PageReader, n: Node) -> object:
    """The Selection audit's one table of its own: the quotes no message was found for."""
    return unplaced(r, n) if "Quoted words" in [r.said(x) for x in n.find("th")] else GO


@rule("report", "pre.letter")
def _letter(r: PageReader, n: Node) -> object:
    """The draft request: what it says was produced, each file it asks for as the case holds it,
    and the exhibits whose messages were not found."""
    db = r.facts.db
    m = re.search(r"\(Mabillon request draft ([\d.]+)\)", r.said(n))
    first = m is not None and m[1] == "1.1.0"  # the letter as it was before 1.2.0
    blank = "[not stated in the report]"
    asked, full, kinds = [], [], []
    for sid, file, fidelity, extraction, sha, tool, at in db.execute(
        "SELECT id, file_name, fidelity, extraction_type, sha256, TRIM(COALESCE(tool_name, '') ||"
        " ' ' || COALESCE(tool_version, '')), extracted_at_utc FROM sources"
        " WHERE kind != 'govdoc' ORDER BY id"
    ):
        if fidelity == "full_extraction":
            full.append(file)
            continue
        kinds.append(fidelity == "curated_report")
        phones = [p for (p,) in db.execute("SELECT label FROM devices WHERE source_id=?", (sid,))]
        how = "examiner-curated report" if kinds[-1] else "coverage not stated in the file"
        kind = extraction.replace("_", " ")
        asked.append(
            f"{len(asked) + 1}. {file} ({how}) Device: {'; '.join(phones) or blank} Extraction type"
            f" as reported: {kind if first or kind != 'unknown' else blank} Tool as reported:"
            f" {tool or blank} Extraction date as reported:"
            f" {f'{at} (UTC)' if at else '[not stated]'} SHA-256 of the file received: {sha}"
        )
    whole = (
        f"A full extraction was already produced for: {'; '.join(full)}. This request covers the"
        " other sources only."
    )
    if first:
        said = f"{OPENING} {PRODUCED} {ASKS} listed: {WANTED} Reports produced so far:"
    else:
        said = (
            f"{OPENING} {_produced(kinds)} {ASKS} listed, except what has already been produced:"
            f" {WANTED} Files this request covers:"
        )
    return r.same(
        n,
        " ".join(
            [said, *asked, *([] if first else _not_located(r)), *([whole] if full else []), SIGNED]
            + [f"(Mabillon request draft {'1.1.0' if first else '1.2.0'})"]
        ),
    )


def _produced(curated: list[bool]) -> str:
    """What the files listed are, as far as each says."""

    def which(held: bool) -> tuple[str, bool]:
        ns = [str(i) for i, k in enumerate(curated, 1) if k == held]
        if len(ns) == len(curated):
            return "It" if len(ns) == 1 else "Each", False
        return f"Item{'s' if len(ns) > 1 else ''} {', '.join(ns)}", len(ns) > 1

    out = (
        "The phone evidence produced in discovery so far includes the"
        f" file{'' if len(curated) == 1 else 's'} listed below."
    )
    if any(curated):
        who, many = which(True)
        are = "are examiner-generated reports" if many else "is an examiner-generated report"
        out += f" {who} {are}. {CHOSEN}"
    if not all(curated):
        who, many = which(False)
        out += (
            f" {who} {'do' if many else 'does'} not state whether everything in the extraction is"
            " included."
        )
    return out


def _not_located(r: PageReader) -> list[str]:
    """The exhibits with a message not found, and how many say nothing until searched again."""
    x = r.exhibits
    due = [ex for ex in x.all if x.due(ex) or not any(p.sources for p in ex.parts)]
    current = [ex for ex in x.all if ex not in due]
    held = [(ex.label, *x.found(ex), sum(bool(x.reworded(p)) for p in ex.parts)) for ex in current]
    # found, or found with other marks, beside words that may be the message's too
    loose = {id(p) for ex in current for p in ex.parts if x.reworded(p) and x.in_front(p)}
    front = len(loose)
    beside = [
        (ex.label, sum(not x.aside(p) and (x.unsure(p) or id(p) in loose) for p in ex.parts))
        for ex in current
    ]
    out = [
        f"- {label}: {of - got - same} of {of} quoted message{'' if of == 1 else 's'} not located"
        for label, got, of, same in held
        if got + same < of
    ]
    if out:
        out = [
            "In addition, some messages quoted in the government's exhibits could not be located in"
            " the phone records produced so far, so the defense cannot review them in context:",
            *out,
            "Please produce the native records for those messages with their surrounding"
            " conversations, or identify where they appear in the material already produced.",
        ]
    if k := sum(same for *_, same in held) - front:
        out.append(
            f"[Before sending: {k} quoted message{' is' if k == 1 else 's are'} not listed as not"
            f" located. The phone records do not hold {'it' if k == 1 else 'them'} word for word,"
            " but a message holds the same words with different punctuation. The exhibit's page"
            " shows which.]"
        )
    if k := sum(n for _, n in beside):
        where = "; ".join(f"{label}: {n}" for label, n in beside if n)
        out.append(
            f"[Before sending: {k} quoted message{' is' if k == 1 else 's are'} not listed as not"
            f" located ({where}), but the exhibit prints words or a time beside"
            f" {'it' if k == 1 else 'them'} that Mabillon did not compare with the phone records."
            " If those are part of the message, ask for it too. The exhibit's page shows them.]"
        )
    left = [(ex.label, sum(x.aside(p) for p in ex.parts)) for ex in current]
    if k := sum(n for _, n in left):
        where = "; ".join(f"{label}: {n}" for label, n in left if n)
        parts = "part of an exhibit is" if k == 1 else "parts of the exhibits are"
        out.append(
            f"[Before sending: {k} {parts} not counted as"
            f" {'a quoted message' if k == 1 else 'quoted messages'} ({where}), because"
            f" {'it' if k == 1 else 'each'} is only a name, a time, or one word printed beside"
            f" them. If {'it' if k == 1 else 'one'} is a message itself and the phone records do"
            f" not show it, ask for it too. The exhibit's page marks {'it' if k == 1 else 'them'}.]"
        )
    if due:
        k = len(due)
        out.append(
            f"[Before sending: this draft does not say whether the messages in {k}"
            f" exhibit{'' if k == 1 else 's'} were located. The files in the case, or Mabillon's"
            " search, changed after the last search, or the case held no message to search. The"
            f" Exhibits page marks {'it' if k == 1 else 'each one'}.]"
        )
    return out


OPENING = (
    "DRAFT FOR COUNSEL'S REVIEW. Generated by Mabillon from the imported sources. Not legal advice."
    " Check every detail against the discovery before sending. [Date] [Name], [Title] [Office of"
    " the prosecuting attorney] [Address] Re: [Case caption], [Case number]. Request for complete"
    " phone extractions and extraction documentation Dear [Name]:"
)
CHOSEN = (
    "A report of this kind contains only the records the examiner chose to include, so it does not"
    " show the full contents of the extraction it was generated from."
)
PRODUCED = (
    "The phone evidence produced in discovery so far consists of the examiner-generated report(s)"
    f" listed below. {CHOSEN}"
)
ASKS = "To review that evidence completely, the defense requests the following for each device"
WANTED = (
    "1. The complete forensic extraction in its native format (for example the full extraction"
    " package or image produced by the acquisition tool, and any reader package made from it), with"
    " its hash values. 2. The extraction summary or acquisition report: acquisition method and"
    " extraction type, tool name and version, date and time of acquisition, the examiner, and the"
    " hash verification results. 3. A description of how the report was produced from the"
    " extraction: the filters, search terms, categories, date ranges, tags or bookmarks used to"
    " select records, and the time zone and display settings applied. 4. The examiner's notes and"
    " any processing logs for the extraction and the report."
)
SIGNED = (
    "Please let me know when these materials will be available, or contact me to arrange a time to"
    " inspect them. Sincerely, [Name] [Counsel for the defendant]"
)
