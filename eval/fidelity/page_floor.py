"""What a page must say: the fixed sentences and buttons that stand on every page of its kind, and
those that stand there whenever the case gives the reason for them.

Part of the citation tracer (read_words.py uses it); imports nothing from core/ or ui/ on purpose.
page_sentences.py says what a page may say; a page that says less than it should (a caveat left
out, "Not tested" missing on a claim with nothing tested, a page cut short) passes that, and is
found here. A sentence is named by how it begins there.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

from eval.fidelity.case_words import Claim
from eval.fidelity.not_tested import NOT_SET_UP, lead
from eval.fidelity.page_sentences import WRITTEN
from eval.fidelity.page_tree import Node
from eval.fidelity.read_case import nobody_yet
from eval.fidelity.read_timeline import AS_WRITTEN
from eval.fidelity.read_words import GO, PageReader, rule

SCREEN = (
    "Mabillon",
    "{case}",
    "⟦Case⟧ClaimsReportSet up and run",
    "More(",
    "CaseClaimsReportRequest",
    "⟦Every model step runs on this computer⟧On this computer⟦",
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
    "evidence": (
        *SCREEN,
        "Evidence · Mabillon",
        "Evidence item",
        "Context",
        "Review history",
        "Not reviewed yet.",
        "⟦Reason⟧",
        "⟦accepted⟧Accept",
        "⟦dismissed⟧Dismiss",
        "Flag this label",
        "It should be",
        "⟦not_sure⟧Not sure⟦{stance1}",
        "⟦Note \\(optional",
        "Save flag",
    ),
    "claims": (
        *SCREEN,
        "Claims queue · Mabillon",
        "Find a claim by",
        "Find",
        "What the words mean",
    ),
    "home": (
        *SCREEN,
        "Case · Mabillon",
        "{notice}",
        "Case setup",
        "Change",
        "Record",
        "Record details",
        "Files and their",
        "Sources",
        "Change reviewer",
        "⟦Your name⟧",
    ),
    "identities": (
        *SCREEN,
        "Identities · Mabillon",
        "Identities",
        "How links work",
        "Nothing is merged",
        "Look for links again",
        "Code proposes a link only",
        "Add a person",
        "Add person",
        "Link an account yourself",
        "Account",
        "Person",
        "Why \\(one sentence",
        "Link and confirm",
        "Confirmed at once",
    ),
    "selection": (
        *SCREEN,
        "Selection audit · Mabillon",
        "Read more: about the paired check",
        "Draft request for the full extraction",
        "Selection audit",
        "What the government quoted",
        "Read more: about the selection audit",
        "Key:Picked",
        "⟦On this page⟧",
        "Code places every quote",
        "The government document puts",
        "In the {a#} exchanges",
        "Curated report against a larger source of",
        "Not yet checked on real",
        "Each record of an examiner-curated",
        "What the government picked out",
        "An exchange is a run",
        "Government document",
    ),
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
    "gaps": (
        *SCREEN,
        "Gaps · Mabillon",
        "Gaps",
        "Not found does not mean it did not happen.",
        "When a stretch is listed",
        "A stretch is listed when",
        "Save settings",
        "{settings}",
        "Time tolerance",
    ),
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
    waits = [x for x in c.items if x.stance != "irrelevant"]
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
    if c.checks:
        yield "Checks", 1
    if waits:
        n = len(waits)
        recs = [r.facts.recs[x.record] for x in waits if x.record in r.facts.recs]
        yield "{times}", int(bool(r.times_note(recs)))  # saved contacts alone have no time to read
        yield "⟦accepted⟧Accept", n - confirms
        yield "⟦accepted⟧Confirm contradiction", confirms
        for x in ("⟦dismissed⟧Dismiss", "⟦Reason⟧", "Flag this label", "⟦not_sure⟧Not sure⟦{st"):
            yield x, n
    elif not untested and not r.states.near(c):
        yield "No evidence item to decide.", 1
    files = _formats(r, c)
    yield "{notice}", len(files)
    odd = any(said.startswith("Untested") for said in files.values())
    yield "{n#} of {m#} files come from an untested export format", int(odd and len(files) > 1)
    if _mixed(r, c):
        yield "Native Messages holds iMessages and SMS together", 1
    if any(q.sure for q in r.quotes.quotes.get(c.paragraph, ())):
        yield "Selection audit: ¶", 1
    if fails:
        yield "Records the failed check cites", 1
        yield "Exported values for", 1
        yield "A check on the phone records failed", int(unlabeled)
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


def _selection(r: PageReader) -> Iterator[Want]:
    yield from _coverage(r, "What this can show: the counts")
    if any(not any(q.sure for q in qs) for qs in r.quotes.quotes.values() if qs):
        yield "Paragraphs with no quote placed", 1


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


def _home(r: PageReader) -> Iterator[Want]:
    yield "Change", 2  # the case's setup, and the reviewer's name
    odd = any(str(d["notice"]).startswith("Untested") for d in r.words.notices)
    yield "{n#} of {m#} files? come from an untested export format", int(odd)
    yield "Format notices for", int(bool(r.words.notices) and not odd)


def _timeline(r: PageReader) -> Iterator[Want]:
    yield "The document states", len(r.root.find("ol", "tl"))


WHEN: dict[str, Callable[[PageReader], Iterator[Want]]] = {
    "claim": _claim,
    "home": _home,
    "timeline": _timeline,
    "selection": _selection,
    "report": _report,
}


def _blocks(r: PageReader) -> Iterator[Want]:
    """The blocks the page's own rules read, by the rule that reads each: a rule that found
    nothing to read checked nothing."""
    c, v = r.claim, r.claim.verdict if r.claim is not None else None
    if r.kind == "home":
        yield from ((x, 1) for x in ("_title", "_status", "_setup", "_record", "_details"))
        yield "_sources", 1
        yield "_zone_question", int(bool(r.zones.stated))
        yield "_withheld", int(any(r.states.withheld(x) for x in r.words.items.values()))
    elif r.kind == "identities":
        yield "_counts", 1
        yield "_one", len(r.facts.people)
        yield "_all_unplaced", int(bool(nobody_yet(r)))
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
        yield "_cited_values", fails
        yield "_files", int(r.states.untested(c))
        yield "_near", int(bool(r.states.near(c)))
    elif r.kind == "evidence":
        yield "_page", 1
    elif r.kind == "timeline":
        yield from (("_counts", 1), ("_rows", 1))
    elif r.kind == "gaps":
        yield "_gaps", 1
    elif r.kind == "report":
        yield from (("_report", 1), *((x, len(r.words.order)) for x in ("_claim", "_ids")))
        phones = [s for s in r.facts.sources.values() if s.kind != "govdoc"]
        yield "_letter", int(any(s.fidelity != "full_extraction" for s in phones))


def _paragraphs(r: PageReader) -> Iterator[str]:
    """Every paragraph with a quote placed has its section, once, in order."""
    want = [f"sel-{p.id}" for p in r.quotes.paragraphs if r.quotes.exchanges[p.id]]
    there = [n.attrs.get("id", "") for n in r.root.find("section", "sel-unit")]
    if there != want:
        lost = [x for x in want if x not in there]
        yield f"the sections of {', '.join(lost)}" if lost else "the sections in order, each once"


def unsaid(r: PageReader) -> Iterator[str]:
    """What the page just read should say and does not."""
    for rule_name, n in _blocks(r):
        if r.fired[rule_name] < n:
            yield f"what the rule {rule_name} reads ({r.fired[rule_name]} of {n})"
    if r.kind in ("selection", "report"):
        yield from _paragraphs(r)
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
        " the same people were in contact outside ",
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
