"""The page in front of the report, read whole: what is still open before the report goes out, what
it says now and what each verdict rests on, the limits it prints, and its parts.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

import re
from collections import Counter

from eval.fidelity.case_facts import utc
from eval.fidelity.case_people import counted, listed
from eval.fidelity.case_standing import (
    GROUNDS,
    REVIEW,
    SAVE,
    UNPROVEN,
    Standing,
    clock,
    files_said,
    goes,
    stack,
)
from eval.fidelity.case_words import Claim
from eval.fidelity.claim_state import CHECKED, CONFIRM, EXPERT, SUPPORT, UNTESTED
from eval.fidelity.import_lines import lines
from eval.fidelity.page_tree import Node
from eval.fidelity.read_words import GO, PageReader, rule

LISTED = 5  # the claims a step lists
ASK = "Draft a request for the full extractions"
PARTS = (
    ("Summary", "How many claims got each verdict."),
    (
        "Withheld model rationales",
        "Reasons the AI gave that use a word Mabillon does not print, and who acknowledged each.",
    ),
    (
        "Limitations",
        "Every limit in full: who stated what, which files are curated or untested, and what each"
        " verdict and tier means.",
    ),
    (
        "Claims",
        "Each claim whole: its verdict, why, what has to be true, what was searched, and each"
        " record with its tier and who decided it.",
    ),
    (
        "Searches and coverage",
        "For counts and claims of no contact: what was searched, and what each file covers.",
    ),
    (
        "Timeline check",
        "Each date the document states, next to the phone records. In Mabillon: Timeline.",
    ),
    (
        "Quiet stretches",
        "Long stretches with no records in one app or on one phone. In Mabillon: Gaps in the"
        " records.",
    ),
    (
        "Context Restore",
        "The messages an exhibit shows, found in the phones and put back in their conversation. In"
        " Mabillon: Exhibits.",
    ),
    (
        "Selection audit",
        "What the document quotes and the messages around each quote, then the draft request for"
        " the full extractions. In Mabillon: Quoted messages.",
    ),
    (
        "Sources, Names",
        "Every file with its SHA-256 hash, and the case ids behind the names the report uses.",
    ),
    (
        "What can be checked again, Versions, Run",
        "Which rules, versions and models were used, so another expert can check the work.",
    ),
    (
        "Audit log",
        "Every decision, with who made it and when, and the log's last hash: with the copy you hand"
        " over, you can show later whether an earlier entry changed. In Mabillon: Audit log.",
    ),
    ("Appendix", "Each verdict's exact rule text and ids."),
)


@rule("front", "title")
def _title(r: PageReader, n: Node) -> object:
    return r.same(n, "Report · Mabillon")


@rule("front", "div.pg-report")
def _front(r: PageReader, n: Node) -> object:
    """Every part of the page in its place, and no other."""
    s = Standing(r)
    if s.next is None or r.words.run is None:
        return GO  # no audit to speak of: this reader has no words for it
    kids = stack(
        r,
        n,
        [
            ("header.k-head", _head(s)),
            (
                "div.k-gh",
                f"Still open Steps {min(s.step, REVIEW)} to 8 of 9. A copy saved now prints"
                + (
                    " the verdicts as the last update left them."
                    if s.zones
                    else " each of these as it stands."
                ),
            ),
            ("div.k-aside", None),
            ("div.rep-two", None),
            (
                "div.k-gh",
                "What is in it Examiner activity (which claims you opened, and for how long) is"
                " left out. Once included, anyone who reads the report sees it. Change it on"
                " Examiner activity",
            ),
            ("div.k-folds", None),
        ],
    )
    if len(kids) != 6:
        return None
    for box, want in (
        (kids[2], [("ol.rep-steps", None), ("section.k-card", _save(r, kids[2], s))]),
        (kids[3], [("section", None), ("section", None)]),
    ):
        inner = stack(r, box, want)
        if len(inner) != 2:
            return None
        if box is kids[2]:
            stack(r, inner[0], [("li", x) for x in _steps(s)])
        else:
            _says(r, inner[0], s)
            _limits(r, inner[1], s)
    parts = [p for p in PARTS if s.withheld or p[0] != "Withheld model rationales"]
    said = " ".join(f"{a} {b}" for a, b in parts)
    title = f"Each part of the report, and what it holds {len(parts)}"
    stack(r, kids[5], [("details", f"{title} {said}")])
    _links(r, n, s)
    return None


def _head(s: Standing) -> str:
    k = len(s.waiting)
    out = (
        "Report Read the report What you hand to the lawyer: each claim, its verdict, and the"
        " records behind it. Not finished: "
    )
    if s.zones:
        return f"{out}{s.zones_wait[:1].lower()}{s.zones_wait[1:]} {s.go}"
    if s.step == REVIEW:
        need = "needs" if k == 1 else "need"
        return f"{out}{counted(k, 'claim')} {need} you Review the next claim"
    if s.step == SAVE:
        return out.replace("Not finished: ", f"Nothing waits on you: {_all_signed(s)}")
    return f"{out}{counted(len(s.unsigned), 'verdict')} to confirm Confirm the next verdict"


def _all_signed(s: Standing) -> str:
    return f"{s.signed} of {counted(len(s.judged), 'verdict')} {s.did}"


# ---------------------------------------------------------------- the steps before the last


def _steps(s: Standing) -> list[str]:
    """The steps left, each with how it stands, and the claims the first open one is on."""
    of, k = len(s.judged), len(s.waiting)
    all_ = counted(of, "claim" if of == len(s.claims) else "audited claim")
    done = f"{s.signed} of {of} {s.did}. The report prints your name and the time beside each"
    done += " verdict you confirm."
    left = f"{s.need}." if s.need else f"{k} of {all_} left"
    first = (
        f"6 Review the records {left} {_claims(s, [c for c in s.waiting if c not in s.late], True)}"
    )
    third = f"8 Confirm each verdict {done}"
    if s.zones:
        again = f"5 Run the audit {s.zones_wait}. Answer first, then run the audit again."
        first = first if k else "6 Review the records No claim waits for you now"
        return [again, first, "7 Re-run verdicts The audit sets each verdict", third]
    if s.step != REVIEW:
        first = f"Done Review the records {_reviewed(s)}"
        third += f" {_claims(s, s.unsigned)}"
    if s.step == SAVE:
        by = {c.verdict.confirmed_by or "" for c in s.judged if c.verdict}
        who = listed([x.removeprefix("expert:") for x in sorted(by)])
        third = f"Done Confirm each verdict {s.signed} of {of} {s.did} by {who}."
        third += " The report prints the name and the time beside each."
    at = f"Up to date. Last updated {clock(s.w.run[1])}"
    return [first, f"Done Re-run verdicts {at}", third]


def _reviewed(s: Standing) -> str:
    """Nothing waits. A record on a claim that is settled without it can still be undecided."""
    k = s.undecided
    out = (
        f"No claim waits for you. {counted(k, 'record')} on settled claims"
        f" {'is' if k == 1 else 'are'} not decided, and the report shows"
        f" {'it' if k == 1 else 'them'} so."
        if k
        else "Every record is decided."
    )
    none = [c.id for c in s.claims if s.s.untested(c)]
    if none:
        which = listed(none) if len(none) <= LISTED else counted(len(none), "claim")
        one = len(none) == 1
        out += f" {which} {'was' if one else 'were'} not tested: no check settles"
        out += f" {'it' if one else 'them'}."
    return out


def _claims(s: Standing, claims: list[Claim], records: bool = False) -> str:
    rows = [
        f"{c.id} {c.text} {s.ask(c) if records else ''} {s.s.label(c)}" for c in claims[:LISTED]
    ]
    more = len(claims) - LISTED
    return " ".join(rows) + (f" {more} more. See all on Claims" if more > 0 else "")


def _save(r: PageReader, box: Node, s: Standing) -> str:
    """Step 9. The file is named after the case and the day it would be saved, which is not a
    record of the case: it cannot lie before the audit."""
    slug = re.sub(r"[^a-z0-9]+", "-", r.facts.case.lower()).strip("-")[:60].strip("-") or "case"
    m = re.search(rf" mabillon-report-{re.escape(slug)}-(\d{{4}}-\d\d-\d\d)\.html\. ", r.said(box))
    start = utc(r.words.run[1])
    ok = m is not None and start is not None and m[1] >= f"{start.astimezone():%Y-%m-%d}"
    now = (
        "Answer and run the audit again first. A copy saved now "
        + (
            "prints verdicts that are out of date, and says so."
            if any(s.s.overtaken(c) for c in s.judged)
            else "lists what is not answered in its Limitations."
        )
        if s.zones
        else "Save a copy any time. It shows the case as it stands now."
    )
    return (
        f"9 Save the report {now} The saved file"
        " is not encrypted, even when the case is. It holds quoted messages, names and phone"
        " numbers. Save the report One file that opens in any browser. Your browser saves it, in"
        " its Downloads folder unless you chose another, as"
        f" mabillon-report-{slug}-{m[1] if ok else '(the day it is saved)'}.html. Mabillon sends it"
        " to no one. To print it or make a PDF: open the saved file in your browser, then press"
        " Cmd+P on a Mac or Ctrl+P on Windows."
    )


# ---------------------------------------------------------------- what the report says


def _says(r: PageReader, n: Node, s: Standing) -> None:
    """Each verdict's name with its count and what it rests on, and who the report says made it."""
    head = f"What it says now {counted(len(s.claims), 'claim')} {_prepared(r, n)}"
    kids = stack(r, n, [("div.k-gh", head), ("ul.rep-tally", None)])
    if len(kids) == 2:
        rows = [
            f"{len(cs)} {name} {_before(_rests(s, name, cs), _behind(s, cs))}"
            for name, cs in s.named()
        ]
        stack(r, kids[1], [("li", x) for x in rows])


def _prepared(r: PageReader, n: Node) -> str:
    """Who the report says prepared it: the name in the settings, which the case does not hold.
    Then who made the decisions on records, which it does."""
    by = Counter(
        x[1]
        for it in r.words.items.values()
        for k, x in enumerate(it.reviews)
        if k not in it.asked  # an audit wrote that one, whoever it names
    )
    m = re.search(
        r" Prepared by (.+?)(?:\. No record |, who also made |\. The |\. Of the )", r.said(n)
    )
    me = m[1] if m else "(a name)"
    total = sum(by.values())
    if not total:
        return f"Prepared by {me}. No record has been decided yet."
    all_, own = f"the {counted(total, 'decision')} on records", by.pop(f"expert:{me}", 0)
    others = sorted(
        ((k, who.split(":", 1)[-1]) for who, k in by.items()), key=lambda x: (-x[0], x[1])
    )
    if own and not others:
        return f"Prepared by {me}, who also made {all_}."
    if own:
        said = [f"{own:,} {'is' if own == 1 else 'are'} by {me}"]
        said += [f"{k:,} by {who}" for k, who in others]
        return f"Prepared by {me}. Of {all_}, {listed(said)}."
    if len(others) == 1:
        be = "is" if total == 1 else "are"
        return f"Prepared by {me}. T{all_[1:]} {be} by {others[0][1]}."
    each = ", ".join(f"{who} {k:,}" for k, who in others)
    return f"Prepared by {me}. T{all_[1:]} are by others: {each}."


def _before(said: str, then: str) -> str:
    """What a group rests on ends in a full stop only where another sentence follows."""
    return f"{said.removesuffix('.')}. {then}" if said and then else said or then


def _behind(s: Standing, claims: list[Claim]) -> str:
    """Those whose verdict was reached before what was decided on the parts of the claim. A
    decision on a record that no verdict has read yet stays unread here."""
    late = [c.id for c in claims if s.s.parts_unread(c)]
    if not late:
        return ""
    which = listed(late) if len(late) <= LISTED else f"{len(late)} of these"
    one = len(late) == 1
    return (
        f"{which} {'is' if one else 'are'} not current: the last update did not read what was"
        f" decided on {'its' if one else 'their'} parts."
    )


def _rests(s: Standing, name: str, claims: list[Claim]) -> str:
    if name == "Contradicted":
        # how many rest on each thing that goes against one, or on several together
        rests = Counter(tuple(s.grounds(c)) for c in claims)
        named = {x for by in rests for x in by}
        out = []
        for by, k in sorted(
            rests.items(), key=lambda x: (len(x[0]), [GROUNDS.index(w) for w in x[0]])
        ):
            both = len(by) == len(named) == 2 and all((x,) in rests for x in by)
            out += [f"{k} by {'both' if both else listed(list(by))}"] if by else []
        return ", ".join(out)
    if name.endswith("(expert override)"):
        return "An expert set this verdict, with a reason"
    if name == EXPERT:
        one = "it" if len(claims) == 1 else "each one"
        return (
            f"An expert accepted the records behind {one}"
            if s.step == SAVE
            else "An expert accepted the records. You confirm the verdict itself in step 8."
        )
    if name == SUPPORT:
        held = {x.record for c in claims for x in s.open(c) if x.stance == "supports"}
        return f"Counts as Unproven until an expert accepts its record{'s' * (len(held) != 1)}"
    return {
        CONFIRM: "Counts as Unproven until an expert confirms what contradicts it",
        UNTESTED: f"No check settles {'it' if len(claims) == 1 else 'them'}",
        "Unproven": UNPROVEN,
        CHECKED: "Every key part passed Mabillon's code checks. No AI label and no reviewer was"
        " used.",
        "Not audited": "Not in the last audit: no verdict yet",
    }.get(name, "(a verdict this tracer has no words for)")


# ---------------------------------------------------------------- the limits it prints


def _limits(r: PageReader, n: Node, s: Standing) -> None:
    head = "Limits it prints The main ones. The report prints every limit in full."
    kids = stack(r, n, [("div.k-gh", head), ("ul.rep-limits", None)])
    if len(kids) == 2:
        stack(r, kids[1], [("li", x) for x in _each_limit(s)])


def _names(names: list[str]) -> str:
    return listed(names) if len(names) <= 2 else f"{len(names)} phone files"


def _each_limit(s: Standing) -> list[str]:
    r, of = s.r, len(s.phones)
    out = []
    if s.untested:
        come = "comes" if s.untested == 1 else "come"
        out.append(
            f"{files_said(s.untested, of)} {come} from an untested export format. Check results"
            " against the source tool."
        )
    held = [
        (r.facts.file(sid), p, r.zones.to_set(sid)) for sid, p in sorted(r.words.coverage.items())
    ]
    if new := [name for name, p, _ in held if p.get("format_support") == "unverified"]:
        out.append(
            f"The part of Mabillon that read {_names(new)} is not yet verified. Compare each record"
            " the report cites from there with the source tool."
        )
    if short := [name for name, p, zone in held if lines(p, zone=zone)]:
        out.append(
            f"Mabillon did not read all of {_names(short)}. The report lists what it did not read."
        )
    why = []
    if k := s.curated:
        be, it, they = ("is a curated report", "it", "it") if k == 1 else (
            "are curated reports", "them", "they"
        )  # fmt: skip
        which = files_said(k, of)
        why.append(f"{which} {be}: whoever made {it} chose which records went in, so {they}")
    if k := s.unknown:
        which = files_said(k, of)
        hold, they = ("holds", "it") if k == 1 else ("hold", "they")
        which = which[:1].lower() + which[1:]
        why.append(f"Mabillon cannot tell whether {which} {hold} every record, so {they}")
    for i, x in enumerate(why):
        ask = "" if i else f" {ASK}"
        out.append(f"{x} cannot show that something is absent.{ask}")
    users = [
        (r.facts.people[x["person_id"]], r.facts.phones[x["subject_id"]].label)
        for x in sorted(r.words.stipulations, key=lambda x: x["subject_id"])
        if x["status"] == "confirmed" and x["subject_id"] in r.facts.phones
    ]
    out.append(
        f"Who used {'the phone' if len(users) == 1 == of else 'each phone'} is a stipulation, not a"
        f" finding: {' '.join(f'{a}, {b}.' for a, b in users)}"
        if users
        else "Nobody has said who used each phone, so a finding that names a person does not"
        " establish who used it."
    )
    if k := sum(x["status"] == "confirmed" for x in r.words.links):
        out.append(
            f"Who uses {'an account' if k == 1 else f'{k} accounts'} is an expert's decision, not a"
            " finding. See People and accounts"
        )
    out.append("A search that finds nothing does not show that something did not happen.")
    return out


# ---------------------------------------------------------------- where the links go


def _links(r: PageReader, n: Node, s: Standing) -> None:
    end = "" if s.step == REVIEW else "#verdict"
    first = "Review the next claim" if s.step == REVIEW else "Confirm the next verdict"
    claims = s.waiting or ([] if s.zones else s.unsigned)
    want = [("Read the report", "/report/read"), (first, f"/claim?id={s.next.id}{end}")]
    if s.zones:
        end, want[1] = "", (s.go, "/#zone-question")
    want.append(("A copy saved now", "#save"))
    want += [(c.id, f"/claim?id={c.id}{end}") for c in claims[:LISTED]]
    want += [("See all on Claims", "/claims")] if len(claims) > LISTED else []
    want.append(("Save the report", "/report?download=1"))
    want += [(ASK, "/request-letter")] if s.curated or s.unknown else []
    if any(x["status"] == "confirmed" for x in r.words.links):
        want.append(("See People and accounts", "/identities"))
    want.append(("Change it on Examiner activity", "/activity"))
    want += [("Timeline", "/timeline"), ("Gaps in the records", "/gaps")]
    want += [("Exhibits", "/exhibits"), ("Quoted messages", "/selection"), ("Audit log", "/log")]
    goes(r, n.find("a"), want, n)
