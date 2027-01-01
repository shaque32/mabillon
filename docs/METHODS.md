# Mabillon: methods note

How Mabillon reaches each finding, for an examiner who uses it and may need to describe it. This note
describes Mabillon as it is on `main` (verdict rules 0.11.0, as of 2027-01-01). Every report names the
rule version, quote-check version, prompt versions and model file that produced it; read this note against those.

Mabillon is a tool that helps an examiner check claims. It does not replace the examiner's own review
of the source data, and nothing in a Mabillon report is an opinion. Any opinion is the examiner's.

This note contains no accuracy figures. Mabillon has been measured only on synthetic data and public
test phones, and no figure will be published until it has been measured on real extractions.

## 1. What Mabillon does

Mabillon reads a government document (an affidavit or a report) and the phone extraction reports it
relies on. It splits the document into individual factual claims and tests each one against the
extraction data. Each claim the audit finishes ends **Supported**, **Contradicted** or **Unproven**,
with the records it rests on and the reasons, in words. A claim a stopped or crashed run did not
finish has no verdict and shows "Labeling incomplete" until the run resumes.

## 2. The flow: claim, assumption, check, rules

**Import.** Each input file (Cellebrite Excel, PDF or UFDR; Magnet AXIOM XML or Excel; iLEAPP
or ALEAPP output; the government PDF) is opened read-only and SHA-256 hashed. Every record
Mabillon stores carries a `source_ref` pointing to where it came from in that file (a sheet and row, a page and table cell,
or an XML locator). Times are stored in UTC with the original offset and the raw value as printed.
Each phone-report import records its **coverage**: whether the source is a full extraction or an
examiner-curated report, and complete counts of what the importer skipped or could not read, with
the locations of up to 50 per reason (a longer list is cut off, and the count shows by how much).
The government PDF has no coverage record (the setup page shows "not applicable"): text the
reader drops, such as page furniture, is not counted.

**Claims.** The case's language model, in the cloud or on this computer as the examiner chose,
proposes atomic claims, one paragraph at a time. The examiner accepts, edits or removes each one and may add their own. The audit cannot start while a proposal
is undecided. The final claim list is the examiner's.

**Assumptions.** Each claim is broken into the facts that must all be true for it to hold, using
fixed templates per claim type (communication, identity, timing, content meaning, count, absence,
role, event). Each assumption has a kind: event (a message or call happened, with these words),
identity (who used an account or phone), time, completeness (the data could show an absence or a
full count), or meaning (what words meant). Values filled into a template must be tied to the
document or the case data, or the proposal is refused.

**Checks.** Deterministic code tests what can be computed: the sender, account identity, the time
(with time zones), the weekday, counts, and absence. A check passes, fails or is inconclusive, and
records what it examined. No model is involved.

**Evidence.** A claim the checks already settle (a failed check on a core assumption, other than a
count) skips this step: no records are retrieved or labeled for it, and its verdict rests on the
recorded checks. For each assumption of every other claim, Mabillon retrieves candidate records with structured filters and
keyword ranking, with the surrounding messages and the other phone's copy where one exists. A
language model labels each (assumption, record) pair: supports, contradicts, complicates or
irrelevant, with a quote and a short rationale. **The quote must appear character for character in
the record's original text** (no normalization, whole words only) and take in at least one letter or digit of the
record's own fields, or the label is discarded and
never stored. Translations are never citable. Contacts, calls and attachments have no message
body, so Mabillon cites a fixed rendering of their stored fields instead (a contact's name and number;
a call's direction, app, parties and duration, with its time shown beside it but not citable; an attachment's file name). A quote from
such a record cites only those fields, each of which keeps its `source_ref`.

**Rules.** A fixed, versioned program (`core/audit/rules.py`) turns the checks, the evidence and
the examiner's decisions into a verdict. No model decides a verdict. In brief (rules 0.4.0):

- **Contradicted** if any core assumption has a failed check, or a "contradicts" label the
  examiner accepted. A model's "contradicts" the examiner has not accepted keeps the claim
  Unproven, shown as "Contradiction found, confirm to finalize"; the examiner confirms it in one
  click with a one-sentence reason, which the audit log records. Automatic contradiction can
  return one claim type at a time, only after the local labeler meets the signed stance bars for
  that type and with sign-off; no claim type has it today, and every report says so. A failed
  check on an assumption the testability agent proposed (an agent that is off by default: only
  the eval and the scripted demo run it) waits the same way: the examiner accepted the agent's
  proposal, and may have accepted a wrong phone or time window, so the failure counts only once
  the examiner confirms it, or the examiner rejects the proposal instead.
- **Supported** only if every core assumption is covered (by a passed check, or by support the
  examiner accepted on an observed or derived record), the examiner accepted at least one
  supporting record that was observed directly (or, for communication, timing and count claims,
  every core assumption passed its checks instead), nothing complicating or contradicting remains
  open, and the assumption the claim turns on (for example who sent it, for a communication
  claim) is among those covered. The open labels allowed (unreviewed "complicates" on a checked
  core time, rules 0.7.0, rules 3d' and 3d'') are described in section 3.
- **Unproven** otherwise, naming each assumption left uncovered.

**A named near miss.** When one record says nearly what the claim says, or the claim's weekday and
date do not match, Mabillon shows it. It contradicts the claim only once the examiner confirms that it
is the record or date the claim means.

**A disputed count.** When the examiner dismisses some of the records a count included, the count is
read again without them. A number that no longer stands leaves the claim Unproven.

**The phone's time zone.** A claim that writes no zone, in a document that states none, is read in
the zone the phone's file states. When another zone would change a result, that result waits until the
examiner says that the phone kept that zone. Until then the claim stays Unproven.

**Invariants.** After the rules run, separate code re-checks every decision against the stored
records: quotes verbatim, every Supported backed by evidence the examiner or defense counsel
accepted, or by checks that all passed. If any check fails,
the claim's results are rolled back and the run stops.

## 3. The expert gate

Nothing is Supported on a model's label. Under rules 0.8.0 a claim becomes Supported when the
examiner accepts its supporting evidence, when defense counsel does ("Supported (reviewed by
counsel)", work product, never shown as confirmed), or, for communication, timing and count
claims only, when every core assumption passed all its deterministic checks against the records
("Supported by the records (code checks)", no model label and no reviewer). Since rules 0.8.0
(rule 3c''), the checks alone never carry a claim whose core assumption names a person that a
confirmed phone-owner stipulation covers: whose phone it is does not say who used it, so such a
claim is Supported only once the examiner (or counsel) accepts its supporting record. There, since rules
0.6.0, a model's "complicates" label does not block when all of these hold: nobody has reviewed
it, it sits on a core time assumption whose checks all passed and named their records, every
other "complicates" on that time that nobody dismissed is also unreviewed, the claim has a core
identity assumption (which passed its checks) or, since rules 0.7.0 (rule 3d''), no core
assumption names a person by its person field (only accounts, numbers or the phone; the rule
does not check whether one of those accounts belongs to a person the claim names), and no
examiner or counsel
accepted a supporting item on an observed record of a core assumption. The label
is listed for the examiner. Any other open "complicates" or "contradicts" still blocks. Otherwise the screen
asks "Support found: do you agree?". An optional
AI reviewer, on the case's model, may sort evidence for the examiner, but in this version its acceptance covers
nothing and never makes a claim Supported. Identity links between accounts and people stay
proposed until the examiner confirms them. Every examiner action (accept, dismiss, reopen, confirm,
override) is written to the hash-chained audit log under the examiner's name, an override with its
note. The reason typed for an evidence decision is logged with it, and a stored reason or status
that no longer matches its log entry blocks the case (decisions logged before #86 carry no reason
in the log, so only their status and presence are checked).

The same log records each page the examiner opens on the review screen (a page view: time, name,
page, the claim or evidence item, and the evidence items the page listed), so the examiner can
show which claims and records they opened, when, and for how long before their next step. Time
on a page is an upper bound on attention, not proof of reading: the screen runs no scripts and
cannot tell what was read, and a stretch over 30 minutes may include time away. Page views
change no verdict. The report shows the per-claim activity table only when the examiner
includes it for the case (off by default); that choice is itself an audit-log entry, and the
report says when the table is left out.

The examiner can also override any verdict, with a note. An override to Supported is refused until
the examiner has accepted at least one supporting record, unless the rules had already supported the
claim by checks alone. The screen and report show an override as the examiner's own decision with
that note, not as a rule outcome.

## 4. What each verdict means, and doesn't

| Verdict | Means | Does not mean |
|---|---|---|
| **Supported** | From the rules: every core assumption is covered by a passed check or by evidence the examiner accepted, and nothing open complicates or contradicts it, except an unreviewed model "complicates" on a checked time that rule 3d' lists (section 3) | That the claim is true beyond the data imported, that the data is complete, or that Mabillon formed an opinion. An examiner override to Supported is the examiner's decision and is labeled as one |
| **Contradicted** | A deterministic check failed, or the examiner accepted a "contradicts" label on the cited record | That the person did not do something, or any conclusion about guilt |
| **Unproven** | Mabillon could not cover every core assumption with the data it had; the uncovered ones are named | That the claim is false, or that the event did not happen |

**"Not found" never means "did not happen."** An absence finding states what was searched and what
the source could show. An examiner-curated report can never establish that something is absent: it
can show records that are present (which can contradict an absence claim), never that none exist.

Mabillon is built not to use the words guilty, innocent, leader or deleted in its own text, and the
report's own text is checked for them (`core/audit/invariants.py`). When a count includes records
the source flags as deleted, the count check says they "carry the source's deletion flag" (#83).
Text quoted from a source or typed by the examiner appears as written.

## 5. Provenance and hashing

Every source record, evidence item, assumption and identity link carries one provenance tier.
Check results and claims carry none; a check result names the records it searched instead.

| Tier | Meaning |
|---|---|
| observed | Present in the source file as imported |
| derived | Computed deterministically from observed data (for example, local time from UTC and offset) |
| inferred | Produced by a model; shown with its uncertainty and never treated as observed |
| ai_reviewed | Accepted by the AI reviewer; never shown or exported as confirmed |
| counsel_reviewed | Accepted by a named defense lawyer; work product, never shown or exported as confirmed |
| confirmed | Accepted by the examiner, with their name in the audit log |

An inference never becomes observed because another step used it.

**Hashes and versions.** Each report lists every source file's SHA-256, the rule version, the
prompt versions, and each model run with the model file's SHA-256, parameters and seed. The local
model file is checked against its pinned SHA-256 before it loads. Model outputs are stored, not
regenerated, so re-running the rules on the same case reproduces the same verdicts.

**Audit log.** An append-only log in the case database where each entry includes the hash of the
entry before it. Editing or removing an entry in the middle breaks the chain, and the report prints
whether the chain verified and its last hash. Mabillon also keeps the newest entry's number and hash
in a file beside the database (`case.db.anchors.jsonl`) and checks both when a case opens and
before every report; a failed check blocks review and reports. This catches entries cut from the
end back to the newest anchor. It does not catch entries added after the newest anchor and cut
before the next check, or the database and the anchor file changed together. Keep the last hash
from each report you deliver: that is the anchor no one can change.

## 6. Known limitations

1. **Tested formats.** The tested set is one format and version: a Cellebrite UFDR whose
   report.xml states report version 7.48, run on exports of public test phones, not on case
   data (`core/ingest/tested.py`). The screen, each claim page and the report show every other
   format or version (another UFDR version, Cellebrite Excel or PDF, Magnet AXIOM) as "Not
   tested", with the version the export states, and say to check results against the source
   tool. The AXIOM reader is also marked "not yet verified".
2. **Forwarded and quoted messages** fail closed. A message the UFDR or Excel report marks as
   forwarded, or that carries a forwarded or quoted original, can neither support nor contradict a
   claim, checks resting on it are inconclusive, and the claim page and report warn. Its sender
   field still shows the forwarder. An original held inside it is imported as a record of its own, is
   marked, and fails closed the same way.
3. **Quote check on older runs.** Since #76 (quote check 1.2.0) the check reads contacts and calls
   exactly as the model is shown them. An audit run before that may have discarded correct
   labels on contacts and calls, including contradicting ones; run a new full audit on such a case.
4. **Evidence recall is limited.** Retrieval is keyword and filter based, with no embeddings.
   Mabillon can miss a relevant record. The examiner should search beyond what Mabillon surfaces.
5. **Model labels can be wrong.** Each label is checked for a verbatim quote, but not for
   correctness. That is why both Supported and a contradiction found by the model require the
   examiner.
6. **No translation.** Non-Latin text is quoted in the original and flagged for a human reader.
7. **What was never imported cannot be seen.** Messages an examiner left out of a curated report
   are not in the case.
8. **Runtime** depends on the number of claims and on where the AI runs. The setup screen shows a rough
   estimate. The only times published are for one synthetic test case.

## 7. Where this is enforced in code

| Statement | Code |
|---|---|
| Only rules set verdicts | `core/audit/rules.py` (`decide_verdict`, `RULE_VERSION`) |
| Quotes verified verbatim | `core/audit/quotes.py`, re-checked in `core/audit/invariants.py` |
| Supported needs the examiner | `core/audit/rules.py` rule 3(c), `core/audit/invariants.py` |
| Absence states what was searched | `core/audit/checks/absence.py` |
| Hash-chained log | `core/review/audit_log.py` |
| Hashes and versions in the report | `core/report/html.py` |
