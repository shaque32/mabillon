"""What a page must say: the fixed sentences and buttons that stand on every page of its kind, and
those that stand there whenever the case gives the reason for them.

Part of the citation tracer (read_words.py uses it); imports nothing from core/ or ui/ on purpose.
page_sentences.py says what a page may say; a page that says less than it should (a caveat left
out, "Not tested" missing on a claim with nothing tested, a page cut short) passes that, and is
found here. A sentence is named by how it begins there.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator

from eval.fidelity.case_words import Claim
from eval.fidelity.not_tested import NOT_SET_UP, OPENINGS, lead
from eval.fidelity.page_sentences import PILLS, WRITTEN
from eval.fidelity.page_tree import Node
from eval.fidelity.read_decided import accepted, decided
from eval.fidelity.read_timeline import AS_WRITTEN
from eval.fidelity.read_words import GO, PageReader, rule

SCREEN = (
    "Mabillon",
    "{case}",
    "⟦Case⟧ClaimsReportSet up and run",
    "More(",
    "CaseClaimsReportRequest",
)
ALWAYS: dict[str, tuple[str, ...]] = {
    "claim": (
        *SCREEN,
        "{here} · Mabillon",
        "⟦Verdict⟧",
        "Verdict",
        "Why",
        "⟦Evidence⟧",
        "It should be",
        "⟦Note \\(optional",
        "Save flag",
        "More about this claim",
        "Confirm or override the verdict",
        "A confirmation or override applies",
        "Confirm this verdict",
        "Your own verdict",
        "⟦supported⟧Supported",
        "⟦Why \\(required",
        "Override the verdict",
        "Paragraph as printed",
        "Flag this verdict, or",
        "Flag this verdict",
        "Flag a record",
        "⟦Where it is",
        "Technical details",
        "Rule version",
        "Claim id",
        "Edit this claim",
        "⟦accepted⟧Accept as written",
        "⟦removed⟧Remove",
        "Change the wording",
        "Save new wording",
        "⟦not_sure⟧Not sure⟦{verdict1}",
    ),
    "evidence": SCREEN,
    "claims": (
        *SCREEN,
        "Claims queue · Mabillon",
        "Find a claim by",
        "Find",
        "What the words mean",
    ),
    "home": SCREEN,
    "identities": SCREEN,
    "selection": SCREEN,
    "timeline": (
        *SCREEN,
        "Timeline check · Mabillon",
        "Timeline",
        "Read more: about the comparisons",
        "{timeline}",
        AS_WRITTEN,
        "Save settings",
        "{settings}",
        "Time tolerance",
        "How Mabillon reads the dates",
        "Code reads the dates and ties",
        "The document states",
    ),
    "front": SCREEN,
    "gaps": SCREEN,
    "report": (
        "Mabillon claims report",
        "Back to the case",
        "Request for the full extraction",
        "The government document puts",
        "In the {a#} exchanges",
        "Curated report against a larger source of",
        "Each record of an examiner-curated",
        "What the government picked out",
        "An exchange is a run",
        "Government document",
    ),
}


def _place(kind: str, start: str) -> int:
    """The sentence of this kind of page that begins so."""
    from eval.fidelity.page_sentences import SENTENCES

    found = [
        i
        for i, w in enumerate(WRITTEN)
        if w.startswith(start) and (not SENTENCES[i][0] or kind in SENTENCES[i][0])
    ]
    exact = [i for i in found if WRITTEN[i] == start]
    if not found:
        raise LookupError(f"no sentence of a {kind} page begins {start!r}")
    return (exact or found)[0]


Want = tuple[str, int]  # how a sentence begins, and how often the page says it


def _claim(r: PageReader) -> Iterator[Want]:
    c = r.claim
    if c is None:
        return
    yield from _late(r)
    waits = [x for x in c.items if x.asks]
    confirms = sum(1 for x in waits if r.verb(x) != "Accept")
    fails, untested = r.states.failed_checks(c), r.states.untested(c)
    unlabeled = bool(r.words.logged.get(c.id, {}).get("unlabeled"))
    if c.assumptions:
        yield from ((x, 1) for x in ("What has to be true", "Rules' working", "Assumptions"))
    if untested:
        told = str(r.words.logged.get(c.id, {}).get("not_tested") or NOT_SET_UP)
        yield lead(told), 1
        yield "Why it was not tested", 1
        yield "Sources in this case", 1
    edited = c.id in r.words.history.edited and bool(c.assumptions)
    yield "Other explanations are worked out from the audited claim", int(edited)
    if c.checks:
        yield "Checks", 1
    if carded := [x for x in c.items if x.bears]:
        recs = [r.facts.recs[x.record] for x in carded if x.record in r.facts.recs]
        yield "{times}", int(bool(r.times_note(recs)))  # saved contacts alone have no time to read
    if waits:
        n = len(waits)
        yield "⟦accepted⟧Accept", n - confirms
        yield "⟦accepted⟧Confirm contradiction", confirms
        for x in ("⟦dismissed⟧Dismiss", "⟦Reason⟧", "Flag this label", "⟦not_sure⟧Not sure⟦{st"):
            yield x, n
    elif not untested and not r.states.near(c) and not decided(c):
        yield "No evidence item to decide.", 1
    yield "The AI gave no usable answer", int(bool(r.unanswered(c)))
    files = _formats(r, c)
    yield "{notice}", len(files)
    odd = any(said.startswith("Untested") for said in files.values())
    yield "{n#} of {m#} files come from an untested export format", int(odd and len(files) > 1)
    if _mixed(r, c):
        yield "Native Messages holds iMessages and SMS together", 1
    if any(q.sure for q in r.quotes.quotes.get(c.paragraph, ())):
        yield "Selection audit: {quoting}", 1
    if fails:
        yield "Records the failed check cites", 1
        yield "Exported values for", 1
        kept = c.verdict is not None and c.verdict.verdict == "contradicted"
        kept = kept and not r.states.overtaken(c)
        begins = "A check on the phone records failed on a core part of this claim, so the "
        yield begins + "verdict rules", int(unlabeled and kept)
        yield begins + "audit", int(unlabeled and not kept)
        yield "The count of the phone's records does not match", int(not unlabeled)


def _records(c: Claim) -> list[str]:
    return [*(x.record for x in c.items), *(i for k in c.checks for i in k.records)]


def _formats(r: PageReader, c: Claim) -> dict[str, str]:
    """The notice the import had for each of the files the claim rests on: where its evidence
    comes from, what its checks searched, where the records they cite are."""
    on = {x.source for x in c.items} | {s for k in c.checks for s in k.sources}
    on |= {f.source for i in _records(c) if (f := r.facts.recs.get(i)) is not None}
    return {d["source_id"]: str(d["notice"]) for d in r.words.notices if d["source_id"] in on}


def _mixed(r: PageReader, c: Claim) -> bool:
    """Whether the claim names, or rests on a record of, the app that holds two kinds."""
    apps = {x for a in c.assumptions for x in a.params.get("channels") or ()}
    apps |= {f.app for i in _records(c) if (f := r.facts.recs.get(i)) and f.kind == "message"}
    return "Native Messages" in apps


def _report(r: PageReader) -> Iterator[Want]:
    yield from _coverage(r, "What this can show. Not recorded")
    if any(not any(q.sure for q in qs) for qs in r.quotes.quotes.values() if qs):
        yield "Paragraphs with no quote placed", 1


def _coverage(r: PageReader, partial: str) -> Iterator[Want]:
    phones = [s for s in r.facts.sources.values() if s.kind != "govdoc"]
    yield "{untagged}", 1
    if all(s.fidelity == "full_extraction" for s in phones):
        yield "{whole}", 1
    else:
        yield partial, 1
    if not any(s.fidelity == "curated_report" for s in phones):
        yield "{uncurated}", 1


def _timeline(r: PageReader) -> Iterator[Want]:
    yield "The document states", len(r.root.find("ol", "tl"))


def _late(r: PageReader) -> Iterator[Want]:
    """What stands over the verdicts while something they rest on has changed since."""
    changed = bool(r.words.history.changes)
    decided = bool(r.states.decisions) and not changed
    yield "Verdicts are out of date\\. {changed}", int(changed)
    yield "Go to Run the audit", int(changed)
    yield "Verdicts are out of date\\. {decisions}", int(decided)
    yield "Re-run verdicts", int(decided)


WHEN: dict[str, Callable[[PageReader], Iterator[Want]]] = {
    "claim": _claim,
    "claims": _late,
    "evidence": _late,
    "timeline": _timeline,
    "report": _report,
}


def _blocks(r: PageReader) -> Iterator[Want]:
    """The blocks the page's own rules read, by the rule that reads each: a rule that found
    nothing to read checked nothing."""
    c, v = r.claim, r.claim.verdict if r.claim is not None else None
    if r.kind == "home":
        yield "_overview", 1
        yield "_formats", int(bool(r.words.notices))
    elif r.kind == "selection":
        yield "_quoted", 1
    elif r.kind == "front":
        yield "_front", 1
    elif r.kind == "identities":
        yield "_people_page", 1
    elif r.kind == "claims":
        yield "_head", 1
        yield "_tally", 1
        yield "_you", int(bool(r.states.waiting))
    elif r.kind == "claim" and c is not None:
        fails = len(r.states.failed_checks(c))
        yield from ((x, 1) for x in ("_claim_words", "_claim_place", "_verdict", "_printed"))
        yield from ((x, 1) for x in ("_crumbs", "_verdict_card", "_all_whys"))
        yield "_all_reasons", int(v is not None)
        yield "_working", int(bool(c.assumptions)) + int(bool(c.checks))
        yield "_parts", int(bool(c.assumptions))
        yield "_viewer", 1
        yield "_decided", int(bool(decided(c)))
        yield "_cited_values", fails
        yield "_files", int(r.states.untested(c))
        yield "_near", int(bool(r.states.near(c)))
        yield "_no_answer", int(bool(r.unanswered(c)))
    elif r.kind == "evidence":
        yield "_page", 1
    elif r.kind == "timeline":
        yield from (("_counts", 1), ("_rows", 1)) if r.timeline.rows else (("_no_rows", 1),)
    elif r.kind == "gaps":
        yield "_gaps", 1
    elif r.kind == "report":
        yield from (("_report", 1), *((x, len(r.words.order)) for x in ("_claim", "_ids")))
        phones = [s for s in r.facts.sources.values() if s.kind != "govdoc"]
        yield "_letter", int(any(s.fidelity != "full_extraction" for s in phones))


def _paragraphs(r: PageReader) -> Iterator[str]:
    """Every paragraph with a quote placed has its section, once, in order."""
    want = [f"sel-{p.id}" for p in r.quotes.paragraphs if r.quotes.exchanges[p.id]]
    want += [f"sel-{i}" for i in r.quotes.exhibits]
    there = [n.attrs.get("id", "") for n in r.root.find("section", "sel-unit")]
    if there != want:
        lost = [x for x in want if x not in there]
        yield f"the sections of {', '.join(lost)}" if lost else "the sections in order, each once"


def _placed(r: PageReader) -> Iterator[str]:
    """Every exhibit has its line in the Selection audit's opening list, once."""
    said = Counter(r.said(n) for n in r.root.find("li"))
    for line, n in Counter(r.quotes.placed).items():
        if said[line] != n:
            yield f"{line} ({said[line]} of {n})"


# said as often as the claim has items to decide, and so many times more by the claim's own forms
EACH_ITEM = {
    "⟦Show item": 0,
    "⟦Item {n#}": 0,
    "Next item": 0,
    "⟦Next item⟧": 0,
    "⟦Previous item⟧": 0,
    "{n#} of {m#}": 0,
    "More of this conversation": 0,
    "Open this item on its own page": 0,
    "Judged for": 0,
    "Flag this label": 0,
    "⟦Reason⟧": 0,
    "⟦accepted⟧Accept": 0,
    "⟦accepted⟧Confirm contradiction": 0,
    "⟦dismissed⟧Dismiss": 0,
    "⟦not_sure⟧Not sure⟦{st": 0,
    "It should be": 1,
    "Save flag": 2,
    "⟦Note \\(optional": 3,
}
CARD = (
    "⟦Show item", "⟦Item {n#}", "Next item", "⟦Next item⟧", "⟦Previous item⟧", "{n#} of {m#}",
    "More of this conversation", "Open this item on its own page", "Judged for",
)  # fmt: skip
# what is true of some claims only: said where `_claim` asks for it, and nowhere else
ONLY_THEN = (
    "What has to be true",
    "Rules' working",
    "Assumptions",
    "Checks",
    "Why it was not tested",
    "Sources in this case",
    "No evidence item to decide.",
    "{times}",
    "{notice}",
    "{n#} of {m#} files come from",
    "Native Messages holds iMessages and SMS together",
    "Selection audit: {quoting}",
    "Records the failed check cites",
    "Exported values for",
    "A check on the phone records failed",
    "The count of the phone's records does not match",
)
MANY = ("⟨note⟩", "{pasted}", "The document states")  # one for each quote, or each time


def _pill(r: PageReader) -> Iterator[str]:
    """What the page says of where the case's model runs. "On this computer" is untrue once a
    question of the case was sent out, whatever the next step would do (a computer with no key)."""
    log = r.words.history
    right = [x for x, ok in zip(PILLS, (not log.sent, log.allowed, log.sent), strict=True) if ok]
    said = [x for x in PILLS if any(r.heard[i] for i, w in enumerate(WRITTEN) if w.startswith(x))]
    if len(said) != 1 or said[0] not in right:
        yield f"{' and '.join(said) or 'nothing'}, where it should be {' or '.join(right)}"


def oversaid(r: PageReader) -> Iterator[str]:
    """What the page says more often than it should: a fixed sentence stands once, in its place, and
    one that is true of some claims stands on those alone."""
    from eval.fidelity.page_sentences import SENTENCES

    c = r.claim if r.kind == "claim" else None
    most: dict[int, int] = {}
    if c is not None:
        n = sum(x.asks for x in c.items)
        untested = r.states.untested(c)
        most = {_place("claim", x): n + more for x, more in EACH_ITEM.items()}
        done = len(accepted(c))  # each has a card to read, with nothing to press
        for x in CARD:
            most[_place("claim", x)] += done
        told = str(r.words.logged.get(c.id, {}).get("not_tested") or NOT_SET_UP)
        for x in OPENINGS:
            most[_place("claim", lead(x))] = int(untested and lead(x) == lead(told))
        most[_place("claim", "Add the name on Identities")] = int(untested)
        most[_place("claim", "{holding}")] = len(r.facts.sources) * untested
        empty = not (n or decided(c) or untested or r.states.failed_checks(c))
        most[_place("claim", "No relevant evidence items.")] = int(empty)
        most |= dict.fromkeys((_place("claim", x) for x in ONLY_THEN), 0)
        for start, k in _claim(r):
            most[_place("claim", start)] = k
    for i, n in r.heard.items():
        many = WRITTEN[i].startswith(MANY) or (r.kind == "report" and SENTENCES[i][1])
        if n > most.get(i, n if many else 1):
            yield WRITTEN[i]


def unsaid(r: PageReader) -> Iterator[str]:
    """What the page just read should say and does not."""
    for rule_name, n in _blocks(r):
        if r.fired[rule_name] < n:
            yield f"what the rule {rule_name} reads ({r.fired[rule_name]} of {n})"
    if r.kind == "report":
        yield from _paragraphs(r)
        yield from _placed(r)
    else:
        yield from _pill(r)
    if r.kind in ("claim", "report"):
        yield from uneven(r)
    wants = [(x, 1) for x in ALWAYS.get(r.kind, ())]
    if r.kind in WHEN:
        wants += WHEN[r.kind](r)
    for start, n in wants:
        i = _place(r.kind, start)
        if r.heard[i] < n:
            yield f"{WRITTEN[i]} ({r.heard[i]} of {n})"


# ---------------------------------------------------------------- a lead's own fixed words

LEADS: dict[str, tuple[str, ...]] = {
    "other_user": ("Someone else may ", "Searched messages sent by "),
    "clock": (
        "The stated time may come from another clock",
        "The time the document states fits these records only when they are read on the clock",
        "Searched the records each time statement names",
    ),
    "day_boundary": (
        "The day boundary depends on the time zone",
        "Read in UTC instead of ",
        "Searched messages (and calls, for a statement of no contact)",
    ),
    "other_app": (
        "The conversation may have gone on another app",
        " were in contact outside ",
        "Searched messages and calls between the parties",
    ),
    "app_quiet": (
        "The whole app is quiet, not one conversation",
        " has no record in any conversation in ",
        "A silence across a whole app can come from",
        "Searched every conversation of the app",
    ),
    "curated": (
        "The report may not hold every record",
        "A count, a silence or an event read from these sources",
        "Read each source's recorded coverage",
    ),
    "same_words": (
        "The words may mean something else here",
        "The same words appear in ",
        "Searched every message in the conversation",
    ),
}


@rule("claim report", "div.alt")
def _lead_block(r: PageReader, n: Node) -> object:
    """A lead says its title, what it found and what it searched."""
    said = r.said(n)
    kind = n.attrs.get("data-kind", "")
    if kind not in LEADS:
        r.fault("unread text", n, kind, "a kind of lead this tracer reads")
    for x in LEADS.get(kind, ()):
        if x not in said:
            r.fault("missing text", n, "", x)
    rows = [r.said(x) for x in n.find("li")]
    if again := next((x for x in rows if rows.count(x) > 1), None):
        r.fault("wrong text", n, again, "each record of a lead once")
    c = r.claim_at(n)
    if c is not None:  # a report has no links
        r.leads[r.kind].setdefault(c.id, []).append(said.replace(LINK, ""))
    return GO


LINK = " · See it in its conversation"


def uneven(r: PageReader) -> Iterator[str]:
    """A lead that a claim's page gives and the report does not, or the other way round: the
    case does not store the leads, so each of the two pages is held to the other."""
    pages, report = r.leads["claim"], r.leads["report"]
    if r.kind == "claim" and not r.report_read:
        return
    for cid in [r.claim.id] if r.kind == "claim" and r.claim else list(pages):
        here, there = pages.get(cid, []), report.get(cid, [])
        if here != there:
            odd = [x for x in [*here, *there] if x not in here or x not in there]
            yield f"{cid}: the same leads in the report and on its page: {(odd or here)[0][:200]}"
