"""Every fixed sentence, label and button a page may show that is not a field of a record, the
document's words or stored words, with what each slot must hold.

Part of the citation tracer (read_words.py uses it); imports nothing from core/ or ui/. The
sentences were read off the pages and checked by hand against what they claim: a sentence that
is not here word for word fails the run, so a word dropped from one ("not found" as "found") is
found, and so is a new sentence nobody has read. {name} is a slot; SLOTS says what each must
be. A slot written {n#} is a count: check_counts.py and check_totals.py work every count out
again from the case and fail the run on a count they do not read.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator

from eval.fidelity.page_tree import Node, pattern
from eval.fidelity.read_leads import summary_holds
from eval.fidelity.read_selection import COVERAGE
from eval.fidelity.read_timeline import AS_WRITTEN, summary
from eval.fidelity.read_words import PageReader, Step, steps

Check = Callable[[PageReader, Node, str], bool]


def _claim(r: PageReader, n: Node, v: str) -> bool:
    return v in r.words.claims


def _here(r: PageReader, n: Node, v: str) -> bool:
    return r.claim is not None and v == r.claim.id


def _linked_claim(r: PageReader, n: Node, v: str) -> bool:
    """The claim a link names is the one it opens."""
    a = n if n.tag == "a" else n.one("a")
    return v in r.words.claims and (a is None or r.opens(a) == [v])


def _beside(step: int) -> Check:
    def check(r: PageReader, n: Node, v: str) -> bool:
        order = r.words.order
        i = order.index(r.claim.id) + step if r.claim and r.claim.id in order else -1
        return 0 <= i < len(order) and order[i] == v

    return check


def _file(r: PageReader, n: Node, v: str) -> bool:
    return any(s.file == v for s in r.facts.sources.values())


def _assumption(r: PageReader, n: Node, v: str) -> bool:
    return r.claim is not None and r.assumption_said(r.claim, v) is not None


def _run(r: PageReader, n: Node, v: str) -> bool:
    return r.words.run is not None and v == r.words.run[0]


def _rules(r: PageReader, n: Node, v: str) -> bool:
    return r.words.run is not None and v == r.words.run[4]


def _zone(r: PageReader, n: Node, v: str) -> bool:
    return v in set(r.facts.zone_names.values())


def _leads(r: PageReader, n: Node, v: str) -> bool:
    """The fold's label names the leads inside it, in order."""
    box = n.up("details") if n.tag != "details" else n
    return box is not None and v == "; ".join(
        r.said(x) for a in box.find("div", "alt") for x in a.find("h3")
    )


def _expert(r: PageReader, n: Node, v: str) -> bool:
    return v in r.facts.experts


SLOTS: dict[str, Check] = {
    "claim": _claim,
    "here": _here,
    "opens": _linked_claim,
    "previous": _beside(-1),
    "next": _beside(1),
    "file": _file,
    "part": _assumption,
    "run": _run,
    "rules": _rules,
    "zone": _zone,
    "expert": _expert,
    "case": lambda r, n, v: v == r.facts.case,
}

Checks = Callable[[re.Match[str]], Iterator[tuple[Check, str]]]
SENTENCES: list[tuple[frozenset[str], list[Step], re.Pattern[str], Checks]] = []
WRITTEN: list[str] = []  # each sentence as written below, in the same order


def _checks(pat: re.Pattern[str], counts: frozenset[str]) -> Checks:
    of = {g: SLOTS[re.sub(r"\d+$", "", g)] for g in pat.groupindex if g not in counts}

    def checks(m: re.Match[str]) -> Iterator[tuple[Check, str]]:
        return ((c, m[g]) for g, c in of.items() if m[g] is not None)

    return checks


def say(kinds: str, *written: str, at: str = "") -> None:
    """Sentences these kinds of page may show ("" for every kind); at: only in this element."""
    for w in written:
        pat = pattern(w)
        counts = frozenset(re.findall(r"\{(\w+)#\}", w))
        SENTENCES.append(
            (frozenset(kinds.split()), steps(at) if at else [], pat, _checks(pat, counts))
        )
        WRITTEN.append(w)


# ---------------------------------------------------------------- every screen page

say(
    "",
    "Mabillon",
    "{case}",
    "⟦Case⟧ClaimsReportSet up and run",
    "More(Claims|Case|Report|Timeline|Gaps|Selection|Identities)?",
    "CaseClaimsReportRequest letterIdentitiesExhibitsSelectionTimelineGapsSet up and runAudit"
    " logActivityAll cases",
    "⟦Every model step runs on this computer⟧On this computer",
    "⟦Your name goes with every decision⟧",
    "⟦Every model step runs on this computer⟧On this computer⟦Your name goes with every"
    " decision⟧{expert}Help",
    "{expert}",
    "Help",
)

# ---------------------------------------------------------------- the claim page

say(
    "claim",
    "{here} · Mabillon",
    "⟦Claims, one at a time⟧All claims",
    "⟦Claims, one at a time⟧",
    "All claims",
    "⟦Previous: {previous1}⟧⟦Previous claim, {previous2}⟧",
    "⟦Next: {next1}⟧⟦Next claim, {next2}⟧",
    "{here} of {n#}",
    "Next needing you: {opens}",
    "⟦Verdict⟧",
    "Verdict",
    "Why",
    "Why \\({n#}\\)",
    "What has to be true",
    "Item {n#}",
    "⟦Evidence⟧",
    "Evidence",
    "⟦Show item {n#} of {m#}⟧",
    "⟦Item {n#} of {m#}⟧",
    "⟦Next item⟧Next item",
    "⟦Previous item⟧Previous item",
    "Next item",
    "{n#} of {m#}",
    "More of this conversation",
    "Open this item on its own page",
    "Judged for",
    "Flag this label",
    "It should be",
    "⟦Note \\(optional\\)⟧",
    "Save flag",
    "⟦Reason⟧",
    "⟦accepted⟧Accept",
    "⟦accepted⟧Confirm contradiction",
    "⟦dismissed⟧Dismiss",
    "More about this claim",
)
SLOTS.update(
    place=lambda r, n, v: r.claim is not None and v == r.place_of(r.claim.paragraph),
    wording=lambda r, n, v: (
        r.claim is not None
        and v == r.claim.status + (" (model-proposed)" if r.claim.proposed else " by the expert")
    ),
    leapp=lambda r, n, v: v in ("ALEAPP", "iLEAPP"),
    verdict=lambda r, n, v: v.lower() in ("supported", "contradicted", "unproven"),
    stance=lambda r, n, v: v.lower() in ("supports", "contradicts", "complicates", "irrelevant"),
    label=lambda r, n, v: (
        r.claim is not None and v in {str(x) for x in r.paragraph_names(r.claim.paragraph)}
    ),
    times=lambda r, n, v: v in r.time_notes(),
    leads=_leads,
    others=lambda r, n, v: summary_holds(r, n, v),
    notice=lambda r, n, v: v in r.notices(),
    holding=lambda r, n, v: v in r.holdings(),
)


say(
    "claim report",
    "Other explanations the records raise, found by code with no model. Each is a lead for you to"
    " weigh, with the records that fit it. They are not findings and never change a verdict.",
    "Someone else may be behind the account",
    "Someone else may have written it",
    "The stated time may come from another clock",
    "The day boundary depends on the time zone",
    "The conversation may have gone on another app",
    "The whole app is quiet, not one conversation",
    "Searched every conversation of the app the claim names on each phone that holds the app,"
    " inside the claim's window, and counted the phone's other records then.",
    "The report may not hold every record",
    "The words may mean something else here",
    "The time the document states fits these records only when they are read on the clock the"
    " report printed, or in UTC, instead of on the phone's own clock.",
    "A count, a silence or an event read from these sources rests on what they hold, and they may"
    " not hold everything the phone did.",
    "The same words appear in {n#} other message\\(s\\) of the conversation. How they are used"
    " there may point to another meaning; nearest in time first.",
    "Searched the records each time statement names \\(by its quoted words, or the call's parties"
    " and length\\) and read each on the phone's own clock, the report's printed clock and UTC.",
    "Searched messages \\(and calls, for a statement of no contact\\) between the parties the"
    " claim names, on the apps it names, and compared the stated dates in the stated zone with the"
    " same dates in UTC.",
    "Searched messages and calls between the parties the claim names, inside its window, on every"
    " app it does not name.",
    "Read each source's recorded coverage and extraction type.",
    "Searched every message in the conversation that holds the quoted words, for the longer words"
    " of the quote \\(four letters or more, common words left out\\).",
    "Showing {n#} of {m#}.",
    at="div.alts",
)
say(
    "claim report",
    "{others}",
    at="div.alt>p",
)

say(
    "claim",
    "Confirm or override the verdict",
    "A confirmation or override applies to this run's verdict. After re-running the verdicts,"
    " confirm again. Supported needs supporting evidence you accepted on this claim, which the"
    " verdict then cites.",
    "Confirm this verdict",
    "Your own verdict",
    "⟦supported⟧Supported⟦contradicted⟧Contradicted⟦unproven⟧Unproven",
    "⟦Why \\(required; the report prints it as an expert override\\)⟧",
    "Override the verdict",
    "Paragraph as printed \\({place}\\)",
    "Flag this verdict, or a record Mabillon missed",
    "Flag this verdict",
    "Flag a record Mabillon missed",
    "⟦Where it is, for example the file and row \\(optional\\)⟧",
    "Technical details: rules applied, run, claim id",
    "Rule version {rules}, run {run}.",
    "Claim id {here}",
    "Edit this claim \\(wording {wording}\\)",
    "⟦accepted⟧Accept as written",
    "⟦removed⟧Remove this claim",
    "Change the wording",
    "Save new wording",
    "⟦not_sure⟧Not sure⟦{verdict1}⟧{verdict2}⟦{verdict3}⟧{verdict4}",
    "⟦not_sure⟧Not sure⟦{stance1}⟧{stance2}⟦{stance3}⟧{stance4}⟦{stance5}⟧{stance6}",
    "Not tested: Mabillon could not set up what to check for this claim, so no record was"
    " searched and the claim stays unproven.",
    "Why code could not set it up",
    "Sources in this case",
    "{holding}",
    "Rules' working",
    "Assumptions",
    "Checks",
    "Limit: untested export format",
    "{n#} of {m#} files come from an untested export format",
    "No evidence item to decide.",
    "No relevant evidence items.",
    "Selection audit",
    # the second wording is #364's
    "Native Messages holds iMessages and SMS together. (Its records do not say which kind a message"
    " is, so a record from Native Messages|Unless a record's own line says which service it was"
    " stored as, it) may be either, whatever word the claim uses.",
    "Who is behind an account The identity link the claim states is not established.",
    "Time The time the claim states is not established.",
    "Event or role The event or role the claim states is not established.",
    "Meaning of words What the words mean, as the claim reads them, is not established.",
    "Search coverage What the claim states about the records is not established by the searches;"
    " the searches and each source's coverage are listed with the claim.",
    "Records the failed check cites \\({n#}\\)",
    "Exported values for (this record|these {n#} records) \\(UTC, as printed, record id\\)",
    "A check on the phone records failed on a core part of this claim, so the verdict rules"
    " contradict it whatever the evidence says. The records that check cites, below, are the"
    " evidence; the model was not asked to label any.",
    "The count of the phone's records does not match the number the claim states, so the verdict"
    " rules contradict it. These are the records that were counted. The items to review do not show"
    " them all.",
    "Add the name on Identities; the next audit can then test the claim.",
    "{n#} retrieved records were labeled irrelevant",
    "Mabillon found {n#} record(s|) it reads as support. Check each one: accept the ones you"
    " agree with and dismiss the rest.",
    "Selection audit: ¶{label} quotes {n#} messages? from {m#} exchanges?; ({k#} other messages? in"
    " (that exchange|those exchanges) (is|are) not quoted|every message in (that exchange|those"
    " exchanges) is quoted) (anywhere )?in the document. See them in context. This does not change"
    " the verdict.",
    "Tier: observed, for every record. {times}",
    "{times}",
    "{notice}",
    "and {n#} more, listed under Rules' working",
    "How each part is shown \\({n#}\\)",
    "Other explanations to check \\({n#}\\): {leads}",
)


# ---------------------------------------------------------------- an evidence item's page

say(
    "evidence",
    "Evidence · Mabillon",
    "Evidence item",
    "Context",
    "Review history",
    "Not reviewed yet.",
    "Acknowledge the withheld rationale",
    "Recorded in the audit log with this item, the word and the rationale's SHA-256. Needed before"
    " you confirm or override the claim's verdict.",
    "No surrounding messages for this kind of record.",
)
say(
    "evidence claim",
    "⟦Reason⟧",
    "⟦accepted⟧Accept",
    "⟦accepted⟧Confirm contradiction",
    "⟦dismissed⟧Dismiss",
    "Flag this label",
    "It should be",
    "⟦Note \\(optional\\)⟧",
    "Save flag",
    "⟦not_sure⟧Not sure⟦{stance1}⟧{stance2}⟦{stance3}⟧{stance4}⟦{stance5}⟧{stance6}",
)

# ---------------------------------------------------------------- the Claims page

say(
    "claims",
    "Claims queue · Mabillon",
    "Find a claim by its name or wording⟦Find a claim⟧",
    "Find",
    "What the words mean Add a claim",
)

# ---------------------------------------------------------------- the Case and Identities pages

say(
    "home",
    "Case · Mabillon",
    "{case} · Mabillon",
    "{n#} of {m#} files? come from an untested export format. Check results against the source"
    " tool.",
    "Format notices for {n#} files?",
    "{notice}",
    "Case setup",
    "Change",
    "Record",
    "Record details \\(run, versions\\)",
    "Files and their SHA-256 hashes \\(chain of custody\\)",
    "Sources",
    "Change reviewer",
    "⟦Your name⟧",
)
say(
    "identities",
    "Identities · Mabillon",
    "Identities",
    "How links work",
    "Nothing is merged: a link counts in the audit's checks only after you confirm it.",
    "Look for links again",
    "Code proposes a link only where the extraction itself puts a form of the person's name on the"
    " account; no model is involved. Every report lists each confirmed link as a limitation."
    " Proposed, unresolved and rejected links stay unknown. A proposed or unresolved link only"
    " widens what the audit searches for that person. Adding a name ties it to nothing; Mabillon"
    " then proposes links for you to decide.",
    "Names the claims use with no person yet",
    "Add a person ⟦The name as the document prints it⟧",
    "Add person",
    "Also called in the document ⟦For example SUBJECT-1, HAL⟧",
    "Save names",
    "No account beyond this phone's own carries this name or a part of it.",
    "The owner accounts of this phone are tied to this person by the stipulation. Links below are"
    " other accounts that carry the name.",
    "Link an account yourself",
    "Account",
    "Person",
    "Why \\(one sentence, recorded with your name\\)",
    "Link and confirm",
    "Confirmed at once, and listed in the report as a limitation.",
)

# ---------------------------------------------------------------- the Selection audit


def _untagged(r: PageReader, n: Node, v: str) -> bool:
    tagged = r.facts.db.execute("SELECT COUNT(*) FROM messages WHERE bookmarked = 1").fetchone()[0]
    return v == "No message in the sources carries an examiner tag." and not tagged


def _partial(r: PageReader, n: Node, v: str) -> bool:
    """The files that are not full extractions, each with its coverage."""
    files = sorted(r.facts.sources.values(), key=lambda s: s.id)
    return v == ", ".join(
        f"{s.file} ({COVERAGE.get(s.fidelity, s.fidelity)})"
        for s in files
        if s.kind != "govdoc" and s.fidelity != "full_extraction"
    )


def _kinds(r: PageReader) -> set[str]:
    return {s.fidelity for s in r.facts.sources.values() if s.kind != "govdoc"}


def _whole(r: PageReader, n: Node, v: str) -> bool:
    return _kinds(r) == {"full_extraction"} and v == (
        "Every evidence source is recorded as a full extraction. Only messages are checked here,"
        " not calls, files or other records."
    )


def _uncurated(r: PageReader, n: Node, v: str) -> bool:
    return "curated_report" not in _kinds(r) and v == (
        "No source is marked an examiner-curated report, so nothing is compared."
    )


SLOTS.update({"pasted": lambda r, n, v: v in r.quotes.placed})
SLOTS.update({"untagged": _untagged, "partial": _partial, "whole": _whole, "uncurated": _uncurated})

say(
    "selection",
    "Selection audit · Mabillon",
    "Read more: about the paired check",
    "Curated report against a larger source",
    "Draft request for the full extraction",
    "Selection audit",
    "What the government quoted from the phones, each quote in its conversation, and the messages"
    " around it that it left out.",
    "Read more: about the selection audit",
    "What this can show: the counts cover what was supplied",
    "Key:Picked quoted by the paragraph, in the exhibit or taggedNot picked same exchange, left"
    " outGrey text outside the exchangeOn the right sent from this phone",
    "⟦On this page⟧",
    "A draft request for the full extraction is below.",
)
say(
    "selection report",
    "Code places every quote and counts every message; no model is involved. Nothing here changes a"
    " claim's verdict.",
    "The government document puts {a#} sets? of words in quotation marks, in {b#} paragraphs?."
    " {c#} (is|are) placed on a message(; {d#} not found)?((;|,) {e#} found but not placed)?((;|,)"
    " {f#} not looked up \\(names, single words, redactions\\))?.( Each quote not placed is"
    " listed with its paragraph below.)?",
    "In the {a#} exchanges? those quotes come from, {b#} messages? (is|are) not quoted anywhere in"
    " the document(, {c#} of them between two quoted messages)?.",
    "{untagged}",
    "{pasted}",
    "Exhibits",
    "{whole}",
    "{uncurated}",
    "Curated report against a larger source of the same phone",
    "Not yet checked on real Cellebrite or AXIOM exports: synthetic data only.",
    "Each record of an examiner-curated report is looked for in a larger source of the same phone:"
    " found once, found more than once, or not found. Records found more than once, and records"
    " near a report record not found, may be in the report and are never counted as left out. Code"
    " does all of it; no model ranks anything. It never changes a verdict. Not yet checked on real"
    " Cellebrite or AXIOM exports: synthetic data only.",
    "What the government picked out of the phone evidence, each piece shown in its own conversation"
    " with the messages exchanged around it that were not picked: the words the document puts in"
    " quotation marks, the messages each exhibit quotes, and the messages the examiner tagged. Code"
    " places every quote and counts every message; no model is involved. Nothing here changes a"
    " claim's verdict. It is for the expert to weigh.",
    "An exchange is a run of messages in one conversation with no pause longer than an hour. Quoted"
    " means put in quotation marks; a paragraph may still describe a message it does not quote. A"
    " quote is placed on a message only when code can tell which message it is. A message counts as"
    " not quoted when no quote of the document was found in it, so a quote too far from the"
    " message's words to be found leaves that message counted as not quoted: check the quotes"
    " listed as not found. Messages are observed, as the source recorded them. Times are the"
    " phone's local time, derived from UTC and the phone's time zone. Placements and counts are"
    " derived by code.",
    "Government document",
    "Paragraphs with no quote placed on a message",
    "Open in the conversation(Back to the list)?",
    "Not recorded as a full extraction: {partial}. A message such a source leaves out is not in the"
    " case, so it cannot be shown or counted here: the counts cover what was supplied. A draft"
    " request for the full extraction is below.",
    "{n#} more quotes? not placed (is|are) listed above, with (its paragraph|their paragraphs),"
    " which also (has|have) a placed quote.",
    "⟨note⟩ Not looked up: (a name in the case, not a quoted message|a single word, too short to"
    " place a message|no letters or digits to look up).( {n#} messages? (is|are) just these"
    " (words|characters), so (it is|they are) marked as may be quoted.)?",
    "⟨note⟩ Not found in the messages searched. This does not show that the message was never sent"
    " or received.",
    "⟨note⟩ Not found as printed. The same words with (different punctuation|other symbols or"
    " numbers) are in {n#} messages?,( and with other symbols or numbers in {m#} more messages?,)?"
    " so it is not placed and (it is|they are) marked as may be quoted.",
    "⟨note⟩ The whole quote was not found. Only the words after a colon or dash were found, in"
    " {n#} messages?, so it is not placed.( The same words with different punctuation are in {m#}"
    " more messages?.)?( The same words with other symbols or numbers are in {k#} more"
    " messages?.)?",
    "⟨note⟩ Found in {n#} messages, too many to tell which one is meant. Not placed.( The same"
    " words with different punctuation are in {m#} more messages?.)?( The same words with other"
    " symbols or numbers are in {k#} more messages?.)?",
    "⟨note⟩ Found in {n#} messages?, and the same words with (different punctuation|other symbols"
    " or numbers) in {m#} more messages?( and with other symbols or numbers in {k#} more"
    " messages?)?. Code does not decide which one is meant. Not placed.",
    "⟨note⟩ Found in {n#} messages. Code cannot confirm they are one message seen on different"
    " phones, so it does not decide which one is meant. Not placed.",
    "⟨note⟩ Found in 1 message. (Exact match: character for character|Tolerant match).",
    "⟨note⟩ Found in {n#} messages with the same text, on {m#} sources and at most 2 minutes"
    " apart, so read as copies of one message. (Exact match: character for character|Tolerant"
    " match).",
)


def _asked(r: PageReader, n: Node, v: str) -> bool:
    """The files a full extraction is asked for."""
    held = sorted(r.facts.sources.values(), key=lambda s: s.id)
    files = [s.file for s in held if s.kind != "govdoc" and s.fidelity != "full_extraction"]
    return v == ", ".join(files)


SLOTS.update(asked=_asked, all_full=lambda r, n, v: _asked(r, n, "") and v == "a full extraction")
say(
    "report",
    "Mabillon claims report",
    "Back to the case · Save this report \\(HTML\\)",
    "Request for the full extraction",
    "Every evidence source in this case is recorded as {all_full}, so no request for one is"
    " drafted.",
    "(This audit covers what the supplied reports contain|Not recorded as a full extraction):"
    " {asked}. Records an examiner left out of"
    " a curated report were not available to Mabillon, so a finding here can change once the full"
    " extraction is reviewed. Below is a draft request for the full extraction and the extraction"
    " summary, for counsel to review. It is not legal advice and Mabillon does not send it.",
    "What this can show. Not recorded as a full extraction: {partial}. A message such a source"
    " leaves out is not in the case, so it cannot be shown or counted here: the counts cover what"
    " was supplied. A draft request for the full extraction is below.",
)

# ---------------------------------------------------------------- the Timeline and the Gaps


def _settings(r: PageReader, n: Node, v: str) -> bool:
    return v == (
        f"Case settings: tolerance {r.timeline.minutes} min, shortest quiet stretch {r.hours} h"
    )


SLOTS.update(
    {
        "settings": _settings,
        "tolerance": lambda r, n, v: v == str(r.timeline.minutes),
        "hours": lambda r, n, v: v == str(r.hours),
        "timeline": lambda r, n, v: v == summary(r),
    }
)
say(
    "timeline gaps",
    "Save settings",
    "{settings}",
    "Time tolerance⟦{tolerance}⟧minShortest quiet stretch⟦{hours}⟧hours",
)
say(
    "timeline",
    "Timeline check · Mabillon",
    "Timeline",
    "Read more: about the comparisons",
    "{timeline}",
    AS_WRITTEN,
    "How Mabillon reads the dates",
    "Code reads the dates and ties a record to a statement only by the quoted words or call number"
    " in the same sentence. Times without a zone are read in the phone's own zone, never in the"
    " offset a report printed.",
    "The document statesPhone recordsResult",
    "Dates that read more than one way. Mabillon never picks a month and day order.",
)
say(
    "gaps",
    "Gaps · Mabillon",
    "Gaps",
    "Not found does not mean it did not happen. Mabillon does not say why a stretch is quiet.",
    "When a stretch is listed",
    "A stretch is listed when it lasts at least the shortest quiet stretch in the case settings"
    " \\({hours} h\\) and the series' pace would put at least 8 records in it.",
)
