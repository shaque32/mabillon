"""The cited claims report: one self-contained HTML file an expert opens offline or prints to PDF.

No scripts, no external fonts, styles or images. Everything shown is read from the case
database. Every cited span (government text, evidence quotes, record text) is wrapped in
<span class="q"> so the forbidden-word check can tell cited text from the tool's own words. A
reason or note an expert typed is wrapped in <span class="said">, which the check also leaves as
written: it is the expert's own wording, shown next to their name. A model's stance rationale
that uses a forbidden word is not printed: a notice stands in for it, naming the word in
<span class="withheld-word"> (core/review/withheld.py).

Display rules:
- The report shows pipeline.view_run(): the latest completed pipeline run (a full audit, or a
  rules-only re-decide after expert review; core/review/redecide.py), or a newer audit that has
  not finished yet. Then a banner says so, and every claim it has not finished prints as
  "Labeling incomplete" with no verdict and no evidence. Evidence review status is shown as it
  is now; if an expert decided anything after the run, a banner says to re-run the verdicts, or
  to run the full audit again once something the audit reads has changed.
- Verdict labels come from core/review/status.py, which the review screen uses too.
  "Supported (expert-confirmed)" only when the verdict's supported_basis is confirmed, which
  rules.py sets only if an expert accepted every supporting item and every part of the claim it
  cites (the invariants re-check this). Otherwise "Supported (AI-reviewed)". AI-reviewed never
  displays as confirmed. An unproven claim whose supporting evidence no expert has decided yet
  shows as "Support found: do you agree?", Mabillon's finding put to the expert; its verdict is
  unproven.
- Each evidence item shows its provenance tier from contracts.display_tier: the record's tier
  (observed, derived, inferred), or ai_reviewed / confirmed from its review status.
- Each evidence source's format notice (core/ingest/tested.py) prints in Limitations and on
  every claim that rests on the source, in the words the case screen and claim page use: "Not
  tested: ..." for any format or version outside the tested set. It never changes a verdict.
- A claim that names or rests on an app holding more than one kind of message (iOS Native
  Messages holds iMessages and SMS together; assumption_filler.WIDER_APPS) says so, on the
  claim page too, so the expert reads a record from it as either. It never changes a verdict.
- Device-ownership stipulations, the names the expert gave devices, expert-confirmed identity
  links, source coverage, what each search covered and the meaning of each verdict are printed
  as limitations in every report.
- The Selection audit section (core/report/selection.py) shows each message the document quotes,
  an exhibit quotes or the examiner tagged in its own exchange, with the messages around it that
  were not picked. It never changes a verdict.
- Each claim lists the other explanations its records raise (core/hypotheses/, rendered by
  core/report/hypotheses.py, the same fragment as the claim page), with the records that fit
  each. Found by code, shown as leads for the expert; they never change a verdict.
- The report carries source hashes, Mabillon, contract, rule, report and model versions, and an
  audit-log summary with the hash-chain result.
- Each decided claim traces its verdict ("How this verdict was reached"): per core assumption,
  each evidence item, check or stipulation the rules relied on, or, for one not covered, what
  was found and not relied on; who proposed each (a named model, code, or the expert) and the
  expert's step. A model's label shows as model proposed until an expert accepts it.
- A verdict that rests on the parts of the claim an expert decided (rule 5, rules 0.12.0) lists
  each part with its records, its searches and who decided it (parts_table).
- An assumption the testability step proposed (core/audit/testability.py, eval only) says
  "Proposed by agent, accepted by examiner" with the examiner's name, in the claim's assumption
  table and its verdict trace, read from the log's testability.accept entries.
- "What can be checked again" says the verdicts re-derive from the recorded labels and expert
  decisions, names each model whose labels they are, and says a hosted model's labels cannot be
  regenerated exactly (HOSTED). It never claims a local re-run gives identical labels.
- Each evidence row carries the evidence item's id (<tr id=...>), the same id the review screen
  gives its evidence card, so the two can be compared item by item.
- An item the challenge step stored (core/audit/challenge.py, read from its audit entries) says
  "Found by the challenge step", as its review-screen card does, and the versions table says
  whether the run ran the step.
- A stance rationale that uses a forbidden word is withheld, not printed: its row says
  "Rationale withheld", names the word and marks the item as needing expert review, and the
  "Withheld model rationales" section lists every such item (irrelevant ones too) with the
  rationale's SHA-256 and whether the expert acknowledged it. The case overview shows the same
  count (core/review/withheld.summary). Mabillon's own text is still checked whole: a forbidden
  word in it refuses the report.

Reproducible: the same case inputs, versions and expert decisions, made at the same clock
times, render byte-identical HTML (tests/test_report_consistency.py). Made at other times, the
report differs only in these fields, which the reproducibility test masks before hashing:
- a verdict's decision time ("decided <time> in <run>"),
- pipeline run ids, which are named for the run's start time ("run:20261007T000000Z"),
- the Run section's start time,
- the audit log's first and last entry times, its last hash (the hash chain covers each
  entry's time) and the When column of the expert actions,
- when each device-owner stipulation was made and each identity link confirmed (Limitations),
- the Examiner activity section's times and time on page, when the case includes it, which
  come from when pages were opened.
"""

from __future__ import annotations

import html
import json
import sqlite3
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path

from core import build, pipeline
from core.audit import (
    about_a_day,
    case_events,
    challenge,
    claim_search,
    invariants,
    near_miss,
    parts_of_claim,
    rules,
    search_card,
    testability,
    zone_hold,
)
from core.audit.assumption_filler import WIDER_APPS
from core.audit.checks._common import account_key, covered_by_name, name_only
from core.contracts import (
    AssumptionKind,
    AssumptionParams,
    CheckOutcome,
    ClaimPart,
    EvidenceItem,
    Fidelity,
    PartAction,
    PartFinding,
    PartSearch,
    ProvenanceTier,
    ReviewerKind,
    Stance,
    Stipulation,
    StipulationStatus,
    Verdict,
    VerdictDecision,
    display_tier,
)
from core.enrich.local_time import epoch_note, parse_utc
from core.enrich.records import TEXTS_APART, side_row
from core.hypotheses import explain
from core.identity import aliases, phone_users
from core.ingest import coverage as import_coverage
from core.ingest import forwarded, tested
from core.ingest.account_codes import decoder
from core.ingest.cellebrite_common import (
    LENGTHS_WRITTEN_KEY,
    MORE_RECEIVERS_KEY,
    NO_SIDE_KEY,
    NOT_SENT_KEY,
    SEVERAL_ON_A_SIDE_KEY,
    UNREAD,
)
from core.llm.cloud import is_cloud_sha
from core.report import hypotheses as alternatives_html
from core.report import names as case_names
from core.report import paired as paired_html
from core.report import restore as restore_html
from core.report import selection as selection_html
from core.report import timeline as timeline_html
from core.report import why
from core.report.fmt import e, q, said, typed
from core.report.record_names import Labels, RecordNames
from core.review import account_names, activity, audit_log, device_names, reworded
from core.review.redecide import refused
from core.review.status import (
    AWAITING_EXPERT,
    CONTRADICTION_FOUND,
    HOLDINGS,
    NO_ANSWER_MORE,
    SUPPORTED_AI,
    SUPPORTED_CHECKED,
    SUPPORTED_COUNSEL,
    SUPPORTED_EXPERT,
    ClaimState,
    case_holdings,
    changes_said,
    claim_states,
    no_answer_line,
    signoff,
)
from core.review.status import verdict_label as _verdict_label
from core.review.withheld import Withheld, forbidden_word
from core.review.withheld import summary as withheld_summary
from core.usable_time import UsableTimes
from core.zones import ZONE_CHANGED, given_zones, set_aside_zones

# 0.4.0 (#76): a "Quote check" row in Versions and the run line, and a call's UTC and printed
# time beside its line (the review screen shows the same line, through record_line).
# 0.5.0 (#91): the top line names the Mabillon release and git commit, the pipeline, rule and
# quote-check versions; Versions gives the build and each model's seed beside its SHA-256.
# 0.6.0 (#89): a forwarded record's warning names its original author, as a cited span, when the
# extraction names one.
# 0.7.0: Versions says whether forwarded marks are on the record or, in a case made before
# contracts 0.4.0, only in the coverage list (no original author is named there).
# 0.8.0 (rules 0.3.0): a claim whose model contradiction waits for the expert prints
# "Contradiction found, confirm to finalize", like the screen; Versions names the claim types
# whose model contradictions count without an expert, and the probe run that qualified each.
# 0.9.0: Versions names each source's importer and its version; a forwarded or quoted copy
# imported from inside another message gets its own note (core/ingest/forwarded.record_note),
# and the conversation and timeline label it as a copy.
# 0.10.0: an unproven claim the expert has not overridden says why in plain words, one line per
# kind of core assumption not covered, or a pointer to the other rule that holds it
# (core/review/status.ClaimState.explain_lines), the same lines as the screen; any verdict a later
# change made stale says "Not current".
# 0.11.0 (#104): a scoped reproducibility bundle's report says what the bundle left out, counts
# the items left out under each claim, and leaves out the sections that read the whole phone.
# 0.12.0 (#111): an Examiner activity section (page views per claim, core/review/activity.py),
# its table opt-in per case and off by default; page views are left out of the expert-actions
# table and counts.
# 0.13.0: the product is named Mabillon (formerly Baker) in the title, top line, Versions and
# every sentence that names the tool. Nothing else changed.
# 0.14.0: each decided claim traces its verdict ("How this verdict was reached": per core
# assumption, the evidence, check or stipulation relied on, who proposed it and what the expert
# did), and a "What can be checked again" section says what can and cannot be regenerated,
# naming any hosted model whose labels cannot be regenerated exactly.
# 0.15.0: for a local model file and stance prompt that passed the repeat check (REPEAT_TESTED),
# "What can be checked again" states that measured result and its limits instead of making no
# claim.
# 0.16.0: a stance rationale that uses a forbidden word no longer refuses the whole report: it is
# withheld from its row, which names the word and marks the item as needing expert review, and
# a "Withheld model rationales" section lists each one with its SHA-256 and the expert's
# acknowledgment (core/review/withheld.py). Also counts #137's change: import coverage says
# "record state" for related copies.
# 0.17.0: Limitations list each name the expert gave a device for the document ("TARGET PHONE"),
# with who gave it and when (core/review/device_names.py).
# 0.18.0: each evidence source's format notice (core/ingest/tested.py), in Limitations and on
# every claim that rests on the source: "Not tested: ..." (since 0.32.0 "Untested export
# format: ...") outside the tested set, the tested
# notice for a UFDR stating report version 7.48. The UFDR "synthetic packages only" item is gone.
# 0.19.0: a claim that names or rests on an app holding more than one kind of message (iOS
# Native Messages: iMessages and SMS together) says so, on the claim page too.
# 0.20.0: visual only, in the design of the review screen and getmabillon.com: table headings in
# sentence case and IBM Plex Sans, ids and hashes in IBM Plex Mono, claim text
# in the sans, calmer notices and verdict pills. No wording, fact or section changed.
# 0.21.0: an assumption the testability step proposed and an examiner
# accepted (core/audit/testability.py, eval only) says "Proposed by agent, accepted by examiner"
# with the examiner, in its claim's assumption table and verdict trace. A run without the step
# renders as before.
# 0.22.0 (after #159's 0.21.0): an evidence item the challenge step stored
# says "Found by the challenge step", and the versions table says whether the step ran.
# 0.23.0: the demo case's banner says the testability agent's answers, and the examiner who
# accepted one, were scripted, when the demo's audit ran the step.
# 0.25.0 (after #163's 0.23.0 and #166's 0.24.0, so the numbers never clash): the review
# screen's dashboard look: the title in IBM Plex Sans (no serif), cool grays, white cards with
# 8px corners, notices as a gray note instead of a yellow box, unproven in gray and waiting on
# the expert in navy. The expert's next steps count in the right number ("2 records", not
# "record(s)"). Claims, checks and verdict traces name people, phones and accounts as the case
# names them (Daniel Petrov, not person:dev:item1:owner), with the id in the hover title and a
# new "Names used in this report" key from each name to its id. Count operators read as words
# ("exactly 13", not "eq 13"). The Sources table shows plain labels (Cellebrite Excel export,
# Curated report, File system) instead of stored values. Stored text, rules and log unchanged.
# 0.26.0 (rules 0.4.0, #166; numbered 0.24.0 until #167's 0.25.0 merged first, so no
# report was released as 0.24.0): a claim whose failed check on an assumption the
# testability agent proposed waits for the expert says so, with the step to confirm it,
# like the screen; the key to the verdicts says such a failure counts once an expert
# confirms it.
# 0.27.0 (after #166's 0.26.0): two people or phones the case names alike keep their ids
# beside the name, and only the filler's own count wording ("holds eq 13") becomes words, so
# quoted text stays verbatim.
# 0.28.0 (validation R2/R3, #172): a message count may say which side sent the messages
# ("counting only messages X sent") or that they went each way ("with at least one message
# each way"), and the count check's lines say so ("Only messages X sent.", a side that sent
# none). Rules and stored text otherwise unchanged.
# 0.29.0: look only, from a design critique. A format notice inside Limitations reads as a plain
# list item, and on a claim as one compact line, not a boxed callout; the claim id line is left
# out when the claim's name is its id (as on the claim page); source ids wrap at spaces; the
# summary table is narrower. No wording, fact or section changed.
# 0.30.0: Limitations list each other name the expert gave a person for the document
# ("SUBJECT-1", "HAL"), with who gave it and when (core/identity/aliases.py, schema 0.6.0).
# 0.31.0: Limitations list each event the expert entered for the document ("the SEARCH"), with
# its days, the paragraph and words that define it, and who entered it and when
# (core/audit/case_events.py, schema 0.7.0).
# 0.32.0: Limitations list each name the expert gave a number or an account for the document
# ("the BURNER"), with who gave it and when, and that it names the number only, never a person
# (core/review/account_names.py).
# 0.33.0: words an assumption, check line or verdict reason quotes from a claim print as cited,
# so a claim that quotes "It's been deleted." no longer stops the report (validation run 3).
# 0.34.0: those words are cited only as whole words, and a claim's own lines cite only that
# claim's quotes (a word another claim quotes is still checked as the tool's own).
# 0.35.0: a claim's verdict sign-off reads "Verdict confirmed by <name>, <time> UTC" (or
# overridden, or kept from the earlier run), apart from "expert-confirmed" evidence; a report
# made on the screen opens with the case, the examiner and when it was made (`header`).
# 0.36.0: wording only. A source outside the tested set reads "Untested export format: ...",
# not "Not tested: ...", so it is not read as the claim-level "Unproven, not tested"; the demo
# banner's first line says the expert decisions are scripted, not made by a person.
# 0.37.0: reading order. Each claim gives its verdict's reasons in plain lines (core/report/why.py,
# as on the claim page); the rules' exact words, the rule version and run, and the verdict trace
# with its ids move to an appendix, one entry per claim, linked from the claim. Limitations open
# with what the five tiers mean and define only the labels this report uses (the sentence that
# AI review alone never makes a claim supported always stays). The Selection audit says where
# each quote not placed is listed, and the Quiet stretches strip gives each app the same pace as
# the cards.
# 0.38.0: rules 0.5.0. Two new supported labels, "Supported by the records (code checks)" and
# "Supported (reviewed by counsel)", each defined in Limitations when used, and the tier
# counsel_reviewed. Neither displays as expert-confirmed.
# 0.39.0: a not-tested claim's refusals cite the claim's own words when the filler printed them
# in single quotes, so a claim that says "deleted" no longer stops the report (14B Mac baseline).
# 0.40.0: a time zone the expert gave a phone whose extraction records none is listed as an
#   expert statement
# 0.41.0: the Timeline cites the source text it repeats: a "Differs" or "Order differs" row's
#   tied message words or call party, and the raw time a note says the report printed.
# 0.42.0: a "Why" line names the tier that follows the assumption's own quoted text, so an
#   assumption whose words quote "covered at tier derived by" no longer names the wrong backing.
# 0.43.0: cited text stays whole (fidelity validation 2026-12-15): a Timeline sentence no
#   longer ends at a full stop inside the message it quotes, a number keeps its "(" area code
#   bracket, an account's name no longer takes in the colon after its id, the handle written
#   after it ("acct:x/This Is DFIR Two"), or stops at a space inside its id; an evidence item
#   counsel reviewed shows as counsel's, not as an error.
# 0.44.0 (#300, after 0.43.0 of #299): a claim's paragraph is read whole across a page break.
#   Its heading names every page it is printed on ("pages 3 to 4") and carries the page-break
#   note when the join or the end is a layout guess, and a Timeline time names the page it is
#   printed on.
# 0.45.0 (#289, after 0.44.0 of #300): a cited message or call shows the service or call kind
#   the case stores for it, with the source's own word ("stored service sms, source wrote
#   'SMS'"; schema 0.10.0).
# 0.45.1 (#372): wording only: the lines on what an import did not read agree with their counts, and
#   "Other explanations" counts the records it lists.
# 0.45.2 (#370, after 0.45.1 of #372): the Selection audit counts what two phones each hold of one
#   exchange by the words and the time, not the words alone.
# 0.47.0 (#369; 0.46.0 is set aside for another open change): a time LEAPP holds as a bare number
#   of seconds is named beside the value ("printed 1706799845 (UTC epoch seconds)"), no longer
#   inside it.
# 0.48.0 (several pull requests merged as one):
#   #380: a claim whose section would hold one of the four words Mabillon never prints, in
#   Mabillon's own words, is named as not shown and the rest of the report is written; before,
#   it stopped the whole report. A record's name that holds one of them ("Deleted Account", as
#   Telegram names a closed one) stands only in cited spans, cells and rows; a sentence says
#   "[account name 1]", and the name is listed under the claim (core/report/record_names.py).
#   #379: a Timeline sentence no longer ends at a short month before its day ("Feb. 20") or at a
#   rank ("Det. Smith").
#   #336: a zone the expert gave a phone that its import found to have changed zone is listed in
#   Limitations as set aside and not read, with who gave it and when (core.zones.set_aside_zones);
#   the timeline says such a phone recorded more than one time zone or a change of zone, not that
#   it states none.
# 0.49.0 (rules 0.9.0, rule 1c; after 0.46.0 to 0.48.0, which land first): a near miss is listed
#   for the expert with what differs, and a claim an expert said is wrong about its own date
#   says so, and what that does not mean, right under its verdict.
# 0.50.0 (rules 0.10.0, rule 3e'): a supported claim that two sides exchanged messages says so when
#   its count of a message from each side is still open.
# 0.51.0 (rules 0.11.0, rules 2d and 3g): a claim that states a number says which counted records an
#   expert dismissed, or why the accepted ones do not make the number.
# 0.53.0 (the second merge group; 0.52.0 was never used), with what each PR changes:
#   #389: an exhibit's count of quoted messages leaves out the names and times it prints beside
#   them and says how many; where no related thread is listed, what that means; the draft request
#   (letter 1.2.0) says only what the case shows.
#   #364: the note on an app that holds iMessages and SMS together no longer says its records do
#   not say which: a record whose service is stored says so on its line.
#   A record from another day than the one an approximate date writes ("on or about March 13") says
#   so beside it.
#   Dates and order words: the timeline's chips say where the record is ("At the stated time", "Not
#   at the stated time"; before, "Matches" and "Differs"). A record outside the stated time in an
#   order or at a distance the sentence gives is "Order or distance stated"; one beside a negation
#   or words about time Mabillon does not read says so and how far it is.
# 0.54.0: beside a cited message that holds two different texts, a line says so (`item_note`), and
#   an exhibit matched in one of them says that the record holds two. Beside a cited call that names
#   several callers or callees, a line names them all (`group_call_note`).
# 0.54.1 (the claim-reading pull request, in place of #383 to #385):
#   A claim whose type the examiner set back after the audit says so, in place of "The claim text
#   changed". Reader govdoc-pdf/6: a paragraph that opens mid-sentence, or that may be the rest of
#   the numbered paragraph on the page before, says so beside its place, and so does one with a
#   raised number in a sentence, which may be a footnote's mark (govdoc.page_break_note).
# 0.54.2: a claim whose typed words do not fit it, beside a call that may hold them, says so, not
#   "no record was searched"; "no check settles" for the other untested claims' step and rule 3a.
# 0.55.0 (the phone-zone hold, signed 2026-12-25,
#   core/audit/zone_hold.py): each answer about a phone's time zone is listed in Limitations like
#   a given zone, with the signed question and answer and who gave it and when; a phone answered
#   "I don't know", or one with results that wait (or a near miss the hold dropped) and no answer
#   yet, says those results are not used, and an answer newer than the audit says the audit did
#   not use it; beside the window of a claim with a held result, the signed line while the
#   question is unanswered, or a line that says the answer given means it is not used
#   (zone_hold.zone_lines).
# 0.56.0: under an exhibit line not found, the messages holding the same words with another symbol
#   or number are shown.
# 0.58.0: a record dated outside 1990 to the import day plus two days is shown as one with no usable
#   time, with what the file prints, and is in no gap, pace, span or chart (core/usable_time.py).
# 0.59.0: beside a cited message whose file does not show it as sent (a draft, one that failed), a
#   line says what its columns say, and that no sender is stored; beside a sent MMS from a LEAPP
#   output, that it may have gone to more people than it names (`held_message_note`).
# 0.60.0: the Timeline does not compare a phone the examiner said was in another zone, and says
#   when a phone's zone is stated by its file alone, or in words Mabillon does not read; a zone
#   given to such a phone is listed in Limitations with the file's words.
# 0.60.1: the Timeline reads a time with no zone beside it in the zone the document states for all
#   its times.
# 0.61.0: an account the export shows by name only is named "(shown by name only)" and never
#   joined with another account of the same shown name.
# 0.62.0: a claim with a word no check reads is "not tested" and names the word; a time called
#   approximate and a round call length say why they stay open, and a claim whose records were
#   searched no longer says that none was.
# 0.63.0 (what is decided after an audit): once something the audit reads has changed (who used a
#   phone, a person, a name, an account, a phone's time zone, an event, a phone report added), a
#   banner names it and says to run the full audit again, and "Not current" says the same; "Re-run
#   the verdicts" stands only where that is enough. A record decided before its claim was reworded
#   reads "Not reviewed", with who decided it and what was done to the claim since. An expert's
#   override that somebody confirms stays one, with its note, and names both; a sign-off that a
#   re-run kept has the date it was made on. After "used by" in Limitations: that the expert said
#   the same person used another phone, or that another person of the case has this name.
# 0.64.0: quoted lines that are one and the same message in the phone records are said to be; an
#   exhibit's search is out of date once a file is added or replaced after it; the Timeline reads
#   several days written as one phrase and a day before its month, keeps a sentence whole at an
#   abbreviation, and compares nothing with a time the clocks showed twice or never.
# 0.65.0: the run line counts the answers that called a record irrelevant apart from the labels
#   discarded; a claim lists the records the AI gave no usable answer about; the AI reviewer is
#   no longer called local, since in a case on cloud AI it is not.
# 0.65.1: where a number nobody is tied to may be a party's too, a check's line under "at most",
#   "exactly" or "no contact" names it and says what settles it.
# 0.66.0 (the examiner's decisions on a claim's parts, rules 0.12.0): a verdict that rests on
#   parts of the claim an expert decided lists each part with its records, its searches and who
#   decided it, and says how each stands.
REPORT_VERSION = "0.66.0"

# what each provenance tier means, in the report's Limitations and on the Help page
TIER_WORDS = (
    ("observed", "Read straight from the extraction."),
    ("derived", "Worked out by code from observed records, such as a local time."),
    ("inferred", "A model's reading, such as a label on a record."),
    ("ai_reviewed", "Accepted by the AI reviewer. It never counts as confirmed."),
    (
        "counsel_reviewed",
        "Accepted by the named defense lawyer, as work product. It never counts as confirmed.",
    ),
    ("confirmed", "Accepted by a human expert."),
)


@dataclass(frozen=True)
class BundleScope:
    """What a scoped reproducibility bundle (core/bundle/export.py) left out, so the report
    rendered from its rows says so. `included`: the opt-in parts it holds (export.PARTS);
    `left_out`: rows left out, by table; `withheld_log`: the audit-log entries left out, by
    seq, each with its time, actor, action, prev_hash and hash (their payloads stay out);
    `names`: the names of left-out records that the report has to list (record_names.missing)."""

    included: tuple[str, ...]
    left_out: dict[str, int]
    withheld_log: dict[int, dict[str, str]]
    names: tuple[dict[str, str], ...] = ()

    @property
    def whole_phone(self) -> bool:
        return "records" in self.included


__all__ = [
    "AWAITING_EXPERT",
    "CONTRADICTION_FOUND",
    "SUPPORTED_AI",
    "SUPPORTED_CHECKED",
    "SUPPORTED_COUNSEL",
    "SUPPORTED_EXPERT",
    "render_report",
    "write_report",
]

STANCE_LABEL = {
    Stance.SUPPORTS: "supports",
    Stance.CONTRADICTS: "contradicts",
    Stance.COMPLICATES: "complicates",
    Stance.IRRELEVANT: "irrelevant",
}

CSS = """
:root { --fg:#1a2233; --muted:#5f6878; --bg:#f6f7f9; --card:#fff; --line:#e3e6eb;
  --line-strong:#cfd4dc; --panel:#f0f2f5; --accent:#1d3557;
  --sup:#2f5d43; --sup-bg:#e6eee8; --sup-line:#bcd0c2; --supai:#5c5a1f;
  --con:#9a3a2c; --con-bg:#f4e5e1; --con-line:#e2c0b8;
  --unp:#5f6878; --unp-bg:#f0f2f5; --unp-line:#d9dde4; --await:#1d3557; --warn:#f5ecd6;
  --sans: "IBM Plex Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica,
    Arial, sans-serif;
  --serif: "Instrument Serif", "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif;
  --mono: "IBM Plex Mono", ui-monospace, Menlo, Consolas, monospace; }
body { font: 15px/1.6 var(--sans); color: var(--fg); background: var(--bg);
  max-width: 980px; margin: 0 auto; padding: 48px 24px 88px;
  -webkit-font-smoothing: antialiased; }
::selection { background: #d9e1ec; }
a { color: var(--accent); text-underline-offset: 2px; }
h1, h2, h3 { line-height: 1.2; color: var(--fg); }
h1 { font: 600 28px/1.25 var(--sans); letter-spacing: -0.01em; margin: 8px 0 10px; }
h2 { font-size: 18px; font-weight: 600; letter-spacing: -0.005em; margin: 48px 0 12px;
  padding-bottom: 8px; border-bottom: 1px solid var(--line); }
h3 { font-size: 15px; font-weight: 600; }
.muted { color: var(--muted); }
.mono { font-family: var(--mono); font-size: 12px;
  word-break: break-all; }
.banner { background: var(--card); border: 1px solid var(--line); border-radius: 8px;
  padding: 12px 16px; margin: 16px 0; color: #3c4555; font-size: 14px;
  box-shadow: inset 3px 0 0 var(--line-strong); }
.banner strong { font-weight: 600; color: var(--fg); }
p.warn { background: var(--card); border: 1px solid var(--line); border-radius: 8px;
  padding: 10px 16px; color: #3c4555; font-size: 14px;
  box-shadow: inset 3px 0 0 var(--line-strong); }
strong.warn { color: var(--unp); }
li > .format-notice { background: none; border: 0; box-shadow: none; padding: 0; margin: 0;
  font-size: inherit; color: inherit; }
li > .format-notice strong { font-weight: 600; }
.claim .format-notice { background: none; border: 0; box-shadow: none; padding: 0;
  margin: 6px 0; font-size: 13.5px; }
.claim .format-notice strong { font-weight: 500; }
table.summary { max-width: 32rem; }
td.mono { word-break: normal; overflow-wrap: anywhere; }
table { border-collapse: separate; border-spacing: 0; width: 100%; margin: 12px 0;
  font-size: 13.5px; line-height: 1.5; background: var(--card); border: 1px solid var(--line);
  border-radius: 8px; overflow: hidden; }
th, td { border-bottom: 1px solid var(--line); padding: 11px 14px; text-align: left;
  vertical-align: top; }
tr:last-child td { border-bottom: 0; }
th { background: #f9fafb; font: 500 12.5px var(--sans); color: var(--muted); }
.claim { background: var(--card); border: 1px solid var(--line); border-radius: 8px;
  padding: 8px 24px 18px; margin: 22px 0; }
.claim > blockquote { font: 500 19px/1.45 var(--sans); letter-spacing: -0.005em;
  background: none; border-left: 2px solid var(--accent); border-radius: 0;
  padding: 2px 0 2px 18px; }
.verdict { display: inline-flex; align-items: center; gap: 6px; font: 500 13px var(--sans);
  padding: 3px 11px 3px 8px; border: 1px solid transparent; border-radius: 999px;
  background: var(--panel); color: var(--muted); white-space: nowrap; }
.verdict::before { content: "•"; display: inline-flex; align-items: center;
  justify-content: center; width: 15px; height: 15px; border: 1.5px solid currentColor;
  border-radius: 50%; font-size: 10px; font-weight: 700; line-height: 1; box-sizing: border-box; }
.v-sup { color: var(--sup); background: var(--sup-bg); }
.v-sup::before { content: "✓"; }
.v-supai { color: var(--supai); background: var(--sup-bg); border: 1px dashed var(--sup-line); }
.v-supai::before { content: "✓"; }
.v-supchk, .v-supcou { color: var(--supai); background: var(--sup-bg);
  border: 1px dashed var(--sup-line); }
.v-supchk::before, .v-supcou::before { content: "✓"; }
.v-con { color: var(--con); background: var(--con-bg); }
.v-con::before { content: "✕"; }
.v-unp { color: var(--unp); background: var(--unp-bg); }
.v-unp::before { content: "?"; }
.v-await { color: var(--await); background: #ebf0f7; border: 1px dashed var(--await); }
.v-await::before { content: "?"; }
.v-confirm { color: var(--con); background: var(--con-bg); border: 1px dashed var(--con); }
.v-confirm::before { content: "✕"; }
.verdict.v-nt { color: var(--muted); background: var(--panel); border: 1px dashed var(--muted); }
.v-nt::before { content: "–"; }
blockquote { margin: 10px 0; padding: 8px 14px; border-left: 2px solid var(--line-strong);
  background: var(--panel); border-radius: 0 8px 8px 0; }
.q { white-space: pre-wrap; }
details { margin: 8px 0; }
details summary { cursor: pointer; font-size: 13px; font-weight: 500; color: var(--accent); }
@page { margin: 16mm 14mm; }
@media print {
  :root { --fg:#000; --muted:#444; --bg:#fff; --card:#fff; --line:#999; --panel:#f2f2f2;
    --sup:#000; --supai:#000; --con:#000; --unp:#000; --await:#000; --warn:#fff;
    --sup-bg:#fff; --con-bg:#fff; --unp-bg:#fff; }
  body { max-width: none; padding: 0; font-size: 10.5pt; }
  h2 { break-after: avoid; } h3 { break-after: avoid; }
  .claim { break-inside: avoid; box-shadow: none; } tr { break-inside: avoid; }
  thead { display: table-header-group; }
  table { width: calc(100% - 2px); }
  .claim { margin-right: 2px; }
  .verdict { border: 1.5px solid #000; }
  .banner { border: 2px solid #000; color: #000; }
  .noprint { display: none; }
}
"""


def withheld_word(word: str) -> str:
    """The forbidden word a withheld rationale used, named in the notice in its place. The word
    check (invariants.WITHHELD_WORD) passes this element only around one forbidden word."""
    return f'<span class="withheld-word">{html.escape(word)}</span>'


def rationale_html(item: EvidenceItem, withheld: Withheld | None) -> str:
    """The model's rationale as the report and the screen show it, or, when it uses a forbidden
    word (core/review/withheld.py), the notice that stands in for it."""
    if withheld is None:
        return f"Model rationale (inferred): {e(forwarded.shown_rationale(item.rationale))}"
    ack = (
        f"Acknowledged by {e(withheld.acknowledged_by)} (audit log entry "
        f"{withheld.acknowledged_seq})."
        if withheld.acknowledged
        else "Not yet acknowledged by the expert."
    )
    return (
        "<strong>Rationale withheld; needs expert review.</strong> The model's rationale uses "
        f"the word {withheld_word(withheld.word)}, which Mabillon does not print, so it is not "
        "shown. Read the record and the quote yourself. The stance, the quote and its check are "
        "as stored, and no verdict rule reads a rationale. Rationale SHA-256 "
        f"<span class='mono'>{e(withheld.sha256)}</span>. {ack}"
    )


def withheld_section(states: list[ClaimState]) -> str:
    """Every withheld rationale in the report, under the claim it belongs to, irrelevant items
    included; the same count as the case overview."""
    rows = [(st, w) for st in states for w in st.withheld]
    if not rows:
        return ""
    stance = {x.id: x.stance for st in states for x in st.evidence}
    out = [
        "<h2>Withheld model rationales</h2>",
        f"<p>{e(withheld_summary([w for _st, w in rows]))} The expert acknowledges each one "
        "before confirming or overriding the claim's verdict; each acknowledgment is an audit-log "
        "entry naming the item, the word and the SHA-256 of the rationale, never its text.</p>",
        "<table><thead><tr><th>Claim</th><th>Evidence item</th><th>Stance</th><th>Word</th>"
        "<th>Rationale SHA-256</th><th>Acknowledged</th></tr></thead>",
    ]
    for st, w in rows:
        ack = (
            f"by {e(w.acknowledged_by)} (audit log entry {w.acknowledged_seq})"
            if w.acknowledged
            else "not yet"
        )
        out.append(
            f"<tr><td>{e(st.name)}</td><td class='mono'>{e(w.evidence_id)}</td>"
            f"<td>{STANCE_LABEL[stance[w.evidence_id]]}</td><td>{withheld_word(w.word)}</td>"
            f"<td class='mono'>{e(w.sha256)}</td><td>{ack}</td></tr>"
        )
    out.append("</table>")
    return "".join(out)


def verdict_label(
    decision: VerdictDecision, awaiting: bool = False, contradiction: bool = False
) -> tuple[str, str]:
    """(display text, css class). Kept here for callers of the report module."""
    return _verdict_label(decision, awaiting, contradiction)


HOSTED = (
    "Labels from a hosted model ({vendor}, {model}). They cannot be regenerated exactly; the "
    "recorded labels and rules are reproducible."
)


def labelled_by(conn: sqlite3.Connection, model_run_id: str | None) -> str:
    """Which model labeled an evidence item, in plain words: its name, cloud or local."""
    if not model_run_id:
        return "Labeled without a model"
    row = conn.execute(
        "SELECT model_name, model_sha256 FROM model_runs WHERE id = ?", (model_run_id,)
    ).fetchone()
    if row is None:
        return "Labeled by an unrecorded model run"
    where = "cloud" if is_cloud_sha(row[1]) else "local"
    return f"Labeled by {row[0]} ({where})"


def review_label(conn: sqlite3.Connection, item: EvidenceItem) -> str:
    """The latest review of an item, as HTML: the expert's reason in their own words."""
    r = conn.execute(
        "SELECT reviewer_kind, reviewer, status, reason FROM evidence_reviews"
        " WHERE evidence_id = ? ORDER BY seq DESC LIMIT 1",
        (item.id,),
    ).fetchone()
    if r is None:
        return "Not reviewed"
    kind, who, status, reason = r
    if kind == "expert":
        if status == "open" and (again := reworded.asked_again(conn, item.id)):
            return f"Not reviewed: {_not_for_these_words(again)} this item."
        what = {"accepted": "Accepted", "dismissed": "Dismissed", "open": "Reopened"}[status]
        return f"{what} by {typed(who)}: {said(reason)}"
    if kind == "counsel":
        # a lawyer's review is work product: it never reads as an expert's (the report raised
        # KeyError on it; fidelity validation 2026-12-15). `who` is "counsel:<name>", as an
        # expert's is "expert:<name>".
        # the lawyer's reason quoted as theirs, as the screen's review_words does, so it never
        # runs into Mabillon's words (Grok on #299)
        words = f": \u201c{said(reason)}\u201d" if reason and str(reason).strip() else ""
        if status == "counsel_accepted":
            return (
                f"Accepted by {typed(who)} (counsel's work product, not confirmed by an expert)"
                f"{words}"
            )
        return f"Reopened by {typed(who)}{words}"
    what = {"ai_accepted": "Accepted", "dismissed": "Dismissed"}[status]
    tail = " Not confirmed by an expert." if status == "ai_accepted" else ""
    return f"{what} by the AI reviewer: {ai_reason(reason)}{tail}"


def _not_for_these_words(again: reworded.Again) -> str:
    """Why an item's last decision no longer counts, up to the item: "the claim was reworded after
    expert:Dana accepted"."""
    who = {
        "ai": "the AI reviewer",
        "counsel": f"{typed(again.who)} (counsel's work product, not an expert)",
    }.get(again.kind, typed(again.who))
    return f"{again.since} after {who} {again.did}"


def ai_reason(reason: str) -> str:
    """The AI reviewer's reason, as HTML. It is a model's text, so, like a stance rationale, it is
    checked by itself: one with a word Mabillon never prints is not shown, also when a record holds
    that word or the model put it in quotation marks."""
    word = forbidden_word(reason or "")
    if word is None:
        return e(reason)
    return (
        f"reason not shown, since it uses the word {withheld_word(word)}, which Mabillon does "
        "not print."
    )


def signoff_html(conn: sqlite3.Connection, decision: VerdictDecision) -> str:
    """Who signed the verdict off, an override with its note, and under it who confirmed that
    override since. "" when nobody signed it."""
    signed = [f"<strong>{e(line)}</strong>" for line in signoff(conn, decision)]
    if not signed:
        return ""
    if decision.override_note:
        signed[0] += f" Note: {said(decision.override_note)}"
    return f"<p class='signoff'>{'<br>'.join(signed)}</p>"


def _latest_review(conn: sqlite3.Connection, evidence_id: str) -> tuple | None:
    return conn.execute(
        "SELECT reviewer_kind, reviewer, status, reason, decided_at_utc FROM evidence_reviews"
        " WHERE evidence_id = ? ORDER BY seq DESC LIMIT 1",
        (evidence_id,),
    ).fetchone()


def _expert_step(conn: sqlite3.Connection, x: EvidenceItem, decided_at: datetime) -> str:
    """What happened to a model's label after it was proposed, as the trace says it."""
    r = _latest_review(conn, x.id)
    if r is None:
        return "Not reviewed: model proposed, no expert has decided it"
    kind, who, status, _reason, at = r
    at = datetime.fromisoformat(at.replace("Z", "+00:00"))
    later = " (after this verdict was decided)" if at > decided_at else ""
    if kind == "expert":
        if status == "open" and (again := reworded.asked_again(conn, x.id)):
            return f"Not reviewed: {_not_for_these_words(again)} it"
        what = {
            "accepted": "Expert confirmed",
            "dismissed": "Expert dismissed",
            "open": "Expert reopened",
        }[status]
        return f"{what}: {typed(who)}{later}"
    if kind == "counsel":  # a lawyer's work product, never an expert's or the AI's decision
        if status == "counsel_accepted":
            return f"Counsel accepted: {typed(who)}; not confirmed by an expert{later}"
        return f"Counsel reopened: {typed(who)}; no expert has decided it{later}"
    if status == "ai_accepted":
        return f"AI reviewer accepted; not confirmed by an expert{later}"
    return f"AI reviewer dismissed; no expert has decided it{later}"


def _parts_of(conn: sqlite3.Connection, decision: VerdictDecision) -> list[ClaimPart]:
    """The parts of the claim a verdict cites (rule 5, rules 0.12.0), as the rules were given
    them, in the claim's order; [] for a verdict that cites none."""
    if not decision.cited_part_ids:
        return []
    given = parts_of_claim.given(conn, decision.pipeline_run_id).get(decision.claim_id, ())
    return [p for p in given if p.id in decision.cited_part_ids]


def _search_model(conn: sqlite3.Connection, decision: VerdictDecision) -> str | None:
    """The model run of the claim search whose parts a verdict re-run decided from."""
    (config,) = conn.execute(
        "SELECT config_json FROM pipeline_runs WHERE id = ?", (decision.pipeline_run_id,)
    ).fetchone()
    source = json.loads(config).get("evidence_from_run")
    row = conn.execute(
        "SELECT id FROM model_runs WHERE pipeline_run_id = ? AND purpose = ?",
        (source, claim_search.PURPOSE),
    ).fetchone()
    return row[0] if row else None


def _searched(s: PartSearch) -> str:
    asked = {"search": s.search, "filters": dict(s.filters), "total": s.found}
    return search_card.search_words(asked, q)


def _part_rests(p: ClaimPart) -> str:
    """What a part of the claim rests on: its records by id, and its searches with what they
    found."""
    on = [f"record <span class='mono'>{e(r.record_id)}</span>" for r in p.records]
    on += [_searched(s) for s in p.searches]
    return "; ".join(on) or "no record"


def _part_step(p: ClaimPart) -> str:
    """What an expert decided on a part, with their own words as theirs."""
    ruled = rules._ruling(p)[0]
    if ruled is None:
        return "No expert has decided it"
    what = {
        PartAction.ACCEPT: "Expert accepted",
        PartAction.REJECT: "Expert rejected",
    }.get(ruled.action, "Expert's own finding")
    if ruled.finding is not None:
        what += f", {ruled.finding.value}"
    why = f": {said(ruled.reason)}" if ruled.reason else ""
    return f"{e(what)}: {typed(ruled.reviewer)}{why}"


def parts_table(conn: sqlite3.Connection, decision: VerdictDecision) -> str:
    """The parts of the claim a verdict rests on (rule 5), each with its records as stored and who
    decided it. "" for a verdict that cites none."""
    rows = []
    for p in _parts_of(conn, decision):
        shown = "".join(
            f"<div>{f'<blockquote>{q(r.quote)}</blockquote>' if r.quote else ''}"
            f"{record_line(conn, r.record_id)} <span class='mono'>{e(r.record_id)}</span>, "
            f"{e(r.tier.value)}</div>"
            for r in p.records
        ) + "".join(f"<div>{_searched(s)}</div>" for s in p.searches)
        ruled = rules._ruling(p)[0]
        # by the decision on the part, never by the verdict, which an override may have changed
        finding = (ruled.finding if ruled else None) or p.finding
        if finding is PartFinding.CONFIRM:
            finding = PartFinding.SHOWN  # it was cited, so what it waited for is confirmed
        if own := parts_of_claim.named_record(conn, decision, ruled):
            shown += (
                f"<div>named by the expert: {record_line(conn, own)} "
                f"<span class='mono'>{e(own)}</span></div>"
            )
        by_expert = ruled is not None and ruled.reviewer_kind is ReviewerKind.EXPERT
        tier = ProvenanceTier.CONFIRMED if by_expert else ProvenanceTier.COUNSEL_REVIEWED
        rows.append(
            f"<tr><td>{q(p.words)}</td><td>{finding.value}<br>{tier.value}</td>"
            f"<td>{shown or 'no record'}</td><td>{_part_step(p)}</td></tr>"
        )
    if not rows:
        return ""
    return (
        "<h4>The parts of the claim this verdict rests on</h4><table><thead><tr><th>Part of the "
        "claim</th><th>Finding</th><th>What it rests on</th><th>Decided by</th></tr></thead>"
        + "".join(rows)
        + "</table>"
    )


def _near_step(answer: near_miss.Answer | None) -> str:
    """The expert step of a near miss the verdict rests on (rule 1c): it counts only because an
    expert confirmed it."""
    if answer is not None and answer.confirmed:
        return f"Expert confirmed: {typed(answer.by)}"
    return "An expert confirmed it for this verdict, and that answer no longer stands"


def repair_marks(used: dict[str, testability.Used]) -> dict[str, str]:
    """Assumption id -> the line saying the shown audit used the testability step's proposal of
    it under an examiner's acceptance (testability.used_repairs, as the claim page reads it)."""
    return {aid: f"<br><span class='muted'>{e(u.mark())}</span>" for aid, u in used.items()}


def verdict_trace(
    conn: sqlite3.Connection,
    st: ClaimState,
    marks: dict[str, str] | None = None,
    names: case_names.Names | None = None,
) -> str:
    """How a decided claim's verdict was reached, per core assumption: each evidence item, check
    or stipulation the rules relied on, or, for an assumption not covered, what was found for it
    and not relied on; with who proposed each and what the expert did. Read from the verdict's
    coverage and cited ids (rules.py); review status is as it is now."""
    decision = st.decision
    if decision is None:
        return ""
    evidence = {x.id: x for x in st.evidence}
    checks = {c.id: c for c in st.checks}
    stips = {s.id: s for s in pipeline.load_stipulations(conn)}
    assumptions = {a.id: a for a in st.assumptions}
    near = {n.check.id: n.answer for n in st.near}
    parts = {p.id: p for p in _parts_of(conn, decision)}
    marks = marks or {}
    names = (names or case_names.Names(conn)).for_claim(
        st.claim.text, near_miss.record_texts(conn, st.checks)
    )
    # records the plain lines can only tell apart by a number: which id each number is
    alike = why.numbered(
        conn, decision.reasons, st.assumptions, st.checks, st.evidence, names=names
    )

    def row(label: str, cited: str, relied: bool = True) -> str:
        if cited in evidence:
            x = evidence[cited]
            what = (
                f"Evidence <a href='#{e(x.id)}' class='mono'>{e(x.id)}</a>: "
                f"{STANCE_LABEL[x.stance]}, record <span class='mono'>{e(x.record_id)}</span>"
                + (f", {alike[x.record_id]}" if x.record_id in alike else "")
            )
            who = f"{e(labelled_by(conn, x.model_run_id))}: model proposed"
            step = _expert_step(conn, x, decision.decided_at_utc)
        elif cited in checks:
            c = checks[cited]
            what = f"Check {e(c.check_name)} {e(c.check_version)}: {e(c.outcome.value)}"
            who = "Code (deterministic, no model)"
            step = "None needed: a code result anyone can re-run"
            if cited in near and cited in decision.cited_check_ids:
                step = _near_step(near[cited])
        elif cited in parts:
            p = parts[cited]
            what = f"Part of the claim {q(p.words)}: {_part_rests(p)}"
            who = f"{e(labelled_by(conn, _search_model(conn, decision)))}: model proposed"
            step = _part_step(p)
        elif cited in stips:
            s = stips[cited]
            what = f"Stipulation: {q(s.statement)}"
            who = "The expert"
            step = f"Expert {e(s.status.value)}: {e(s.decided_by or 'not decided')}"
        else:
            what, who, step = f"<span class='mono'>{e(cited)}</span>", "not recorded", ""
        lead = "Relied on" if relied else "Found, not relied on"
        return (
            f"<tr><td>{label}</td><td>{lead}</td><td>{what}</td><td>{who}</td><td>{step}</td></tr>"
        )

    def found_for(assumption_id: str) -> list[str]:
        """What the run found for an assumption, in id order: its checks, then its evidence
        items not labeled irrelevant."""
        ids = [c.id for c in st.checks if c.assumption_id == assumption_id]
        return ids + [
            x.id
            for x in st.evidence
            if x.assumption_id == assumption_id and x.stance != Stance.IRRELEVANT
        ]

    cited_by_verdict = set(
        decision.cited_evidence_ids + decision.cited_check_ids + decision.cited_stipulation_ids
    )
    rows: list[str] = []
    listed: set[str] = set()
    for cv in decision.coverage:
        a = assumptions.get(cv.assumption_id)
        label = names.html(a.text) if a else f"<span class='mono'>{e(cv.assumption_id)}</span>"
        label += marks.get(cv.assumption_id, "")
        tier = cv.tier.value if cv.tier else "?"
        covered = f"covered at {e(tier)}" if cv.covered else "not covered"
        label += f"<br><span class='muted'>{covered}</span>"
        for cited in cv.cited_ids:
            rows.append(row(label, cited))
            listed.add(cited)
        if not cv.covered:
            found = [i for i in found_for(cv.assumption_id) if i not in listed]
            # a failed check or a confirmed contradiction the verdict cites (rule 1) was relied on
            rows.extend(row(label, i, relied=i in cited_by_verdict) for i in found)
            listed.update(found)
            if not cv.cited_ids and not found:
                rows.append(
                    f"<tr><td>{label}</td><td>Nothing found</td><td></td><td></td><td></td></tr>"
                )
    others = decision.cited_evidence_ids + decision.cited_check_ids + decision.cited_stipulation_ids
    others += decision.cited_part_ids
    for cited in others:
        if cited in listed:
            continue
        listed.add(cited)
        x = evidence.get(cited)
        c = checks.get(cited)
        aid = x.assumption_id if x else c.assumption_id if c else None
        a = assumptions.get(aid) if aid else None
        rows.append(row(names.html(a.text) if a else "Cited by the verdict", cited))
    out = [
        "<h4>How this verdict was reached</h4>",
        "<p class='muted'>Models propose labels; the verdict rules decide (rules "
        f"{e(decision.rule_version)}); an expert confirms. Review status is shown as it is "
        "now.</p>",
    ]
    if decision.override_note:
        out.append(
            "<p class='muted'>The expert set this verdict by override, with the note above. The "
            "rows show what the rules found.</p>"
        )
    if not rows:
        out.append("<p class='muted'>The verdict relies on no evidence, check or stipulation.</p>")
        return "".join(out)
    out.append(
        "<table><thead><tr><th>Core assumption</th><th></th><th>Evidence, check or stipulation"
        "</th><th>Proposed by</th><th>Expert step</th></tr></thead>" + "".join(rows) + "</table>"
    )
    return "".join(out)


# Local stance runs that passed the repeat check (eval/probe/repeat_check.py), by model file
# SHA-256 and stance prompt SHA-256 as model runs record them. Only these get a statement about
# re-runs; the run itself is in eval/probe/results/.
REPEAT_TESTED = {
    (
        "500a8806e85ee9c83f3ae08420295592451379b4f8cf2d0f41c15dffeb6b81f0",  # Qwen3-14B Q4_K_M
        "4c35f1cf01b0b2277135bafe52d996f903f3bca3fc5a37c8e8996aedc35a2034",  # stance v1.1
    ): (
        "In Mabillon's repeat test of this model file with this stance prompt (2026-10-24, one "
        "MacBook Air M4, macOS 15.6.1, llama-cpp-python 0.3.36), asking again, loading the model "
        "afresh and auditing a synthetic case a second time gave byte-identical answers on the "
        "GPU. With the GPU off, every stance and quote was the same but 7 of 20 rationales were "
        "worded differently. Other machines and runtime versions have not been tested."
    ),
}


def regeneration(conn: sqlite3.Connection, run: dict | None) -> str:
    """What a reader can regenerate from this case and what they cannot: the verdicts re-derive
    from the record; a hosted model's labels cannot be regenerated exactly."""
    out = ["<h2>What can be checked again</h2><ul>"]
    if run:
        out.append(
            f"<li>Every verdict re-derives from the recorded labels, check results and expert "
            f"decisions under rules {e(run['rule_version'])}. A reproducibility bundle "
            "(made with <span class='mono'>export-bundle</span>, checked with "
            "<span class='mono'>verify-bundle</span>) lets another examiner check that "
            "offline.</li>"
        )
    seen: set[tuple[str, str, str | None]] = set()
    for purpose, name, sha, prompt_sha, params_json, seed in conn.execute(
        "SELECT purpose, model_name, model_sha256, prompt_sha256, params_json, seed"
        " FROM model_runs ORDER BY purpose, id"
    ):
        params = json.loads(params_json or "{}")
        tested = REPEAT_TESTED.get((sha, prompt_sha)) if purpose == "stance" else None
        key = (purpose, sha, tested)
        if key in seen:
            continue
        seen.add(key)
        if is_cloud_sha(sha):
            model = str(params.get("api_model") or name)
            text = HOSTED.format(vendor="Anthropic", model=model)
            out.append(f"<li><strong>{e(purpose.capitalize())}:</strong> {e(text)}</li>")
        elif params.get("stand_in"):
            out.append(
                f"<li><strong>{e(purpose.capitalize())}:</strong> labels from a stand-in "
                f"({e(name)}), not a model. They are not findings.</li>"
            )
        else:
            out.append(
                f"<li><strong>{e(purpose.capitalize())}:</strong> labels from the local model "
                f"{e(name)} (file SHA-256 <span class='mono'>{e(sha)}</span>, seed "
                f"{e(seed) if seed is not None else 'not recorded'}; settings under Model runs)."
                " Anyone with the same file can run it again. "
                + (
                    f"{e(tested)} The verdicts rest on the recorded labels.</li>"
                    if tested
                    else "No claim is made that a re-run gives identical labels; the verdicts "
                    "rest on the recorded labels.</li>"
                )
            )
    if len(out) == 1:
        out.append("<li>No audit has run and no model run is recorded.</li>")
    out.append("</ul>")
    return "".join(out)


# ---------------------------------------------------------------- sections


# The Sources table's plain labels for the stored kind, coverage and extraction values.
SOURCE_KIND = {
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


def sources(conn: sqlite3.Connection) -> list[tuple]:
    return list(
        conn.execute(
            "SELECT id, kind, fidelity, extraction_type, file_name, sha256, tool_name,"
            " tool_version, imported_at_utc FROM sources ORDER BY id"
        )
    )


def tier_legend() -> str:
    """What the six tiers mean: the report's first limitation, and the Help page's list."""
    return (
        "<li><strong>Each item carries a tier saying where it comes from.</strong><ul>"
        + "".join(f"<li><strong>{e(t)}</strong>: {e(m)}</li>" for t, m in TIER_WORDS)
        + "</ul></li>"
    )


# what each answer about a phone's time zone means for the results that wait for it
# What an answer means for the results it concerns, said of the results, never of a claim's
# verdict, which other evidence can still decide (fidelity reading, overseer's ruling 2026-12-29).
_ZONE_ANSWER_MEANS = {
    zone_hold.KEPT: "Results that another zone would change stand as read in that zone.",
    zone_hold.OTHER: "Results that another zone would change are not used: Mabillon does not "
    "read another zone for the phone.",
    zone_hold.UNKNOWN: "Results that another zone would change are not used.",
}
# In place of that sentence when the answer is newer than the audit the report shows.
_ZONE_ANSWER_AFTER = "The audit in this report ran before this answer and did not use it."


_NOT_READ = (
    "The audit in this report ran before this was said, so it used only what had been said by then."
)


def _audit_started(conn: sqlite3.Connection) -> tuple[datetime | None, list[dict]]:
    """(when the audit whose checks the report's verdicts rest on started, that audit's claim
    entries): the run the report shows (pipeline.view_run: the latest completed run, or a newer
    audit that stopped after finishing some claims), or for a verdict re-run the audit its
    evidence came from. (None, []) before any audit."""
    run = pipeline.view_run(conn)
    if run is None:
        return None, []
    source = run.get("evidence_from_run", run["run_id"])
    row = conn.execute(
        "SELECT started_at_utc FROM pipeline_runs WHERE id = ?", (source,)
    ).fetchone()
    return (_utc(row[0]) if row else None), pipeline.finished_claims(conn, source)


def _utc(text: str) -> datetime | None:
    try:
        t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo is not None else t.replace(tzinfo=UTC)


def zone_answers(
    conn: sqlite3.Connection, device_labels: dict[str, str], states: Sequence[ClaimState] = ()
) -> list[str]:
    """Limitations items for the phone-zone hold (core/audit/zone_hold.py, signed 2026-12-25):
    each answer the examiner gave, listed like a given zone with the signed question and answer
    and who gave it and when; and each phone with a result that waits whose question is not
    answered."""
    items: list[str] = []
    words = dict(zone_hold.CHOICES)
    given = zone_hold.answers(conn)
    started, entries = _audit_started(conn)
    # the answers the audit read: each phone's newest given by the time it started
    used = zone_hold.answers(conn, started) if started is not None else {}

    def item(did: str, a: zone_hold.Answer, means: str) -> str:
        label = device_labels.get(did) or a.label or did
        return (
            "<li><strong>The answer about a phone's time zone is an expert statement, not a "
            f"finding.</strong> The file of {q(label)} ({e(did)}) states one time zone, "
            f"{e(a.zone)}. Asked \u201c{e(zone_hold.QUESTION.format(zone=a.zone))}\u201d, "
            f"{e(a.actor)} answered on {e(a.at_utc)}: \u201c{e(words[a.answer])}\u201d. "
            f"Mabillon did not verify it. {e(means)}</li>"
        )

    for did, a in sorted(given.items()):
        at = _utc(a.at_utc)
        late = started is not None and at is not None and at > started
        if late and did in used:  # the answer this audit did use, then the newer one
            items.append(item(did, used[did], _ZONE_ANSWER_MEANS[used[did].answer]))
        items.append(item(did, a, _ZONE_ANSWER_AFTER if late else _ZONE_ANSWER_MEANS[a.answer]))
    ids = {st.claim.id for st in states}
    near = [d for p in entries if p.get("claim_id") in ids for d in p.get(zone_hold.NEAR_HELD, ())]
    waiting = zone_hold.held_phones(conn, ((st.assumptions, st.checks) for st in states), near)
    for did, label, zone in zone_hold.asked(conn):
        if did not in waiting or did in given:
            continue
        items.append(
            "<li><strong>A question about a phone's time zone is not answered.</strong> The file "
            f"of {q(device_labels.get(did) or label)} ({e(did)}) states one time zone, {e(zone)}. "
            f"The question \u201c{e(zone_hold.QUESTION.format(zone=zone))}\u201d is not "
            "answered. Results that another zone would change are not used until it is.</li>"
        )
    return items


def _who_else(conn: sqlite3.Connection, st: Stipulation, stips: list[Stipulation]) -> str:
    """Which other phones a phone's user used, and whether somebody else in the case has their
    name, whom the expert told them apart from (core/identity/phone_users.py): a claim is audited
    on every phone of the person it names. HTML."""
    label = {
        id: f"{q(name)} ({e(id)})" for id, name in conn.execute("SELECT id, label FROM devices")
    }
    used: dict[str, list[str]] = {}
    for x in stips:
        if x.subject_id != st.subject_id:
            used.setdefault(x.person_id, []).append(label.get(x.subject_id, e(x.subject_id)))
    said = ""
    if st.person_id in used:
        said = f" The expert said the same person used {' and '.join(used[st.person_id])}."
    names = dict(conn.execute("SELECT id, name FROM persons ORDER BY id"))
    others = [
        p
        for p, name in names.items()
        if p != st.person_id and phone_users.same_name(name, names.get(st.person_id, ""))
    ]
    apart = [
        f" Another person of this name used {' and '.join(used[p])}." for p in others if p in used
    ]
    if others and not apart:
        apart = [" The case has another person of this name."]
    return said + "".join(apart)


def _limitations(
    conn: sqlite3.Connection,
    srcs: list[tuple],
    labels: set[str] | None = None,
    states: Sequence[ClaimState] = (),
) -> str:
    """`labels`: the verdict labels the report's claims carry, so only those are defined
    (None: define every label). `states`: the report's claims, so a phone whose results wait
    for an answer about its time zone that nobody gave yet is listed."""
    items: list[str] = [tier_legend()]
    started, _ = _audit_started(conn)

    def used(label: str) -> bool:
        return labels is None or label in labels

    def rests(at_utc: str | None, words: str) -> str:
        """What the audit did with something the expert said, or that it was said too late."""
        at = _utc(at_utc) if at_utc else None  # a link of an old case may hold no time
        return _NOT_READ if started is not None and at is not None and at > started else words

    said_who = pipeline.load_stipulations(conn)
    stips = [st for st in said_who if st.status == StipulationStatus.CONFIRMED]
    withdrawn = [st for st in said_who if st.status == StipulationStatus.REJECTED]
    if stips:
        for st in stips:
            items.append(
                "<li><strong>Device ownership is a stipulation, not a finding.</strong> "
                f"{e(st.decided_by)} stipulated on {e(pipeline.iso(st.decided_at_utc))}: "
                f"{q(st.statement)}{_who_else(conn, st, stips)} Mabillon did not verify who used "
                "the phone. Every finding that names this person rests on the stipulation.</li>"
            )
    else:
        none = "stands" if withdrawn else "was recorded"
        items.append(
            f"<li><strong>No device-ownership stipulation {none}.</strong> Findings that "
            "name a person do not establish who used each phone.</li>"
        )
    run = pipeline.view_run(conn)  # the verdicts printed here: the last time the rules ran
    decided = _utc(run["started_at_utc"]) if run is not None else None
    for st in withdrawn:
        if decided is None or st.decided_at_utc is None or st.decided_at_utc <= decided:
            continue
        items.append(
            "<li><strong>A device-ownership stipulation was withdrawn after the verdicts were "
            f"set.</strong> {e(st.decided_by)} withdrew on {e(pipeline.iso(st.decided_at_utc))}: "
            f"{q(st.statement)} A verdict in this report may rest on it until a new full audit "
            "has run.</li>"
        )
    for did, label, by, at, names in device_names.named_by(conn):
        said = ", ".join(q(n) for n in names)
        items.append(
            "<li><strong>Which phone the document means is an expert statement, not a "
            f"finding.</strong> {e(by)} said on {e(at)} that the document's {said} is "
            f"{q(label)} ({e(did)}). Mabillon did not verify it. "
            + rests(at, "Every claim that names the phone this way was audited on that device.")
            + "</li>"
        )
    device_labels = dict(conn.execute("SELECT id, label FROM devices"))
    in_file = dict(conn.execute("SELECT id, timezone FROM devices"))
    for did, (zone, by, at) in sorted(given_zones(conn).items()):
        zone_words = (
            f"states its time zone as {q(in_file[did])}, which Mabillon does not read"
            if in_file.get(did)
            else "records no time zone"
        )
        items.append(
            "<li><strong>The phone's time zone is an expert statement, not a finding.</strong> "
            f"The extraction of {q(device_labels.get(did, did))} ({e(did)}) {zone_words}; "
            f"{e(by)} said on {e(at)} that it kept time in {e(zone)}. Mabillon did not verify "
            f"it. {rests(at, 'Every time range on this phone was read in that zone.')}</li>"
        )
    for did, (zone, by, at) in sorted(set_aside_zones(conn).items()):
        items.append(
            "<li><strong>A time zone the expert gave a phone was set aside.</strong> "
            f"{e(by)} said on {e(at)} that {q(device_labels.get(did, did))} ({e(did)}) kept time "
            f"in {e(zone)}; Mabillon did not read it, because {e(ZONE_CHANGED)}.</li>"
        )
    items += zone_answers(conn, device_labels, states)
    for ident, by, at, names in account_names.named_by(conn):
        said = ", ".join(q(n) for n in names)
        items.append(
            "<li><strong>Which number or account the document means is an expert statement, not "
            f"a finding.</strong> {e(by)} said on {e(at)} that the document's {said} is "
            f"{q(ident)}. Mabillon did not verify it. The name says nothing about who used it. "
            + rests(
                at,
                "A claim that names it this way was audited on the accounts that hold that number "
                "or id.",
            )
            + "</li>"
        )
    people = dict(conn.execute("SELECT id, name FROM persons"))
    given: dict[tuple[str, str, str], list[str]] = {}
    for a in aliases.stored(conn):
        given.setdefault((a.person_id, a.created_by, a.created_at_utc), []).append(a.alias)
    for (pid, by, at), names in given.items():
        said = ", ".join(q(n) for n in names)
        items.append(
            "<li><strong>Whom the document means by another name is an expert statement, not a "
            f"finding.</strong> {e(by)} said on {e(at)} that the document's {said} is "
            f"{q(people.get(pid, pid))}. Mabillon did not verify it. "
            + rests(at, "Every claim that names the person this way was audited as that person.")
            + "</li>"
        )
    paras = {
        pid: (label, page)
        for pid, label, page in conn.execute("SELECT id, label, page FROM govdoc_paragraphs")
    }
    readable = {ev.name for ev in case_events.readable(conn)}
    for ev in case_events.stored(conn):
        days = ev.first_day.isoformat() + ("" if ev.one_day else f" to {ev.last_day.isoformat()}")
        if ev.name not in readable:
            # a name a person, an alias or another event also matches dates nothing
            # (case_events.readable), so the report never says a claim was dated by it
            dated = (
                "This name also matches a person, an alias or another event, so Mabillon "
                "dated no claim by it."
            )
        elif not ev.one_day:
            dated = "Mabillon dates no claim by an event of more than one day."
        else:
            dated = (
                "For a claim the audit dated by this event, code set the day from the "
                "expert's day and the tie the claim writes (the day of, the day before or "
                "after, or a number of days before or after), as a whole day in the phone's "
                "zone."
            )
        label, page = paras.get(ev.paragraph_id, (None, None))
        where = (f"paragraph {e(label)}" if label else f"paragraph {e(ev.paragraph_id)}") + (
            f", page {e(page)}" if page is not None else ""
        )
        items.append(
            "<li><strong>When a defined event happened is an expert statement, not a finding."
            f"</strong> {e(ev.created_by)} said on {e(ev.created_at_utc)} that the document's "
            f"{q(ev.name)} is {e(days)}, from {where}: {q(ev.defined_as)}. Mabillon checked "
            f"that these words are the paragraph's own, not that the event happened then. {dated}"
            "</li>"
        )
    for aid, app, ident, shown, person, by, at in conn.execute(
        "SELECT a.id, a.app, a.identifier, a.display_name, p.name, l.decided_by, l.decided_at_utc"
        " FROM identity_links l JOIN accounts a ON a.id = l.account_id"
        " JOIN persons p ON p.id = l.person_id WHERE l.status = 'confirmed' ORDER BY l.id"
    ):
        items.append(
            "<li><strong>Who uses an account is an expert decision, not a finding.</strong> "
            f"{e(by)} confirmed on {e(at)} that {q(f'{app} {ident}')}"
            + (
                f" (shown by name only, {e(aid)})"
                if name_only(account_key(aid, app, ident, shown))
                else ""
            )
            + f" is used by {q(person)}. "
            + (f"It covers {e(covers)}. " if (covers := covered_by_name(conn, aid)) else "")
            + "Mabillon did not verify it. "
            + rests(at, "Every check that ties this person to that account rests on it.")
            + "</li>"
        )
    for s in srcs:
        if s[2] == Fidelity.CURATED_REPORT.value:
            items.append(
                f"<li>{q(s[4])} is an examiner-curated report. Records the examiner left out "
                "were not available to Mabillon, so no absence finding can rest on it.</li>"
            )
        elif s[2] == Fidelity.UNKNOWN.value and s[1] != "govdoc":
            items.append(
                f"<li>The coverage of {q(s[4])} is not known, so no absence finding can rest "
                "on it.</li>"
            )
    items += [f"<li>{format_notice(c)}</li>" for c in tested.all_sources(conn)]
    for cov in import_coverage.summaries(conn):
        if cov.format_unverified and cov.importer == "axiom":
            items.append(
                f"<li><strong>{q(cov.file_name)} was read with Mabillon's Magnet AXIOM reader, "
                "which is not yet verified against a real AXIOM export.</strong> It was built from "
                "public descriptions of AXIOM's report exports and tested on synthetic exports "
                "only. Each record cited from this file should be compared with the same record "
                "in AXIOM Examine before it is relied on.</li>"
            )
        elif cov.format_unverified and cov.importer == "leapp":
            items.append(
                f"<li><strong>{q(cov.file_name)} was read with Mabillon's iLEAPP and ALEAPP "
                "reader, which is not yet verified.</strong> It was built from LEAPP's published "
                "source and run on public test phones only, never on case data, and reads only "
                "the messages, calls and contacts tables. Each record cited from this file should "
                "be compared with the same record in the LEAPP report or LAVA before it is relied "
                "on.</li>"
            )
        elif cov.format_unverified:
            items.append(
                f"<li><strong>{q(cov.file_name)} was read with Mabillon's UFDR reader, which is "
                "not yet verified: its record counts have not been compared with Cellebrite "
                "Reader's own.</strong> Each record cited from this file should be compared with "
                "the same record in Cellebrite Reader before it is relied on.</li>"
            )
        attention = [i for i in cov.attention if i.code != "format_unverified"]
        if attention:
            lis = "".join(f"<li>{import_coverage.render(i, q, e)}</li>" for i in attention)
            items.append(
                f"<li>Mabillon did not read all of {q(cov.file_name)}: {e(cov.headline)} Records "
                "in the parts listed here are not in the evidence Mabillon reviewed, and times it "
                f"could not read are not used.<ul>{lis}</ul></li>"
            )
        if cov.unusable_time is not None:
            said = import_coverage.render(cov.unusable_time, q, e)
            items.append(f"<li>In {q(cov.file_name)}, {said}</li>")
    # the labels this report's claims carry are defined; the rule that AI review alone never
    # makes a claim supported is stated whatever labels occur
    supported = (
        f"<strong>{SUPPORTED_EXPERT}</strong> means an expert accepted every supporting item "
        "the finding stands on. "
        if used(SUPPORTED_EXPERT)
        else ""
    )
    if used(SUPPORTED_AI):
        supported += (
            f"<strong>{SUPPORTED_AI}</strong> would mean the AI reviewer accepted the "
            "supporting evidence and no human expert has confirmed it; under the current rules "
            "no claim reaches supported on AI review alone."
        )
    else:
        supported += "Under the current rules no claim reaches supported on AI review alone."
    if used(SUPPORTED_CHECKED):
        supported += (
            f" <strong>{SUPPORTED_CHECKED}</strong> means every core assumption of the claim "
            "passed Mabillon's deterministic checks against the records, which the finding "
            "cites. No model label and no reviewer was used, and no expert has confirmed it. "
            "A model's label that nobody reviewed may still be listed beside a time the check "
            "worked out from the records; it does not set the status, and you can review it. "
            "It is offered only for communication, timing and count claims."
        )
    if used(SUPPORTED_COUNSEL):
        supported += (
            f" <strong>{SUPPORTED_COUNSEL}</strong> means some of the supporting evidence was "
            "accepted by the named defense lawyer, not an expert. It is work product, not an "
            "expert's opinion, and an expert's decision overrides it."
        )
    items.append(f"<li>{supported}</li>")
    if used(AWAITING_EXPERT):
        items.append(
            f"<li><strong>{AWAITING_EXPERT}</strong> means Mabillon found records it reads as "
            "supporting the claim and no expert has accepted or dismissed them yet. Until an "
            "expert does, the verdict is unproven. The labels are model output and can be wrong, "
            "so the expert checks each item. The AI reviewer's acceptances only sort "
            "evidence for the expert; they never make a claim supported.</li>"
        )
    if used(CONTRADICTION_FOUND):
        items.append(
            f"<li><strong>{CONTRADICTION_FOUND}</strong> means Mabillon found records it reads "
            "as contradicting a core assumption of the claim. A contradiction found by the "
            "stance labeler counts once an expert confirms it, with a reason recorded in the "
            "audit log; until then the verdict is unproven. A failed deterministic check "
            "contradicts a claim without this step, unless the check failed on an assumption the "
            "testability agent proposed: that failure counts once an expert confirms it.</li>"
        )
    items += [
        "<li>Unproven means the evidence Mabillon reviewed does not establish the claim. It does "
        "not mean the claim is false.</li>",
        "<li>A search that finds nothing does not show that something did not happen. Each "
        "check states what was searched and what the source covered (see Searches and "
        "coverage).</li>",
        "<li>Stance labels are model output. Every quote shown was checked by code to appear "
        "verbatim in the record; labels whose quotes failed were discarded.</li>",
        "<li>Times are stored in UTC. The raw value from the report is shown beside each one, "
        "because report display offsets can differ from the phone's own time zone.</li>",
    ]
    return "<h2>Limitations</h2><ul>" + "".join(items) + "</ul>"


def claim_record_ids(st: ClaimState) -> list[str]:
    """The records a claim's shown evidence and its checks rest on."""
    ids = [x.record_id for x in st.evidence if x.stance != Stance.IRRELEVANT]
    return ids + [r for c in st.checks for r in c.record_ids]


def format_notice(c: tested.FormatCheck) -> str:
    """One source's format notice (core/ingest/tested.py), the same words on the case screen,
    the claim page and in the report. The stated version is the export's own text."""
    body = "".join(q(t) if cited else e(t) for t, cited in c.parts)
    cls = "format-notice" if c.tested else "format-notice warn"
    return (
        f"<p class='{cls}' data-source='{e(c.source_id)}'><strong>{body}</strong> "
        f"<span class='muted'>File {q(c.file_name)}.</span></p>"
    )


def claim_format_notices(conn: sqlite3.Connection, st: ClaimState) -> str:
    """The format notice of each source the claim rests on: where its evidence comes from, what
    its checks searched and where the records they cite come from."""
    checks = tested.for_claim(
        conn,
        (x.ref.source_id for x in st.evidence),
        (s for c in st.checks for s in c.source_ids),
        (r for c in st.checks for r in c.record_ids),
    )
    return "".join(format_notice(c) for c in checks)


def forwarded_warning(conn: sqlite3.Connection, st: ClaimState) -> str:
    """A warning when the claim rests on forwarded messages (core/ingest/forwarded.py)."""
    text = forwarded.claim_warning(forwarded.affected(conn), claim_record_ids(st))
    return f"<p class='warn'><strong>Forwarded messages.</strong> {e(text)}</p>" if text else ""


def mixed_app_note(conn: sqlite3.Connection, st: ClaimState) -> str:
    """A note when the claim's assumptions name, or its records come from, an app that holds
    more than one kind of message (assumption_filler.WIDER_APPS). Whatever word the claim uses,
    a record from it may be either kind unless its line gives a stored service (record_line)."""
    apps = {ch for a in st.assumptions for ch in a.params.channels}
    ids = [r for r in claim_record_ids(st) if r.startswith("msg:")]
    if ids:
        apps |= {
            app
            for (app,) in conn.execute(
                "SELECT DISTINCT t.app FROM messages m JOIN threads t ON t.id = m.thread_id"
                " WHERE m.id IN (SELECT value FROM json_each(?))",
                (json.dumps(ids),),
            )
        }
    named: dict[str, str] = {}  # one note per app, however its exports spell its name
    for app in sorted(apps, key=lambda a: (a.casefold(), a)):
        if app.casefold() in WIDER_APPS:
            named.setdefault(app.casefold(), app)
    return "".join(
        f"<p class='warn mixed-app'><strong>{e(app)} holds {e(WIDER_APPS[key])} "
        f"together.</strong> Unless a record's own line says which service it was stored as, it "
        f"may be either, whatever word the claim uses.</p>"
        for key, app in named.items()
    )


def near_day_note(conn: sqlite3.Connection, item: EvidenceItem) -> str:
    """The line beside a record from a day near the one the claim writes "on or about", with how
    many days off it is; "" for every other record (core/audit/about_a_day.py)."""
    row = conn.execute(
        "SELECT params_json FROM assumptions WHERE id = ?", (item.assumption_id,)
    ).fetchone()
    window = AssumptionParams.model_validate_json(row[0]).window if row else None
    if window is None or about_a_day.words(window.raw) is None:
        return ""
    table = {"msg": "messages", "call": "calls"}.get(item.record_id.split(":", 1)[0])
    got = (
        table
        and conn.execute(
            f"SELECT source_id, ts_utc FROM {table} WHERE id = ?",  # noqa: S608
            (item.record_id,),
        ).fetchone()
    )
    at = got and UsableTimes(conn)(got[0], datetime.fromisoformat(got[1]) if got[1] else None)
    return about_a_day.record_note(window, at) or ""


TWO_TEXTS = (
    "This record holds two different texts, apart by a line with ‖, and the words quoted may be "
    "in only one of them. Which one was sent is not known: open the record in the tool that made "
    "the export."
)


def group_call_note(conn: sqlite3.Connection, record_id: str) -> str:
    """Everyone a call names, as HTML, where the import listed it as naming several callers or
    callees: the call itself stores the first of each. The names are the record's words, printed
    as cited spans, with no side: a call that gives its parties no role does not say who called
    whom. "" for any other record."""
    sides = _import_lists(conn, record_id, SEVERAL_ON_A_SIDE_KEY).get(SEVERAL_ON_A_SIDE_KEY)
    if not sides:
        return ""
    everyone = _accounts_named(conn, record_id, {*sides["callers"], *sides["callees"]})
    return f"{e(GROUP_CALL)} {everyone}."


NOT_STATED = "The file does not say whether this message was sent or is a draft."
NOT_SENT = "The file does not show this message as sent:"
NOT_SENT_END = "No sender and no direction is stored for it."
MORE_RECEIVERS = (
    "LEAPP may leave out some of the people an MMS went to, so this one may have gone to more "
    "people than it names."
)


def held_message_note(conn: sqlite3.Connection, record_id: str) -> str:
    """Why a message is stored with no sender when its own record names one, or that it may have
    gone to more people than it names, as HTML: what the import listed for it. "" for any other
    record."""
    if not record_id.startswith("msg:"):
        return ""
    payload = _import_payload(conn, record_id)
    lines = []
    said = (payload.get(NOT_SENT_KEY) or {}).get(record_id)
    if said is not None:
        each = " and ".join(
            f"its {e(col)} "
            + ("is empty" if v == "" else f'is "{q(v)}"' if v else "is not one Mabillon reads as "
               "sent")
            for col, v in said
        )  # fmt: skip
        lines.append(f"{e(NOT_SENT)} {each}." if said else e(NOT_STATED))
        lines.append(e(NOT_SENT_END))
    if record_id in (payload.get(MORE_RECEIVERS_KEY) or ()):
        lines.append(e(MORE_RECEIVERS))
    return " ".join(lines)


def written_twice_note(conn: sqlite3.Connection, record_id: str) -> str:
    """What a record writes twice and Mabillon stores none of, as HTML: everyone it names, where
    it is stored with no side for that, and a call's two lengths. "" for any other record."""
    said = _import_lists(conn, record_id, NO_SIDE_KEY, LENGTHS_WRITTEN_KEY)
    lines = []
    if ids := said.get(NO_SIDE_KEY):
        lines.append(f"{e(NO_SIDE)} {_accounts_named(conn, record_id, ids)}.")
    if lengths := said.get(LENGTHS_WRITTEN_KEY):
        lines.append(f"{e(TWO_LENGTHS)} {', '.join(map(q, lengths))}.")
    return " ".join(lines)


def _import_lists(conn: sqlite3.Connection, record_id: str, *keys: str) -> dict:
    """What the import listed for a record under each of these keys of its coverage."""
    payload = _import_payload(conn, record_id)
    return {k: v for k in keys if (v := (payload.get(k) or {}).get(record_id))}


def _import_payload(conn: sqlite3.Connection, record_id: str) -> dict:
    """The coverage of the import a message or call came from."""
    table = "calls" if record_id.startswith("call:") else "messages"
    row = conn.execute(
        f"SELECT s.payload_json FROM {table} r JOIN source_coverage s"  # noqa: S608
        " ON s.source_id = r.source_id WHERE r.id = ?",
        (record_id,),
    ).fetchone()
    return json.loads(row[0]) if row else {}


def _accounts_named(conn: sqlite3.Connection, record_id: str, codes: Iterable[str]) -> str:
    """The accounts the import lists for a record, as its words (core/ingest/account_codes.py)."""
    table = "calls" if record_id.startswith("call:") else "messages"
    (source_id,) = conn.execute(
        f"SELECT source_id FROM {table} WHERE id = ?",  # noqa: S608
        (record_id,),
    ).fetchone()
    ids = decoder(conn, source_id)(codes)
    named = [
        q(f"{ident} ({name})" if ident and name and ident != name else ident or name or "unknown")
        for i in sorted(ids - {UNREAD})
        for ident, name in conn.execute(
            "SELECT identifier, display_name FROM accounts WHERE id = ?", (i,)
        ).fetchall()
        or [(None, None)]
    ]
    return ", ".join([*named, *([e(f"and {UNREAD}")] if UNREAD in ids else [])])


GROUP_CALL = (
    "This call names, or may name, more than one caller or callee, and only the first of each is "
    "shown as its caller and callee. The callers and callees read on it, in no order:"
)


NO_SIDE = (
    "This record writes who is on it, or which way it went, more than once, and which side each is "
    "on could not be read from it, so it is stored with no direction and no one on either side. "
    "Those read on it, in no order:"
)
TWO_LENGTHS = "This call writes two different lengths, and none is stored:"


def item_note(conn: sqlite3.Connection, item: EvidenceItem) -> str:
    """What Mabillon says beside a cited record, as HTML: that it holds two different texts, that
    it is a call naming several people, what it writes twice with none stored, that the file does
    not show it as sent or may leave out receivers of it, or that it is from a day near the
    claim's (`near_day_note`); "" for every other record."""
    text = invariants.record_text(conn, item.record_id) or ""
    two = TWO_TEXTS if item.record_id.startswith("msg:") and TEXTS_APART in text else ""
    several = group_call_note(conn, item.record_id) if item.record_id.startswith("call:") else ""
    twice = written_twice_note(conn, item.record_id)
    held = held_message_note(conn, item.record_id)
    return " ".join(x for x in (e(two), several, twice, held, e(near_day_note(conn, item))) if x)


def record_line(
    conn: sqlite3.Connection, record_id: str, found: dict[str, str] | None = None
) -> str:
    note = (found or {}).get(record_id)
    if note:
        # cited parts are the source's text (a sender or author as written)
        parts = forwarded.record_note(conn, record_id, note)
        warning = "".join(q(t) if cited else e(t) for t, cited in parts)
        return f"{record_line(conn, record_id)}<br><strong class='warn'>{warning}</strong>"
    if record_id.startswith("msg:"):
        r = conn.execute(
            "SELECT m.ts_utc, m.ts_raw, a.identifier, a.display_name, t.app, t.title, m.source_id"
            " FROM messages m LEFT JOIN accounts a ON a.id = m.sender_account_id"
            " LEFT JOIN threads t ON t.id = m.thread_id WHERE m.id = ?",
            (record_id,),
        ).fetchone()
        if r:
            sender = " ".join(x for x in (r[2], f"({r[3]})" if r[3] else None) if x)
            return (
                f"{e(r[4])} message from {q(sender or 'unknown sender')} in thread "
                f"{q(r[5] or '(untitled)')}; {_utc_words(conn, r[6], r[0])}, "
                f"as printed {q(r[1] or 'not given')}{e(epoch_note(r[1], r[0]))}"
                f"{_side_note(conn, record_id, 'service')}"
            )
    text = invariants.record_text(conn, record_id)
    if text is not None and record_id.startswith("call:"):
        r = conn.execute(
            "SELECT ts_utc, ts_raw, source_id FROM calls WHERE id = ?", (record_id,)
        ).fetchone()
        return (
            f"{q(text)}; {_utc_words(conn, r[2], r[0])}, as printed {q(r[1] or 'not given')}"
            f"{e(epoch_note(r[1], r[0]))}{_side_note(conn, record_id, 'kind')}"
        )
    return q(text) if text is not None else "record not found"


def _utc_words(conn: sqlite3.Connection, source_id: str, ts_utc: str | None) -> str:
    try:
        at = parse_utc(ts_utc)
    except ValueError:  # a stored time no one can read is shown as it stands
        return f"UTC {e(ts_utc or '')}"
    if at is not None and UsableTimes(conn)(source_id, at) is None:
        return "no usable time"
    return f"UTC {e(ts_utc or 'not given')}"


def _side_note(conn: sqlite3.Connection, record_id: str, what: str) -> str:
    """The stored service of a message or kind of a call that the checks read (schema 0.10.0),
    with the source's own word for it; nothing when the source gave none (Grok on #289)."""
    side = side_row(conn, record_id)
    if side is None:
        return ""
    raw = f", source wrote {q(side['raw'])}" if side["raw"] else ""
    return f"; stored {what} {e(side['value'] or '')}{raw}"


def appendix_anchor(claim_id: str) -> str:
    return f"ids-{claim_id}"


def claim_appendix(
    conn: sqlite3.Connection,
    st: ClaimState,
    marks: dict[str, str] | None = None,
    names: case_names.Names | None = None,
) -> str:
    """One claim's entry in the appendix: its verdict's reasons exactly as the rules stored them,
    the rule version and run, and the verdict trace, each id in full. "" for a claim with no
    verdict."""
    decision = st.decision
    if decision is None:
        return ""
    names = (names or case_names.Names(conn)).for_claim(
        st.claim.text, near_miss.record_texts(conn, st.checks)
    )
    return (
        f"<div class='claim-ids' id='{e(appendix_anchor(st.claim.id))}'>"
        f"<h3>{e(st.name)} <span class='muted'>· <a href='#{e(st.claim.id)}'>back to the "
        "claim</a></span></h3>"
        "<ul>"
        + "".join(f"<li>{why.reason_html(names.html, r)}</li>" for r in decision.reasons)
        + "</ul>"
        f"<p class='muted'>Rule version {e(decision.rule_version)}, decided "
        f"{e(pipeline.iso(decision.decided_at_utc))} in {e(decision.pipeline_run_id)}.</p>"
        + verdict_trace(conn, st, marks or {}, names)
        + "</div>"
    )


class _Printed:
    """What the report prints of each claim: its section with the names that hold a word Mabillon
    never prints listed under it (core/report/record_names.py), and the claims left out: a line of
    Mabillon's own with such a word must not cost the examiner the report."""

    def __init__(self, records: Callable[[], RecordNames]) -> None:
        self._records = records
        self.left_out: dict[str, str] = {}  # the claim's name and why, in the report's order

    @cached_property
    def labels(self) -> Labels:  # read once, and only for a report that holds one of the words
        return Labels(self._records())

    def section(
        self, st: ClaimState, section: str, instead: str, listed: list[str] | None = None
    ) -> str:
        """One claim's part of the report, or `instead`, which names it as not shown. The names it
        lists go to `listed` when another part prints the list."""
        if not invariants.FORBIDDEN_WORDS.search(section):
            return section
        new, names = self.labels.write(section)
        try:
            invariants.check_report_text(new)
        except invariants.InvariantViolation as err:
            self.left_out.setdefault(st.name, str(err))
            return instead
        if listed is not None:
            listed += names
            return new
        head, close, tail = new.rpartition("</div>")
        return head + self.labels.listing(names) + close + tail

    def page(self, page: str) -> str:
        return self.labels.page(page) if invariants.FORBIDDEN_WORDS.search(page) else page


def left_out_line(names: Collection[str]) -> str:
    """Which claims the report could not show, in plain text."""
    one = len(names) == 1
    return (
        f"{len(names)} claim{'' if one else 's'} not shown in full: {', '.join(names)}. A line of "
        f"Mabillon's own in {'it' if one else 'each'} uses a word Mabillon never prints. This is a "
        "fault in Mabillon, not in the case: please report it."
    )


def not_shown_block(st: ClaimState) -> str:
    """The claim's section when it cannot be printed: its name, its words and its verdict."""
    return (
        f'<div class="claim" id="{e(st.claim.id)}"><h3>{e(st.name)} <span class=\'muted\'>· not '
        f"shown</span></h3><blockquote>{q(st.claim.text)}</blockquote>"
        f"<p><strong>This claim's section is not shown.</strong> One of Mabillon's own lines in it "
        "uses a word Mabillon never prints, so the section was left out. This is a fault in "
        "Mabillon, not in the case: please report it. The rest of the report is complete.</p>"
        f"<p>Verdict in this audit: {e(st.label)}</p></div>"
    )


def not_shown_appendix(st: ClaimState) -> str:
    return (
        f"<div class='claim-ids' id='{e(appendix_anchor(st.claim.id))}'><h3>{e(st.name)}</h3>"
        "<p>Not shown: see the claim above.</p></div>"
    )


def _claim_block(
    conn: sqlite3.Connection,
    st: ClaimState,
    case: explain.Case | None,
    left_out: int = 0,
    challenged: frozenset[str] = frozenset(),
    marks: dict[str, str] | None = None,
    names: case_names.Names | None = None,
) -> str:
    """One claim. `case` is None in a scoped bundle's report that holds only the records the
    verdicts cite, so the parts that read the whole phone are left out; `left_out` counts the
    claim's evidence items that bundle left out; `challenged` holds the items the challenge step
    stored in the audit the report shows (challenge.found_items); `marks` the lines for the
    assumptions that audit took from the testability step (repair_marks)."""
    marks = marks or {}
    claim, decision = st.claim, st.decision
    names = (names or case_names.Names(conn)).for_claim(
        claim.text, near_miss.record_texts(conn, st.checks)
    )
    out = [f'<div class="claim" id="{e(claim.id)}">']
    out.append(
        f"<h3>{e(st.name)} <span class='muted'>· {e(st.where)} · {e(claim.claim_type.value)} · "
        f"claim {e(claim.status.value)}"
        f"{' by the expert' if claim.model_run_id is None else ' (model-proposed)'}</span></h3>"
    )
    out.append(f"<blockquote>{q(claim.text)}</blockquote>")
    if st.name != claim.id:
        out.append(f"<p class='muted'>Claim id <span class='mono'>{e(claim.id)}</span></p>")
    nt = " v-nt" if st.untested else ""
    out.append(f'<p><span class="verdict {st.css}{nt}">{e(st.label)}</span></p>')
    reasons = decision.reasons if decision is not None else ()
    # only while the verdict is the one that reason gives: an expert's override has the last word
    ruled = (
        decision is not None
        and decision.verdict is Verdict.CONTRADICTED
        and decision.override_note is None
    )
    dates = [r for r in reasons if why.date_reason(r)] if ruled else []
    out += [f"<p><strong>{names.html(why.date_reason(r))}</strong></p>" for r in dates]
    out.extend(
        f"<p class='gap'><strong>{e(topic)}:</strong> {e(text)}</p>"
        for topic, text in st.explain_lines()
    )
    out.append(claim_format_notices(conn, st))
    out.append(forwarded_warning(conn, st))
    out.append(mixed_app_note(conn, st))
    found = forwarded.affected(conn)
    if st.awaiting_expert:
        out.append(
            f"<p>Mabillon found supporting evidence: {st.ai_accepted} item(s) accepted by the "
            f"AI reviewer and {st.open_support} not reviewed, waiting for an expert to agree "
            "or disagree. Until an expert accepts the key evidence, the claim stays unproven.</p>"
        )
    out += [
        f"<p>{e(step)}</p>" for step in (*st.confirm_steps(), *st.near_steps(), *st.open_steps())
    ]
    if st.edited_after_run:
        out.append(
            f"<p><strong>The claim {st.changed} changed after this audit.</strong> Run the full "
            "audit again.</p>"
        )
    if decision is not None:
        # plain lines here, as on the claim page; the rules' exact words, with every id, and the
        # verdict trace are in the appendix (claim_appendix), one link away
        rest = [r for r in reasons if r not in dates]  # said under the verdict already
        plain = why.lines(conn, rest, st.assumptions, st.checks, st.evidence, names=names)
        out.append("<ul>" + "".join(f"<li>{ln.html}</li>" for ln in plain) + "</ul>")
        out.append(
            f"<p class='muted'>The rules' exact words, the rule version and run, and how each "
            f"core assumption was covered: <a href='#{e(appendix_anchor(claim.id))}'>Appendix, "
            f"{e(st.name)}</a>.</p>"
        )
        out.append(signoff_html(conn, decision))
    coverage = {cv.assumption_id: cv for cv in (decision.coverage if decision else ())}

    # beside the window, which the assumptions below state: for each window a result held on
    # the phone's time zone was read in, the signed line while the question is unanswered, or
    # the line that says the answer given means the result is not used
    out += [
        f"<p class='gap zone-wait'>{e(ln)}</p>"
        for ln, _waits in zone_hold.zone_lines(conn, st.assumptions, st.checks)
    ]
    if st.assumptions:
        out.append(
            "<table><thead><tr><th>Assumption</th><th>Kind</th><th>Core</th>"
            "<th>Tier at creation</th><th>Covered (computed by the rules)</th></tr></thead>"
        )
        for a in st.assumptions:
            cv = coverage.get(a.id)
            cov = (
                "not computed"
                if cv is None
                else f"yes, at {cv.tier.value if cv.tier else '?'}"
                if cv.covered
                else "no"
            )
            out.append(
                f"<tr><td>{names.html(a.text)}{marks.get(a.id, '')}</td><td>{e(a.kind.value)}</td>"
                f"<td>{'yes' if a.is_core else 'no'}</td><td>{e(a.tier.value)}</td>"
                f"<td>{e(cov)}</td></tr>"
            )
        out.append("</table>")
    if st.checks:
        out.append(
            "<table><thead><tr><th>Check</th><th>Outcome</th><th>What was searched</th>"
            "<th>Detail</th></tr></thead>"
        )
        for c in st.checks:
            out.append(
                f"<tr><td>{e(c.check_name)} {e(c.check_version)}</td><td>{e(c.outcome.value)}"
                f"</td><td>{names.html(c.searched)}</td><td>{names.html(c.detail)}</td></tr>"
            )
        out.append("</table>")
    if st.settled_by_check:
        cite = [c for c in st.checks if c.outcome is CheckOutcome.FAIL and c.record_ids]
        what = "What each failed check cites" if len(cite) > 1 else "What that check cites"
        asked = f"{what} is the evidence; the model was not asked to label any."
        asked = asked if cite else "The model was not asked to label any evidence."
        out.append(f"<p class='muted'>{e(st.settled_by_check)} {asked}</p>")
    if st.no_answer:
        ids, more = st.no_answer_shown
        lis = "".join(
            f"<li>{record_line(conn, i)} · <span class='mono'>{e(i)}</span></li>" for i in ids
        )
        lis += f"<li>{e(NO_ANSWER_MORE.format(n=more))}</li>" if more else ""
        out.append(f"<p>{e(no_answer_line(len(st.no_answer)))}</p><ul>{lis}</ul>")
    if st.untested:
        out.append(f"<p><strong>{names.cite(st.not_tested)}</strong></p>")
        if case is not None:
            held = "".join(f"<li>{e(h)}</li>" for h in case_holdings(conn))
            out.append(f"<p>{e(HOLDINGS)}</p><ul>{held or '<li>No extraction imported.</li>'}</ul>")

    by_parts = parts_table(conn, decision) if decision is not None else ""
    out.append(by_parts)
    shown = [x for x in st.evidence if x.stance != Stance.IRRELEVANT]
    hidden = len(st.evidence) - len(shown)
    if shown:
        out.append(
            "<table><thead><tr><th>Evidence</th><th>Stance</th><th>Tier</th><th>Review</th>"
            "<th>Source</th></tr></thead>"
        )
        withheld = {w.evidence_id: w for w in st.withheld}
        for x in shown:
            out.append(
                f"<tr id='{e(x.id)}'><td><blockquote>{q(x.quote)}</blockquote>"
                f"{record_line(conn, x.record_id, found)}"
                + (f"<br><strong>{near}</strong>" if (near := item_note(conn, x)) else "")
                + f"<br><span class='muted'>{e(labelled_by(conn, x.model_run_id))}. "
                f"{rationale_html(x, withheld.get(x.id))}</span>"
                + (
                    f"<br><span class='muted'>{e(challenge.FOUND_MARK.capitalize())}: code's "
                    "counter-searches found this record.</span>"
                    if x.id in challenged
                    else ""
                )
                + f"</td><td>{STANCE_LABEL[x.stance]}</td><td>{display_tier(x).value}</td>"
                f"<td>{review_label(conn, x)}</td>"
                f"<td class='mono'>{e(x.ref.source_id)} {e(x.ref.locator)}<br>{e(x.record_id)}"
                "</td></tr>"
            )
        out.append("</table>")
    elif decision is not None and not st.no_answer and not by_parts:
        out.append("<p class='muted'>No relevant evidence items were stored for this claim.</p>")
    if hidden:
        out.append(f"<p class='muted'>{hidden} retrieved records were labeled irrelevant.</p>")
    if left_out:
        out.append(
            f"<p class='muted'>{left_out} evidence items (dismissed, or labeled irrelevant) are "
            "left out of this bundle by its scope. No verdict rests on them; the audit log's "
            "digest still names each one by its hash.</p>"
        )
    # Leads are worked out from the run's assumptions; after an edit they would describe the old
    # claim, so they wait for a re-run (the claim already says to re-run it).
    if case is not None and st.assumptions and not st.incomplete and not st.edited_after_run:
        alts = explain.alternatives(case, st.assumptions)
        if alts:
            out.append("<h4>Other explanations to check</h4>")
            out.append(alternatives_html.alternatives_html(alts))
    out.append("</div>")
    return "".join(out)


def searches_section(
    states: list[ClaimState],
    srcs: list[tuple],
    names: case_names.Names | None = None,
    printed: _Printed | None = None,
) -> str:
    """What each completeness (absence or count) check searched, and the sources' coverage."""
    shown = names.html if names else e
    fidelity = {s[0]: (s[4], s[2]) for s in srcs}
    rows: list[str] = []
    listed: list[str] = []  # names the rows give by label
    for st in states:
        kinds = {a.id: a for a in st.assumptions}
        for c in st.checks:
            a = kinds.get(c.assumption_id)
            if a is None or a.kind != AssumptionKind.COMPLETENESS:
                continue
            searched_sources = (
                "; ".join(
                    f"{fidelity[s][0]} ({fidelity[s][1]})" if s in fidelity else s
                    for s in c.source_ids
                )
                or "none named"
            )
            row = (
                f"<tr><td>{e(st.name)}</td><td>{shown(a.text)}</td>"
                f"<td>{e(c.check_name)} {e(c.check_version)}</td><td>{e(c.outcome.value)}</td>"
                f"<td>{shown(c.searched)}</td><td>{e(searched_sources)}</td></tr>"
            )
            left_out = f"<tr><td>{e(st.name)}</td><td colspan='5'>Not shown.</td></tr>"
            rows.append(printed.section(st, row, left_out, listed) if printed else row)
    out = [
        "<h2>Searches and coverage</h2><p>Absence and count findings rest on searches. A search "
        "that finds nothing shows only that the searched records do not contain it; records a "
        "source never held, or that an examiner left out of a curated report, were not "
        "searched.</p>"
    ]
    if rows:
        out.append(
            "<table><thead><tr><th>Claim</th><th>Assumption</th><th>Check</th><th>Outcome</th>"
            "<th>What was searched</th><th>Sources (coverage)</th></tr></thead>"
            + "".join(rows)
            + "</table>"
        )
        if printed and listed:
            out.append(printed.labels.listing(listed))
    else:
        out.append("<p class='muted'>No absence or count check ran in this audit.</p>")
    return "".join(out)


def audit_log_summary(
    conn: sqlite3.Connection, withheld: dict[int, dict[str, str]] | None = None
) -> dict:
    """The log in numbers. `withheld`: entries a scoped bundle left out (BundleScope), counted
    by their time, actor and action, as the bundle lists them."""
    withheld = withheld or {}
    rows = [
        (seq, at, actor, action, h)
        for seq, at, actor, action, h in conn.execute(
            "SELECT seq, at_utc, actor, action, hash FROM audit_log"
        )
    ]
    rows += [
        (seq, w.get("at_utc"), w.get("actor"), w.get("action"), w.get("hash"))
        for seq, w in withheld.items()
    ]
    rows.sort(key=lambda r: r[0])
    expert = [r for r in rows if str(r[2]).startswith("expert:") and r[3] != activity.VIEW]
    runs = Counter(s for (s,) in conn.execute("SELECT status FROM pipeline_runs"))
    return {
        "entries": len(rows),
        "first_at": rows[0][1] if rows else None,
        "last_at": rows[-1][1] if rows else None,
        "last_hash": rows[-1][4] if rows else "",
        "chain_ok": audit_log.verify_chain(conn, withheld),
        "expert_actions": dict(sorted(Counter(r[3] for r in expert).items())),
        "experts": sorted({r[2] for r in expert}),
        "runs": dict(sorted(runs.items())),
        "withheld": dict(sorted(Counter(str(w.get("action")) for w in withheld.values()).items())),
        "page_views": sum(1 for r in rows if r[3] == activity.VIEW),
    }


def quote_check_label(run: dict) -> str:
    """The quote check the run's evidence passed (core.audit.quotes.VERSION). Runs before 1.2.0
    did not record it."""
    return (run.get("config") or {}).get("quote_check") or "not recorded (1.1.0 or earlier)"


def build_label(run: dict) -> str:
    """The Mabillon release and git commit the run used (core.build). Runs before #91 did not
    record them; their "Mabillon pipeline" version alone cannot tell two builds apart. A rules-only
    re-run also names the build its evidence came from, when that differs."""
    return build.run_label(run.get("config") or {})


def forwarded_label(conn: sqlite3.Connection) -> str:
    """Where the case keeps forwarded marks. A case made before contracts 0.4.0 has no forwarded
    columns: forwarded messages its imports listed still fail closed, from the coverage list, but
    no original author is named. An import made before that list existed (#73) recorded no list,
    and nothing tells it apart from an import that found no forwarded messages, so the label
    says so rather than promise the fail-closed path."""
    if forwarded.has_columns(conn):
        return "on the record, with the original author when the extraction names one"
    return (
        "coverage list only (case made before contracts 0.4.0): listed forwarded messages fail "
        "closed, but no original author is named. A source imported before Mabillon listed "
        "forwarded messages (#73) has no list, so its forwarded messages are not marked; "
        "re-import it to check"
    )


def auto_contradict_label(conn: sqlite3.Connection, run: dict | None) -> str:
    """Which claim types a model's contradiction marks contradicted with no expert (rule 1b),
    and the probe run that qualified each, under the current rules."""
    auto = rules.auto_contradict()
    if auto:
        types = sorted(auto, key=lambda t: t.value)
        text = "; ".join(f"{t.value} claims (qualified by {auto[t]})" for t in types)
    else:
        text = "none: every model contradiction counts once an expert confirms it"
    text = f"{text} (rules {rules.RULE_VERSION})"
    if run and run.get("rule_version") != rules.RULE_VERSION:
        step = "run the full audit again" if refused(conn, run) else "re-run the verdicts"
        text += (
            f". This audit was decided under rules {run.get('rule_version')}; {step} to apply the "
            "current rules"
        )
    return text


def challenge_label(conn: sqlite3.Connection, run: dict) -> str:
    """Whether the audit whose evidence the run shows ran the challenge step. A verdict re-run
    reuses that audit's evidence, so its own configuration does not say."""
    source = run.get("evidence_from_run", run["run_id"])
    row = conn.execute("SELECT config_json FROM pipeline_runs WHERE id = ?", (source,)).fetchone()
    if row is None:
        return "not recorded: this audit's configuration is not in the case file"
    step = json.loads(row[0] or "{}").get("challenge")
    return f"ran ({step})" if step else "skipped for this run"


def _versions(conn: sqlite3.Connection, run: dict | None) -> str:
    rows = [("Report", REPORT_VERSION), ("Other explanations (code)", explain.VERSION)]
    if run:
        rows += [
            ("Mabillon build", build_label(run)),
            ("Mabillon pipeline", run["baker_version"]),
            ("Contracts", run["contracts_version"]),
            ("Verdict rules", run["rule_version"]),
            ("Quote check", quote_check_label(run)),
        ]
        rows.append(("Challenge step", challenge_label(conn, run)))
        cloud = (run.get("config") or {}).get("cloud")
        if isinstance(cloud, dict):
            rows.append(("Case's model", str(cloud.get("why", ""))))
    for sid, name, version in conn.execute(
        "SELECT source_id, importer, importer_version FROM source_coverage ORDER BY source_id"
    ):
        rows.append((f"Importer for {sid}", f"{name} {version}"))
    rows.append(("Forwarded marks", forwarded_label(conn)))
    rows.append(("Model contradictions without an expert", auto_contradict_label(conn, run)))
    model_rows = list(
        conn.execute(
            "SELECT purpose, model_name, model_sha256, prompt_version, seed FROM model_runs"
            " ORDER BY purpose, id"
        )
    )
    out = ["<table><thead><tr><th>Part</th><th>Version</th></tr></thead>"]
    out += [f"<tr><td>{e(k)}</td><td class='mono'>{e(v)}</td></tr>" for k, v in rows]
    for purpose, name, sha, prompt, seed in model_rows:
        out.append(
            f"<tr><td>Model for {e(purpose)}</td><td class='mono'>{e(name)}, prompt "
            f"{e(prompt)}, SHA-256 {e(sha)}, seed "
            f"{e(seed) if seed is not None else 'not recorded'}</td></tr>"
        )
    if not model_rows:
        out.append("<tr><td>Models</td><td>No model run is recorded.</td></tr>")
    out.append("</table>")
    return "".join(out)


@dataclass(frozen=True)
class Header:
    """Who made a report, for which case and when: printed under the title of a report made on
    the screen, so two cases' reports can be told apart. A bundle's report leaves it out (its
    report must re-render from the tables alone)."""

    case_name: str
    examiner: str | None
    made_at_utc: datetime


def _labels_left(run: dict[str, object]) -> str:
    """The answers of an audit's model that are not evidence. Audits before pipeline 0.2.4 logged
    one number for the irrelevant ones and those Mabillon could not use."""
    dropped = run["dropped_labels"]
    if "irrelevant_labels" not in run:
        return f"{dropped} labels not kept (irrelevant, or failed a check)"
    return (
        f"{run['irrelevant_labels']} answers called a record irrelevant; {dropped} labels discarded"
    )


def render_report(
    conn: sqlite3.Connection,
    timeline: timeline_html.Settings | None = None,
    scope: BundleScope | None = None,
    header: Header | None = None,
    left_out: dict[str, str] | None = None,
    names_of: RecordNames | None = None,
) -> str:
    """timeline: the case's timeline settings (core/timeline/settings.py); defaults if None.
    scope: set when rendering a scoped reproducibility bundle's rows (core/bundle/export.py).
    header: the case, examiner and time, for a report made on the screen.
    left_out: takes each claim that could not be shown, by name, and why (`left_out_line`).
    names_of: the names to keep out of its sentences, if not this case's own (a scoped export).

    Raises InvariantViolation when a part outside the claims says a word Mabillon never prints."""
    srcs = sources(conn)
    run = pipeline.view_run(conn)
    govdocs = [r[0] for r in conn.execute("SELECT title FROM govdocs ORDER BY id")]

    states = claim_states(conn, run=run)
    tally = Counter(st.label for st in states)

    parts = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<title>Mabillon claims report</title>"
        f"<style>{CSS}{restore_html.CSS}{timeline_html.CSS}{selection_html.CSS}{paired_html.CSS}"
        f"{alternatives_html.CSS}</style>"
        "</head><body>",
        "<h1>Mabillon claims report</h1>",
        (
            ""
            if header is None
            else f"<p class='made'>Case {q(header.case_name)} · "
            + (f"prepared by {said(header.examiner)}" if header.examiner else "examiner not named")
            + f" · made {e(header.made_at_utc.strftime('%Y-%m-%d %H:%M'))} UTC</p>"
        ),
        "<p class='muted'>"
        + (" · ".join(q(t) for t in govdocs) or "No government document imported")
        + f" · report {REPORT_VERSION}"
        + (
            f" · Mabillon {e(build_label(run))} · pipeline {e(run['baker_version'])}"
            f" · rules {e(run['rule_version'])}"
            f" · quote check {e(quote_check_label(run))}"
            if run
            else ""
        )
        + "</p>",
    ]
    if run is None:
        parts.append("<div class='banner'><strong>No audit has run on this case.</strong></div>")
    else:
        if run.get("partial"):
            incomplete = sum(1 for st in states if st.incomplete)
            parts.append(
                "<div class='banner'><strong>Labeling incomplete: this audit has not finished."
                f"</strong> It finished {len(run['manifest'])} of {len(run['claim_order'] or ())}"
                f' claims. The other {incomplete} claim(s) print as "Labeling incomplete": '
                "their evidence was not fully labeled, so they have no verdict.</div>"
            )
        if run.get("fake"):
            parts.append(stand_in_banner(run))
        if run.get("rules_pending"):
            parts.append(
                "<div class='banner'><strong>Verdict rules are not written yet.</strong> Every "
                "claim is shown as unproven because no verdict was decided.</div>"
            )
        changed = changes_said(conn, run)
        if changed:
            parts.append(
                f"<div class='banner'><strong>The verdicts are out of date.</strong> "
                f"{e(changed[0].upper() + changed[1:])} after the audit, and the verdicts do not "
                "reflect that yet. Run the full audit again.</div>"
            )
        later = conn.execute(
            "SELECT COUNT(*) FROM evidence_reviews WHERE reviewer_kind = 'expert'"
            " AND decided_at_utc > ?",
            (run["started_at_utc"],),
        ).fetchone()[0]
        if later:
            parts.append(
                f"<div class='banner'><strong>{later} expert evidence decisions were made after "
                "this run.</strong> The review column shows them, but the verdicts do not reflect "
                f"them yet. {'Run the full audit again' if changed else 'Re-run the verdicts'}."
                "</div>"
            )
        awaiting = sum(1 for st in states if st.awaiting_expert)
        if awaiting:
            parts.append(
                f"<div class='banner'><strong>{awaiting} claim(s): support found, waiting for "
                "the expert to agree.</strong> They stay unproven until an expert accepts their "
                "key evidence.</div>"
            )
        found = sum(1 for st in states if st.contradiction_found)
        if found:
            parts.append(
                f"<div class='banner'><strong>{found} claim(s): {e(CONTRADICTION_FOUND)}."
                "</strong> Each becomes contradicted once an expert confirms the contradicting "
                "record.</div>"
            )
        waiting = sum(st.withheld_waiting for st in states)
        if waiting:
            parts.append(
                f"<div class='banner'><strong>{waiting} model rationale(s) withheld and not yet "
                "acknowledged by the expert.</strong> Each uses a word Mabillon does not print; "
                "the items are listed under Withheld model rationales.</div>"
            )

    if scope is not None:
        parts.append(scope_banner(scope))
    top = len(parts)  # where a claim that could not be shown is named, once all are written
    parts.append(
        "<h2>Summary</h2><table class='summary'><thead><tr><th>Finding</th><th>Claims</th>"
        "</tr></thead>"
    )
    for label, n in sorted(tally.items()):
        parts.append(f"<tr><td>{e(label)}</td><td>{n}</td></tr>")
    parts.append("</table>")
    parts.append(withheld_section(states))

    parts.append(_limitations(conn, srcs, {st.label for st in states}, states))
    parts.append("<h2>Claims</h2>")
    whole = scope is None or scope.whole_phone
    case = explain.load(conn) if whole else None
    manifest = (run or {}).get("manifest", {})
    challenged = challenge.found_items(conn, run)
    marks = repair_marks(testability.used_repairs(conn, run))
    names = case_names.Names(conn)
    printed = _Printed(
        lambda: names_of or RecordNames(conn, left_out=() if scope is None else scope.names)
    )
    for st in states:
        named = len(set((manifest.get(st.claim.id) or {}).get("evidence", [])))
        left = max(named - len(st.evidence), 0) if scope is not None and st.decision else 0
        block = _claim_block(conn, st, case, left, challenged, marks, names)
        parts.append(printed.section(st, block, not_shown_block(st)))

    parts.append(searches_section(states, srcs, names, printed))
    timeline = timeline or timeline_html.Settings()
    if whole:
        parts.append(timeline_html.report_section(conn, timeline))
        parts.append(restore_html.restore_section(conn))
        parts.append(selection_html.selection_section(conn, states, timeline))

    parts.append(
        "<h2>Sources</h2><table><thead><tr><th>File</th><th>Kind</th><th>Coverage</th>"
        "<th>Extraction</th><th>SHA-256</th><th>Tool</th></tr></thead>"
    )
    for s in srcs:
        parts.append(
            f"<tr><td>{q(s[4])}<br><span class='mono'>{e(s[0])}</span></td>"
            f"<td>{e(SOURCE_KIND.get(s[1], s[1]))}</td><td>{e(COVERAGE.get(s[2], s[2]))}</td>"
            f"<td>{e(EXTRACTION.get(s[3], s[3]))}</td><td class='mono'>{e(s[5])}</td>"
            f"<td>{e(s[6])} {e(s[7])}</td></tr>"
        )
    parts.append("</table>")
    parts.append(names.key_table())

    parts.append(regeneration(conn, run))
    parts.append("<h2>Versions</h2>")
    parts.append(_versions(conn, run))

    parts.append("<h2>Run</h2>")
    if run:
        mode = ""
        if run.get("mode") == "rules_only":
            mode = (
                f" This run re-decided the verdicts with the rules only, after expert review, "
                f"from {e(run['from_run'])}; its evidence came from {e(run['evidence_from_run'])}"
                f" and no model was called. Requested by {e(run.get('requested_by'))}."
            )
            skipped = run.get("skipped") or {}
            if skipped:
                mode += (
                    " Not re-decided: "
                    + "; ".join(f"{e(k)} ({e(v)})" for k, v in sorted(skipped.items()))
                    + "."
                )
        parts.append(
            f"<p>Run {e(run['run_id'])}, started {e(run['started_at_utc'])}. Mabillon "
            f"{e(build_label(run))}, pipeline {e(run['baker_version'])}, contracts "
            f"{e(run['contracts_version'])}, rule version "
            f"{e(run['rule_version'])}, quote check {e(quote_check_label(run))}. "
            f"{e(run['stored_items'])} evidence items stored; {e(_labels_left(run))}; "
            f"{e(run['reviewer_failures'])} reviewer failures counted as dismissals."
            f"{mode}</p><table><thead><tr><th>Step</th><th>Component</th></tr></thead>"
        )
        comps = run["components"]
        assert isinstance(comps, dict)  # noqa: S101 - written by pipeline.run_audit
        for k, v in comps.items():
            parts.append(f"<tr><td>{e(k)}</td><td class='mono'>{e(v)}</td></tr>")
        parts.append("</table>")
    model_runs = list(
        conn.execute(
            "SELECT id, purpose, model_name, model_sha256, prompt_version, params_json, seed"
            " FROM model_runs ORDER BY id"
        )
    )
    if model_runs:
        parts.append(
            "<h3>Model runs</h3><table><thead><tr><th>Id</th><th>Purpose</th><th>Model</th>"
            "<th>Model SHA-256</th><th>Prompt</th><th>Parameters</th><th>Seed</th></tr></thead>"
        )
        for m in model_runs:
            parts.append("<tr>" + "".join(f"<td class='mono'>{e(v)}</td>" for v in m) + "</tr>")
        parts.append("</table>")

    summary = audit_log_summary(conn, scope.withheld_log if scope else None)
    actions_done = ", ".join(f"{k} {v}" for k, v in summary["expert_actions"].items()) or "none"
    parts.append(
        f"<h2>Audit log</h2><p>{summary['entries']} entries from {e(summary['first_at'])} to "
        f"{e(summary['last_at'])}. Hash chain "
        f"{'verified' if summary['chain_ok'] else '<strong>FAILED VERIFICATION</strong>'}. "
        f"Last hash <span class='mono'>{e(summary['last_hash'])}</span>.</p>"
        f"<p>Experts: {e(', '.join(summary['experts']) or 'none')}. Expert actions: "
        f"{e(actions_done)}. Pipeline runs: "
        f"{e(', '.join(f'{k} {v}' for k, v in summary['runs'].items()) or 'none')}.</p>"
    )
    if summary["withheld"]:
        parts.append(
            "<p>Left out of this bundle by its scope, kept in the chain by their hashes: "
            + e(", ".join(f"{k} {v}" for k, v in summary["withheld"].items()))
            + ". The expert actions below are the ones the bundle holds.</p>"
        )
    expert_rows = list(
        conn.execute(
            "SELECT seq, at_utc, actor, action, payload_json FROM audit_log"
            " WHERE actor LIKE 'expert:%' AND action != ? ORDER BY seq",
            (activity.VIEW,),
        )
    )
    if expert_rows:
        parts.append(
            "<table><thead><tr><th>#</th><th>When (UTC)</th><th>Expert</th><th>Action</th>"
            "<th>Details</th></tr></thead>"
        )
        for r in expert_rows:
            parts.append(
                f"<tr><td>{r[0]}</td><td>{e(r[1])}</td><td>{e(r[2])}</td><td>{e(r[3])}</td>"
                f"<td>{q(_compact(r[4], r[3]))}</td></tr>"
            )
        parts.append("</table>")
    parts.append(activity_section(conn, scope))
    appendix = [
        printed.section(st, claim_appendix(conn, st, marks, names), not_shown_appendix(st))
        for st in states
    ]
    if any(appendix):
        parts.append(
            "<h2 id='appendix'>Appendix: each verdict's exact rule text and ids</h2><p>Each "
            "claim's reasons as the verdict rules stored them, word for word, with every case "
            "id, the rule version and run, and how each core assumption was covered. The claims "
            "above give the same reasons in plain lines.</p>" + "".join(appendix)
        )
    parts.append("</body></html>")
    if printed.left_out:
        parts.insert(
            top, f"<div class='banner'><strong>{e(left_out_line(printed.left_out))}</strong></div>"
        )
        if left_out is not None:
            left_out |= printed.left_out
    page = printed.page("".join(parts))
    invariants.check_report_text(page)
    return page


def activity_section(conn: sqlite3.Connection, scope: BundleScope | None = None) -> str:
    """The examiner's activity per claim, from the page views in the audit log
    (core/review/activity.py): how often each claim and its evidence were opened, when, and time
    on those pages, when the case includes it (activity.in_report, off by default). Read from
    the audit log alone, so a bundle's report renders it from the rows it ships."""
    out = ["<h2>Examiner activity</h2>"]
    if not activity.in_report(conn):
        out.append(
            "<p>Not included. This case leaves examiner activity (pages opened and time on "
            "them) out of the report, as Mabillon does unless the expert includes it. The audit "
            "log keeps every page view.</p>"
        )
        return "".join(out)
    if scope is not None and "activity" not in scope.included:
        out.append(
            "<p>The case includes examiner activity in its report, but this bundle leaves out "
            "the page views (the activity part), so it is not shown here.</p>"
        )
        return "".join(out)
    trail = activity.steps(conn)
    total = activity.summary(trail)
    idle = int(activity.IDLE.total_seconds() // 60)
    if not total["views"]:
        out.append(
            "<p>No page views are recorded for this case: it was reviewed before Mabillon recorded "
            "them, or only from the command line.</p>"
        )
        return "".join(out)
    out.append(
        f"<p>{total['views']} page views in {total['sessions']} screen session"
        f"{'s' if total['sessions'] != 1 else ''} by {typed(', '.join(total['examiners']))}, from "
        f"{e(total['first_at'])} to {e(total['last_at'])}, recorded in the audit log above. "
        "Time on page runs from opening a page to the next page opened on the same screen; the "
        "screen runs no scripts, so it does not show what was read. Stretches over "
        f"{idle} minutes may include time away, and pages whose end was not recorded are not "
        "timed; both are counted apart. The full trail is the "
        "review screen's Activity page and its CSV download.</p>"
    )
    per = activity.by_claim(trail)
    claims = [
        cid
        for (cid,) in conn.execute("SELECT id FROM claims WHERE status != 'removed' ORDER BY id")
    ]
    out.append(
        "<table><thead><tr><th>Claim</th><th>Times opened</th><th>First opened (UTC)</th>"
        "<th>Last opened (UTC)</th><th>Time on its pages</th><th>Evidence items opened</th>"
        "<th>Expert actions</th></tr></thead>"
    )
    for cid in claims:
        a = per.get(cid)
        if a is None or not (a.opened or a.evidence_opened):
            out.append(
                f"<tr><td>{e(cid)}</td><td>0</td><td colspan='4'>not opened</td>"
                f"<td>{a.actions if a else 0}</td></tr>"
            )
            continue
        out.append(
            f"<tr><td>{e(cid)}</td><td>{a.opened}</td><td>{e(a.first_at or '')}</td>"
            f"<td>{e(a.last_at or '')}</td><td>{e(activity.time_on_pages(a))}</td>"
            f"<td>{len(a.evidence_opened)}</td><td>{a.actions}</td></tr>"
        )
    out.append("</table>")
    return "".join(out)


# Expert flags (core/review/flags.py) are feedback about Mabillon, not findings: the report names
# each one but leaves out the expert's note, the record they named and the snapshot.
FLAG_FIELDS_IN_REPORT = ("flag_id", "claim_id", "kind", "evidence_id", "should_be")


def _compact(payload_json: str, action: str = "") -> str:
    try:
        p = json.loads(payload_json)
    except ValueError:
        return payload_json
    if action.startswith("flag.") and isinstance(p, dict):
        p = {k: p[k] for k in FLAG_FIELDS_IN_REPORT if k in p}
    return "; ".join(f"{k}: {v}" for k, v in p.items() if v not in (None, ""))


SCOPE_PARTS = {
    "dismissed": "evidence items dismissed when their verdict was decided, with their reviews",
    "irrelevant": "evidence items the model labeled irrelevant",
    "prompts": "model prompts and answers no shown evidence item or AI review rests on",
    "records": "the rest of the phone: records that no verdict or part of a claim here cites",
    "history": "earlier audit runs' rows",
    "feedback": "the expert's flags about Mabillon",
    "activity": "the examiner's page views",
}


def scope_banner(scope: BundleScope) -> str:
    """What a scoped bundle holds and leaves out, at the top of its report."""
    out = [k for k in SCOPE_PARTS if k not in scope.included]
    rows = ", ".join(f"{t} {n}" for t, n in sorted(scope.left_out.items()) if n)
    return (
        "<div class='banner'><strong>Scoped reproducibility bundle.</strong> This report is "
        "rendered from the bundle's rows, which hold what the verdicts rest on. Left out by the "
        "examiner's choice of scope: "
        + e("; ".join(SCOPE_PARTS[k] for k in out) or "nothing")
        + (f" (rows: {e(rows)})" if rows else "")
        + (
            ". The timeline, restore, selection, holdings and other-explanations sections read "
            "the whole phone, so they are not shown"
            if not scope.whole_phone
            else ""
        )
        + ".</div>"
    )


def stand_in_banner(run: dict) -> str:
    """The banner for a run that used eval stand-ins. The demo case (eval/demo.py) says
    exactly what was scripted; any other stand-in run is a test run."""
    if pipeline.scripted_demo(run):
        return (
            "<div class='banner'><strong>Demo case: synthetic data. The evidence labels and "
            "most expert decisions are scripted, not made by a person.</strong> "
            "Every name and message here is fictional. So the demo opens in seconds, no model "
            "ran: the labels and those decisions were scripted from the signed answer key."
            + (
                " The testability agent's answers were scripted from the demo's own claims, "
                "and so was the examiner who accepted one of its proposals. Its work here is "
                "not evidence of how often the agent is right."
                if "testability" in (run.get("components") or {})
                else ""
            )
            + " The checks, quote checks and verdict rules are Mabillon's own. On a real "
            "case the AI model labels the evidence and the expert decides every item.</div>"
        )
    return (
        "<div class='banner'><strong>Test run with stand-in components.</strong> Some "
        "steps of this run used fakes from the eval harness, not the real labeler, "
        "reviewer or checks. Nothing here is a finding.</div>"
    )


def write_report(
    conn: sqlite3.Connection,
    path: Path,
    timeline: timeline_html.Settings | None = None,
    left_out: dict[str, str] | None = None,
) -> Path:
    """Render, check the tool's own wording, then write. Raises InvariantViolation on a bad word
    outside a claim, and for one inside a claim too unless the caller takes the claims left
    out (`left_out`): a caller that does not ask must not miss them."""
    missing: dict[str, str] = {}
    text = render_report(conn, timeline, left_out=missing)
    if missing:
        if left_out is None:
            why = next(iter(missing.values()))
            raise invariants.InvariantViolation(f"{left_out_line(missing)} First: {why}")
        left_out |= missing
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path
