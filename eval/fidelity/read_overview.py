"""Case overview, read whole: what to do next, the results so far, the nine steps with what each
holds, what the other checks found, and the case's record with every file's hash.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

import json
import re

from eval.fidelity.case_accounts import unplaced
from eval.fidelity.case_exhibits import Pasted
from eval.fidelity.case_facts import utc
from eval.fidelity.case_standing import (
    AUDIT,
    CONFIRM_STEP,
    GROUNDS,
    REVIEW,
    SAVE,
    STEPS,
    UNPROVEN,
    Standing,
    clock,
    counted,
    day,
    goes,
    in_utc,
    listed,
    stack,
)
from eval.fidelity.case_timeline import FLAGGED
from eval.fidelity.check_counts import Stretch
from eval.fidelity.claim_state import CHECKED, EXPERT
from eval.fidelity.page_tree import Node
from eval.fidelity.read_case import COVERAGE, KINDS, words, zone_question
from eval.fidelity.read_gaps import Gaps, long
from eval.fidelity.read_words import GO, PageReader, rule

COUNTED = 25_000  # messages and calls: a larger case leaves the counting to each check's own page
MEANS = {
    "Contradicted": "The phone records contradict a key part of the claim.",
    "Unproven": UNPROVEN,
    CHECKED: "Every key part passed Mabillon's code checks. Nobody has confirmed it.",
    EXPERT: "An expert accepted the records that support the claim.",
    "Supported (expert override)": "An expert set this verdict, with a reason.",
}
DATES = (
    ("has its record at another time", "have their record at another time"),
    ("gives another order than the records", "give another order than the records"),
    ("names a weekday that is not its date's", "name a weekday that is not the date's"),
)
NOT_CLEARED = (
    "Mabillon could not finish clearing a removed file from this case on this computer. Free some"
    " disk space, close other programs and open the case again."
)
NAMES_SHOWN = 3  # names no person has yet that step 4 gives


@rule("home", "title")
def _title(r: PageReader, n: Node) -> object:
    return r.same(n, "Case · Mabillon")


@rule("home", "div#formats")
def _formats(r: PageReader, n: Node) -> object:
    """What the import said of each file's format."""
    s = Standing(r)
    notices = sorted(r.words.notices, key=lambda d: d["source_id"])
    said = [f"{d['notice']} File {r.facts.file(d['source_id'])}." for d in notices]
    head = (
        f"{s.untested} of {counted(len(s.phones), 'file')} {'comes' if s.untested == 1 else 'come'}"
        " from an untested export format. Check results against the source tool."
        if s.untested
        else f"Format notices for {counted(len(said), 'file')}"
    )
    r.each(n, n.find("p"), said)
    return r.hold(n, [("summary", head)])


def _not_cleared(r: PageReader) -> bool:
    """Whether the log has a file removed and no wipe after it."""
    done = [x[3] for x in r.words.log if x[3] in ("case.remove_file", "case.wipe_removed")]
    return done[-1:] == ["case.remove_file"]


@rule("home", "div.pg-overview")
def _overview(r: PageReader, n: Node) -> object:
    """Every part of the page in its place, and no other."""
    s = Standing(r)
    if s.next is None or r.words.run is None:
        return GO  # no audit to speak of: this reader has no words for it
    want: list[tuple[str, str | None]] = [
        ("header.k-head", _head(s)),
        *([("div.k-limit", NOT_CLEARED)] if _not_cleared(r) else []),
        ("div.ov-top", f"{_next(s)} {_results(s)}"),
    ]
    zones = [("section.zone-question", None)] * bool(r.zones.stated)
    if s.zones:
        want += zones
    if s.withheld:
        want.append(("div", _withheld(s)))
    said = _steps(s)
    want += [
        ("div.k-gh", f"The nine steps {_done(s)} done"),
        ("ol.k-steps", None),
        (
            "div.k-gh",
            "Beyond the claims Other checks of the document and the phones. They change no verdict,"
            " and the report prints them.",
        ),
        ("ul.k-list", None),
        *([] if s.zones else zones),
        ("div.k-gh", None),
        ("div.k-folds", None),
    ]
    kids = stack(r, n, want)
    if len(kids) != len(want):
        return None
    at = [kind for kind, _ in want]
    steps, beyond = (kids[at.index(kind)] for kind in ("ol.k-steps", "ul.k-list"))
    record, folds = kids[-2:]
    if zones:
        zone_question(r, kids[at.index("section.zone-question")])
    r.each(steps, steps.find("li"), [f"{mark} {name} {body}" for mark, name, body in said])
    r.each(beyond, beyond.find("li"), [f"{k} {v} ⟦Open {k}⟧" for k, v in _beyond(s)])
    r.same(record, _record(r, record))
    _folds(r, folds)
    _links(r, n, s)
    return None


# ---------------------------------------------------------------- the head and the next step


def _head(s: Standing) -> str:
    n, k = len(s.claims), len(s.waiting)
    said = (
        f"{s.zones_wait} Audited {day(s.w.history.audited)}."
        if s.zones
        else f"{k} of {counted(n, 'claim')} {'needs' if k == 1 else 'need'} you"
        f" Audited {day(s.w.history.audited)}. The verdicts are up to date."
        if k
        else f"{len(s.unsigned)} of {counted(len(s.judged), 'verdict')}"
        f" {'waits' if len(s.unsigned) == 1 else 'wait'} for you to confirm"
        f" {'it' if len(s.unsigned) == 1 else 'them'}"
        + (
            f" No claim waits for a decision. {s.settled}."
            if s.settled
            else " Every record is decided."
        )
        + " The verdicts are up to date."
        if s.unsigned
        else f"Every verdict is confirmed Audited {day(s.w.history.audited)}. The verdicts are up"
        " to date."
    )
    return f"{s.r.facts.case} Where this case stands, from the files to the saved report. {said}"


def _next(s: Standing) -> str:
    c, n = s.next, len(s.claims)
    see = f"See {'the claim' if n == 1 else f'all {n:,} claims'}"
    if s.zones:
        return (
            f"Next: step 5 of 9 Answer about {s.whose} Answer below, and make any other change you"
            " need. Then run the audit again, once: an answer counts only in an audit."
            f" {s.go} See the claims After this: review the records, confirm each verdict, save the"
            " report."
        )
    if s.step == SAVE:
        return (
            "Next: step 9 of 9 Save the report One file for the lawyer: every claim, its verdict"
            " and the records behind it, with your name and the time you confirmed each one."
            f" Go to the report {see}"
        )
    at = f"{c.text} {c.id} is next: {s.r.place_of(c.paragraph)} of the government's document."
    if s.step == REVIEW:
        ask = s.ask(c)
        return (
            f"Next: step 6 of 9 Review the records Read each record Mabillon found for a claim,"
            f" then accept it or dismiss it, with a one-sentence reason. {at}"
            f"{f' {ask}.' if ask else ''} Review the next claim {see} After this: re-run the"
            " verdicts, confirm each one, save the report."
        )
    return (
        "Next: step 8 of 9 Confirm each verdict Read each verdict and what it rests on, then"
        " confirm it or set your own. The report prints your name and the time with it."
        f" {at} {_rests(s)}. Confirm the next verdict {see} After this: save the report. You can"
        " open it as it stands."
    )


def _rests(s: Standing) -> str:
    by = s.grounds(s.next)
    return s.s.label(s.next) + (f", by {listed(by)}" if by else "")


def _against(s: Standing) -> str:
    """What the contradicted claims rest on, in words true of every one that is counted."""
    mine = [c for c in s.judged if c.verdict and c.verdict.verdict == "contradicted"]
    ruled = [c for c in mine if c.verdict and c.verdict.note is None]
    own = len(mine) - len(ruled)
    if own and not ruled:
        return "An expert set this verdict, with a reason." if own == 1 else (
            "An expert set these verdicts, each with a reason."
        )  # fmt: skip
    rests = {x for c in ruled for x in s.grounds(c)}
    out = MEANS["Contradicted"]
    if GROUNDS[1] in rests:  # it can be the claim's own date, which no phone record speaks against
        by = [x for x in GROUNDS if x in rests]
        said = f"{', '.join(by[:-1])}, or {by[-1]}," if len(by) > 1 else by[0]
        out = f"{said[0].upper()}{said[1:]} {'goes' if by[0].startswith('a ') else 'go'} against a"
        out += f" key part of {'the' if len(ruled) == 1 else 'each'} claim."
    if own:
        rest = "verdict, with a reason" if own == 1 else f"{own:,} verdicts, each with a reason"
        out += f" An expert set the other {rest}."
    return out


def _results(s: Standing) -> str:
    """Each verdict, what it means and how many; what is still open in Unproven, by name."""
    out = "Results so far What the words mean"
    for group, name in (("contradicted", "Contradicted"), ("unproven", "Unproven")):
        by = s.by_label(group)
        means = _against(s) if group == "contradicted" else MEANS[name]
        out += f" {name} {means} {sum(map(len, by.values()))}"
        out += "".join(f" {label} {len(cs)}" for label, cs in by.items() if label != name)
    kinds = dict(s.supported())
    for label, cs in kinds.items():
        out += f" {label} {MEANS.get(label, '(a verdict this tracer has no words for)')} {len(cs)}"
    if not kinds:
        out += " Supported None yet: records found as support count only once you accept them. 0"
    if none := len(s.claims) - len(s.judged):
        out += f" Not audited Not in the last audit: no verdict yet. {none}"
    if not s.unsigned:
        return out
    return (
        f"{out} These can still change: you have {s.did} {s.signed} of"
        f" {counted(len(s.judged), 'verdict')} (step 8)."
    )


def _withheld(s: Standing) -> str:
    k = len(s.withheld)
    read = sum(i in s.w.history.read for _, i in s.withheld)
    return (
        f"{k} model rationale{'' if k == 1 else 's'} withheld: each uses a word Mabillon does not"
        f" print, so the item shows a notice instead and needs expert review. {read} acknowledged"
        f" by the expert, {k - read} not yet."
        + "".join(
            f" {c.id} {i}: {'' if i in s.w.history.read else 'not yet '}acknowledged"
            for c, i in s.withheld
        )
    )


# ---------------------------------------------------------------- the nine steps


def _done(s: Standing) -> int:
    """The steps that are done. Where the AI runs is a setting, not a record of the case, so its
    mark is taken as the page has it."""
    return {AUDIT: 3, REVIEW: 4, SAVE: 7}.get(s.step, 6) + _ai_set(s.r)


def _ai_step(r: PageReader) -> Node | None:
    box = r.root.one("ol", "k-steps")
    found = box.find("li") if box is not None else []
    return found[1] if len(found) > 1 else None


def _ai_set(r: PageReader) -> bool:
    li = _ai_step(r)
    return li is not None and r.said(li).startswith("Done")


NO_KEY = (
    "Fast is chosen, but it cannot run: cloud AI is allowed for this case, but no cloud key is"
    " saved yet: paste it in Set up. Fix that, or choose on this computer."
)


def _ai(r: PageReader) -> str:
    """One of the lines the setting has."""
    li = _ai_step(r)
    said = r.said(li) if li is not None else ""
    log = r.words.history
    was = " Questions from this case were sent to Anthropic." if log.sent else ""
    here = "From now on, on this computer" if log.sent else "On this computer"
    if _ai_set(r) and said.endswith(here + was):
        return here + was
    m = re.search(r"In the cloud: Claude, by Anthropic(?: \(claude-[\w.\-]+\))?$", said)
    if _ai_set(r) and log.allowed and m:
        return m[0]
    if log.allowed and said.endswith(NO_KEY + was):
        return NO_KEY + was
    return f"Not chosen yet. Needed only to propose claims or to run the audit again.{was}"


def _steps(s: Standing) -> list[tuple[str, str, str]]:
    """Each step's mark, name and what it holds."""
    n, k = len(s.claims), len(s.waiting)
    ready = {1, 3, 4} | ({2} if _ai_set(s.r) else set())
    ready |= {AUDIT: set(), REVIEW: {5}, SAVE: {5, 6, 7, 8}}.get(s.step, {5, 6, 7})
    which = f"All {counted(n, 'claim')}" if len(s.judged) == n else (
        f"{len(s.judged)} of {counted(n, 'claim')}"
    )  # fmt: skip
    body = (
        _files(s),
        _ai(s.r),
        f"{counted(n, 'claim')} from the document",
        _phones(s),
        f"{which} audited {clock(s.w.history.audited)}"
        f"{' Something was added or changed after it' if s.overtaken else ''}"
        f"{f' {s.zones_wait}' if s.zones else ''}",
        _review(s)
        if k
        else f"No claim waits. {s.settled}"
        if s.settled
        else "Every record is decided",
        "After the new audit"
        if s.overtaken
        else "Waiting"
        if any(s.s.overtaken(c) for c in s.judged)
        else "Up to date. A new decision changes a verdict only after the next update."
        if k
        else f"Up to date since {clock(s.w.run[1])}",
        f"{s.signed} of {len(s.judged)} {s.did}",
        "One file for the lawyer. You can open it as it stands.",
    )
    return [
        ("Done" if i in ready else str(i), name, said)
        for i, (name, said) in enumerate(zip(STEPS, body, strict=True), 1)
    ]


def _files(s: Standing) -> str:
    out = []
    for doc, title in sorted(s.w.docs.items()):
        pages = len({p.page for p in s.w.paragraphs.values() if p.doc == doc})
        lead = "The" if len(s.w.docs) == 1 else "A"
        out.append(f"{lead} government's document: {title}" if lead == "The" else
                   f"A government's document: {title}")  # fmt: skip
        out[-1] += f", {counted(pages, 'page')} of text" if pages else ""
    kinds = [f.kind for f in s.r.facts.recs.values()]
    out.append(
        f"{counted(len(s.phones), 'phone report')}: {counted(kinds.count('message'), 'message')}"
        f" and {counted(kinds.count('call'), 'call')}"
    )
    if s.untested:
        some = "" if s.untested == len(s.phones) else f" in {s.untested} of {len(s.phones)}"
        out.append(f"Untested export format{some}. Check results against the source tool.")
    if limit := _coverage(s):
        out.append(f"{limit} Ask for the full extractions")
    return " ".join(out)


def _coverage(s: Standing) -> str:
    """Why the phone reports cannot show that something is absent."""
    of = len(s.phones)
    if k := s.curated:
        it = "it" if k == 1 else "they"
        which = (
            "The phone report is"
            if of == 1
            else ("Both" if of == 2 else f"All {of}") + " phone reports are"
            if k == of
            else f"{k} of {of} phone reports {'is' if k == 1 else 'are'}"
        )
        return (
            f"{which} curated: whoever made {'it' if k == 1 else 'them'} chose which records went"
            f" in, so {it} cannot show that something is absent."
        )
    if k := s.unknown:
        which = (
            "the phone report holds"
            if of == 1
            else f"{k} of {of} phone reports {'holds' if k == 1 else 'hold'}"
        )
        return (
            f"Mabillon cannot tell whether {which} every record, so {'it' if k == 1 else 'they'}"
            " cannot show that something is absent."
        )
    return ""


def _phones(s: Standing) -> str:
    """Who used each phone as the expert stipulated it, and the names nobody has yet."""
    r, out = s.r, []
    for _, p in sorted(r.facts.phones.items()):
        who = next(
            (
                f"⟦{p.id}⟧Stipulated: {x['statement'].replace(f' ({p.id})', '')}"
                for x in r.words.stipulations
                if x["subject_id"] == p.id and x["status"] == "confirmed"
            ),
            f"Nobody named yet for {p.label}",
        )
        called = f" The document calls it {', '.join(p.names)}." if p.names else ""
        out.append(who + called)
    if left := unplaced(r, shared=True):
        places = [f"{name}, in {listed(ids)}" for name, ids in left[:NAMES_SHOWN]]
        more = f" and {len(left) - NAMES_SHOWN} more" if len(left) > NAMES_SHOWN else ""
        out.append(
            f"{counted(len(left), 'name')} to place: {'; '.join(places)}{more}. Go to People and"
            " accounts"
        )
    return " ".join(out)


def _review(s: Standing) -> str:
    if s.need:
        return s.need
    if len(s.waiting) > 3:
        return f"{counted(s.decisions, 'decision')} to make, on {counted(len(s.waiting), 'claim')}"
    first = [c.id for c in s.waiting if s.open(c)]
    said = []
    if first:
        have = "has" if len(first) == 1 else "have"
        said.append(f"{listed(first)} {have} records to decide.")
    for c in s.waiting:
        if not s.open(c):
            ask = s.ask(c)
            said.append(f"{c.id}: {ask[:1].lower()}{ask[1:]}.")
    return " ".join(said)


# ---------------------------------------------------------------- what the other checks found


def _beyond(s: Standing) -> list[tuple[str, str]]:
    r = s.r
    many = sum(f.kind in ("message", "call") for f in r.facts.recs.values()) > COUNTED
    said = (
        (
            "Each date and time the document states, next to the phone records.",
            "What the document quotes, and the messages around each quote.",
            f"Stretches of {long(r.hours)} or more with no records. Not found does not mean it did"
            " not happen.",
        )
        if many
        else (_dates(r), _quoted(s), _gaps(s))
    )
    names = ("Timeline", "Quoted messages", "Gaps in the records", "Exhibits")
    return list(zip(names, (*said, _exhibits(r, many)), strict=True))


def _exhibits(r: PageReader, many: bool) -> str:
    """Up to two exhibits, in a case small enough to count them: how many of the messages each
    shows were found, and how many around them it leaves out."""
    held = r.quotes.pasted.all
    if not held:
        return "None added yet. Paste an exhibit's messages to find them in the phones."
    if many or len(held) > 2:
        return f"{len(held)} added. Open it for what each one shows and leaves out."
    return " ".join(f"{ex.label}: {_shows(r, ex)}" for ex in held)


def _shows(r: PageReader, ex: Pasted) -> str:
    q = r.quotes
    if q.pasted.due(ex):
        return "search it again, because what was found may have changed."
    if not any(p.sources for p in ex.parts):
        return "not searched yet, because the case holds no phone messages."
    looked = [x for x in q.lines[ex.id] if not x.skipped]
    if not looked:
        return "only names and times are typed in, so there is no message to find."
    found = q.pasted.messages([set(x.sure) for x in looked if x.sure])
    said = f"{found} of {counted(len(looked), 'message')} found in the phones."
    if n := q.left(ex.id)["left"]:
        said += (
            f" {counted(n, 'message')} around {'it' if found == 1 else 'them'}"
            f" {'is' if n == 1 else 'are'} not in the exhibit."
        )
    return said


def _dates(r: PageReader) -> str:
    rows = r.timeline.rows
    if not r.words.docs:
        return "No government document yet, so there are no dates to compare."
    if not rows:
        return "The document states no date or time Mabillon can read."
    each = [
        f"{k} {one if k == 1 else more}"
        for of, (one, more) in zip(FLAGGED, DATES, strict=True)
        if (k := sum(x.status == of for x in rows))
    ]
    return (
        f"The document states {counted(len(rows), 'date or time', 'dates and times')}."
        f" {listed(each) if each else 'The Timeline flags none'}."
    )


def _quoted(s: Standing) -> str:
    if not s.w.docs:
        return "No government document yet, so there are no quotes to place."
    if not s.r.quotes.paragraphs:
        return "The document quotes no message."
    if not any(x.sure for xs in s.r.quotes.quotes.values() for x in xs):
        return "No quote in the document is tied to one message."
    alone, after = s.r.quotes.no_time()
    if alone:
        return after
    after = f" {after}" if after else ""
    k = s.left_out()
    if not k:
        return f"No message found around the document's quotes is left out.{after}"
    return (
        f"{counted(k, 'message')} around the document's quotes {'is' if k == 1 else 'are'} not"
        f" quoted in it.{after}"
    )


def _gaps(s: Standing) -> str:
    listed_: list[Stretch] = Gaps(s.r).listed
    said = f"{long(s.r.hours)} or more with no records"
    if not listed_:
        return f"No stretch of {said} is listed."
    if all(g.scope == "app" and g.app != "Calls" for g in listed_):
        said += " from an app"
    kind = "curated report" if s.curated == len(s.phones) else "phone report"
    return (
        f"{len(listed_)} listed: stretches of {said}, in {counted(len(s.phones), kind)}. Not found"
        " does not mean it did not happen."
    )


# ---------------------------------------------------------------- for the record


def entries(r: PageReader, n: Node) -> int:
    """How long the audit log was when the page was drawn: the page's own number when it is one
    the log had on an opening of this page, else the length now."""
    m = re.search(r"([\d,]+) entries", r.said(n))
    k = int(m[1].replace(",", "")) if m else 0
    return k if k in r.words.entries else max(r.words.entries)


def _who(r: PageReader, n: Node) -> str:
    """The name in the settings; the case holds it only once a decision is recorded."""
    m = re.search(r"carry the name (.+?)\. Change it in Settings$", r.said(n))
    return m[1] if m else "(a name)"


def _ran(r: PageReader) -> str:
    """When the records were looked up, and when the rules last ran over them."""
    run, first = r.words.run, r.words.history.audited
    out = f"Audited {clock(first)} ({in_utc(first)})"
    if first == run[1]:
        return f"{out}, {run[6] or 'full audit'}"
    a, b = utc(first), utc(run[1])
    past = int((b - a).total_seconds()) if a and b else -1
    if 0 <= past < 3600:
        some = counted(past, "second") if past < 60 else counted(past // 60, "minute")
        return f"{out}, verdicts updated {some} later"
    return f"{out}, verdicts updated {clock(run[1])} ({in_utc(run[1])})"


def _record(r: PageReader, n: Node) -> str:
    run = r.words.run
    return (
        f"For the record {_ran(r)}."
        f" Rules {run[4]}. Audit log intact, {entries(r, n):,} entries."
        f" Decisions you record carry the name {_who(r, n)}. Change it in Settings"
    )


def _folds(r: PageReader, n: Node) -> None:
    run = r.words.run
    config = json.loads(run[5])
    build, k = config["build"], r.words.flags
    how, made = run[6] or "full audit", f"{build['release']}, commit {str(build['commit'])[:12]}"
    if first := config.get("from_run"):
        how = f"the verdict rules run again after expert review, on the audit {first}"
        was = config.get("evidence_build") or build
        if was != build:
            made += (
                f"; its evidence and labels from {was['release']}, commit {str(was['commit'])[:12]}"
            )
    facts = [
        ("Latest run", f"{run[0]}, {how}. Its claims, one by one"),
        ("Started (UTC)", run[1]),
        (
            "Versions",
            f"Mabillon {made}, rule version"
            f" {run[4]}, quote check {config.get('quote_check', '')}, contracts {run[3]}",
        ),
        ("Audit log", f"{entries(r, n)} entries, hash chain verified"),
        ("Flags", f"{k} {'label or verdict' if k == 1 else 'labels or verdicts'} marked as wrong"),
    ]
    files = "".join(_file(r, s.id) for s in sorted(r.facts.sources.values(), key=lambda s: s.id))
    count = len(r.facts.sources)
    stack(
        r,
        n,
        [
            ("details", f"Audit, versions and flags {' '.join(f'{a} {b}' for a, b in facts)}"),
            ("details", f"Files and their SHA-256 hashes (chain of custody) {count} {files}"),
        ],
    )


def _file(r: PageReader, sid: str) -> str:
    """One file: what it is, its hash, the tool that made it and when it came in."""
    s, at = r.facts.sources[sid], r.words.imported[sid]
    of = [p.label for _, p in sorted(r.facts.phones.items()) if p.source == sid]
    of = of or [p.label for x, p in r.facts.phone_of.items() if x == sid]
    what = f"{KINDS.get(s.kind, s.kind)}"
    what += (
        f", {r.words.docs[sid]}" if sid in r.words.docs else f" of {', '.join(of)}" if of else ""
    )
    if s.kind == "govdoc" and sid not in r.words.docs:
        title = r.facts.db.execute("SELECT title FROM govdocs WHERE source_id = ?", (sid,))
        what += "".join(f", {t}" for (t,) in title)
    return (
        f" {s.file} Kind {what} Coverage {COVERAGE.get(s.fidelity, s.fidelity)} Extraction"
        f" {words(s.extraction)} SHA-256 {s.sha} Made by"
        f" {f'{s.tool} {s.version}'.strip() or 'Not stated'} Imported {clock(at)} ({in_utc(at)})"
        f" File id {sid}"
    )


# ---------------------------------------------------------------- where the links go


def _links(r: PageReader, n: Node, s: Standing) -> None:
    c, all_ = s.next, len(s.claims)
    open_ = f"/claim?id={c.id}"
    see = f"See {'the claim' if all_ == 1 else f'all {all_:,} claims'}"
    first = "Review the next claim" if s.step == REVIEW else "Confirm the next verdict"
    open_ += "" if s.step == REVIEW else "#verdict"
    if s.step == SAVE:
        first, open_ = "Go to the report", "/report"
    want = [(first, open_), (see, "/claims")]
    want += [("open it as it stands", "/report/read")] if s.step == CONFIRM_STEP else []
    if s.zones:
        want = [(s.go, "#zone-question"), ("See the claims", "/claims")]
    want.append(("What the words mean", "/help#words"))
    want += [("Contradicted", "/claims#con")] if s.by_label("contradicted") else []
    want += [("Unproven", "/claims#unp")] if s.by_label("unproven") else []
    want += [(label, "/claims#sup") for label, _ in s.supported()]
    places = [
        *("/setup?open=files#files", "/setup?open=model#model", "/setup?open=claims#claims"),
        *("/setup?open=owners#owners", "/setup?open=run#run" if s.zones else "/run"),
        *("/claims", "/claims", "/claims", "/report"),
    ]
    steps = list(zip(STEPS, places, strict=True))
    if s.curated or s.unknown:
        steps.insert(1, ("Ask for the full extractions", "/request-letter"))
    if unplaced(r, shared=True):
        i = next(k for k, x in enumerate(steps) if x[0] == STEPS[3])
        steps.insert(i + 1, ("Go to People and accounts", "/identities"))
    want += steps
    pages = ("/timeline", "/selection", "/gaps", "/exhibits")
    want += [(f"⟦Open {k}⟧", to) for (k, _), to in zip(_beyond(s), pages, strict=True)]
    want += [("Audit log", "/log"), ("Change it in Settings", "/account")]
    want += [("Its claims, one by one", "/run"), (f"{entries(r, n)} entries", "/log")]
    want.append((str(r.words.flags), "/help#flags"))
    box = n.one("div", "k-note")
    skip = {id(a) for a in box.find("a")} if box is not None else set()
    goes(r, [a for a in n.find("a") if id(a) not in skip], want, n)
    if box is not None:
        due = [(k.id, f"/claim?id={k.id}#{i}") for k, i in s.withheld]
        goes(r, box.find("a"), due, box)
