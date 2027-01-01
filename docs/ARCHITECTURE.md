# Mabillon architecture

Mabillon runs on the expert's computer: a Python core, a command line (`cli/`) and a local browser
screen (`ui/`). The model steps of a case run on that computer, or on Claude in the cloud when the
expert opted the case in (see "Where the AI runs, per case").

## Pipeline

```
1. INGEST     extraction report (UFDR, Cellebrite Excel/PDF, AXIOM XML/Excel, iLEAPP or ALEAPP output)
              + government document PDF -> SHA-256 every input, read-only
2. NORMALIZE  importers write canonical rows (core/schema.sql); every row has source_ref,
              times are UTC + original offset + raw source value
3. ENRICH     full-text search (FTS5, Russian lemmas), derived stats, gap detection
              (no embeddings; core/audit/translation.py exists and nothing calls it)
4. CLAIMS     govdoc -> paragraphs (page, para_no, char span) -> LLM proposes atomic claims
              -> expert edits the list
5. AUDIT      per claim: assumptions -> identity resolution -> retrieval (+/-20 msg context)
              -> LLM stance per (assumption, evidence) -> verbatim quote check (else discard)
              -> deterministic checks -> verdict from versioned rules (code, not LLM)
6. REVIEW     expert confirms or changes verdicts, identity links and claims -> hash-chained log
7. REPORT     cited packet: findings, limitations, source hashes, model runs, rule version, log
```

## Where the LLM is allowed

| Step | LLM role | What makes it safe |
|---|---|---|
| Claim extraction | Proposes claims | Expert edits the list; every claim keeps its page and paragraph |
| Assumptions | Fills claim-type templates | Templates are fixed per claim type; tier starts at inferred |
| Stance | Labels one evidence item against one assumption | Quote verified verbatim by code; label is input to rules, never a verdict; a label never makes a claim SUPPORTED until an expert or defense counsel accepts it (code checks alone can carry a communication, timing or count claim, with no label used; rules 0.5.0); a "contradicts" counts only once an expert or counsel accepts it ("Contradiction found, confirm to finalize", rules 0.3.0) |
| Review (off by default) | Accepts or dismisses one verified supporting item | Separate human-owned prompt; a sorting aid for the expert that never makes a claim SUPPORTED; tier becomes ai_reviewed, never confirmed; a human decision overrides it |
| Claim search (off) | After an audit, searches the records for each claim the rules left unproven and proposes, part by part, what they show | Code runs its searches and quotes again and only refuses; it shows as inferred and decides nothing; a claim is SUPPORTED through its parts only once a person accepted every one (rule 5, rules 0.12.0), and accepting a part never says whose an account is |

Every step in this table runs on the case's model: the local one, or Claude for a case the expert
opted in to cloud AI. The LLM never writes a verdict, an identity merge or a confirmation.

## Module boundaries

Each module depends on `core/contracts.py` and `core/schema.sql` only, never on another
module's internals. Modules talk through the database and the contract types.

```
core/
  contracts.py        frozen: data models + function signatures (human-owned)
  schema.sql          frozen: canonical tables (human-owned)
  db.py               open a case database (plain or encrypted), apply schema
  encryption.py       case keys, encrypted copies of inputs, the keyring of unlocked cases
  ingest/             one file per input format; implements EvidenceImporter or GovDocIngester
                      ufdr_check.py: offline check of a UFDR import against its report.xml
                      tested.py: the one tested set (UFDR report version 7.48) and each
                      source's "Not tested" or tested notice (screen, claim page, report)
  enrich/             search index, gap detection
  claims/             ClaimExtractor
  audit/
    assumptions.py    AssumptionBuilder
    retrieval.py      Retriever
    stance.py         StanceLabeler (wires the human-owned prompt to the case's model)
    claim_search.py   the claim search: rounds with the case's model, each logged; claim_*.py and
                      record_search.py are its checks and searches (code, no model)
    parts_of_claim.py the parts of a claim search answer as rule 5 reads them, with the decisions
                      from the log and what each still waits for (an identity link, a phone's zone)
    search_card.py    what the claim page shows of a search
    readable.py       names a model reads ("Daniel Petrov (the user of item1)"), never ids
    context.py        surrounding messages; for stance, sender lines and the chat's members
    review.py         EvidenceReviewer (optional second pass; ai_accepted or dismissed)
    quotes.py         verify_quote
    checks/           DeterministicCheck implementations
    rules.py          decide_verdict (human-owned)
    prompts/          human-owned prompts
  restore/            Context Restore: find pasted exhibit quotes in the extraction (code only)
  selection/          selection audit: each message the document quotes, an exhibit quotes or the
                      examiner tagged, in its exchange with the messages around it that were not
                      picked (code only, derived each time, never changes a verdict);
                      paired.py: a curated report against a larger source of the same phone,
                      what the report left out near each claim (fails closed, never a verdict)
  identity/           propose account -> person links from names in the data (code only);
                      the expert confirms or rejects each one on People and accounts
  review/             expert actions + audit log
  report/             ReportRenderer; restore.py, selection.py, letter.py (full-extraction request),
                      hypotheses.py (other explanations, shared with the claim page)
  review/status.py    what each claim needs from the expert (shared by screen and report)
  review/withheld.py  model rationales withheld for a forbidden word, and the expert's
                      acknowledgment of each (audit log), required before sign-off
  review/flags.py     optional expert flags (wrong label, missed record, verdict disagreement):
                      audit-log entries only, never touch verdicts; redacted summary and error log
  review/redecide.py  re-run the verdict rules after expert review, no model
  llm/                runtime.py: the local GGUF runtime; cloud.py: the cloud model
                      (the only network call in core/), on the Anthropic key the expert saved
  bundle/             reproducibility bundle: export.py writes one for a case (the examiner's
                      choice, never automatic); verify.py checks one offline and re-derives
                      every verdict from the recorded labels and decisions (docs/bundle.md)
  casework/           case folders and imports, background audit and claim-proposal jobs,
                      the model check, keeping the computer awake (used by the screen)
                      protect.py: encrypting an existing case, passphrase changes
                      cloud.py: the per-case cloud choice (attestation, key, and the mark for
                      sexual material or conduct involving a minor, which keeps a case local)
  timeline/           Timeline check (stated times vs record times) and quiet stretches;
                      derived by code on demand, never stored, never touches verdicts
  hypotheses/         other explanations per claim, with the records that fit each (someone
                      else used the account or phone, another clock, the day boundary, another
                      app, a whole app quiet, a curated report, the same words elsewhere);
                      code only, derived on demand, never stored, never touches verdicts
cli/                  `mabillon import`, `mabillon claims`, `mabillon audit`, `mabillon report`, `mabillon serve`,
                      `mabillon export-bundle`, `mabillon verify-bundle`
ui/                   the expert's screen on 127.0.0.1 (stdlib server, no scripts): start a case,
                      run the audit in the background, review. One module per page; parts.py: what
                      pages are made of; standing.py: what to do next, for every page that says it
eval/
  synthetic/          deterministic synthetic case generator
  gold/case01/        mock affidavit + gold verdicts (human-owned)
  run_eval.py         scores predictions against gold; the merge gate
tests/
```

## Key decisions

- **Case database.** One SQLite file per case. Nothing is shared between cases.
- **Encryption at rest.** A case can be encrypted with the expert's passphrase: the database
  with SQLCipher, each copied input with AES-256-GCM in chunks, one random key per case wrapped
  in `case.key` (core/encryption.py, docs/encryption.md). Plain cases open unchanged; only the
  expert's explicit "Encrypt this case" converts one (core/casework/protect.py). Database
  errors are caught through `core.db.Error`/`OperationalError`/`IntegrityError`, because
  SQLCipher raises its own classes.
- **Stable ids.** Ids are strings built deterministically from source and locator
  (for example `msg:<source_id>:<locator>`), so re-importing gives the same ids and gold labels
  can point at specific messages.
- **source_ref.** `source_id` plus a `locator` string whose meaning depends on the source kind:
  an XML path for UFDR, `sheet!row` for Excel, `page:para` for PDF, `Artifact[n]/Hit[m]` for an
  AXIOM XML report.
- **Fidelity.** Every source records whether it is a full extraction or a curated report.
  Absence checks and the selection audit read this; a curated report can never support an absence claim.
- **Two-stage evidence.** `StanceLabel` is raw, untrusted model output. It becomes an
  `EvidenceItem` only after `verify_quote` passes. Unverified labels are logged and dropped.
- **Reproducibility.** Every model call belongs to a `model_runs` row with the model file hash,
  prompt version, parameters and seed. Outputs are stored, not regenerated.
- **Audit log.** Append-only; each entry hashes the previous entry's hash plus its own payload.
  Each claim's entry also names the model calls stored while it ran, with one SHA-256 over
  their rows, one SHA-256 over the rows its verdict rests on (assumptions, check results,
  evidence items, AI reviews, cited records, the model runs they name) and one over the claim,
  and the verdict's time; each run's entry records one SHA-256 over the run's versions and
  settings; each cloud answer gets its own entry (`cloud.received`, refused answers too), so
  stored prompts, raw outputs and evidence are tied to the chain.

## Where the AI runs, per case

The expert chooses at setup, for each case. Cloud AI is the recommended choice for an ordinary case;
nothing is chosen in advance. Input files and the case database stay on the expert's computer either way.

Every model job (claim proposal, assumption filling, stance labels, the optional AI reviewer) runs on
Claude (Opus 5.6 by default or Opus 5.5, as the case chose, at medium effort) for a case where all hold:
the expert attested at case setup that its protective order allows cloud AI; the case is not
marked as concerning sexual material or conduct involving a minor (or someone presented as one);
an Anthropic key is set up (Mabillon's or the firm's own): `$MABILLON_ANTHROPIC_API_KEY`; or, in an
encrypted case, the key saved for that case only (`case.cloud-key`, AES-256-GCM under the case key, so it is unreadable
while the case is locked); or `~/.mabillon/cloud.json` (owner-only; `~/.baker/cloud.json` from before the rename), in that order; and the model
passed the signed stance test at its configured effort with the cloud stance prompt (`PROBE_PASSED` in
`core/llm/cloud.py`, which lists Opus 5.6 and Opus 5.5 at medium effort; an entry
needs a recorded pass on the signed set and on new held-out items, and Arsh's sign-off). Only a cloud model reads that prompt,
`core/audit/prompts/stance_cloud.md` (v1.2); the local model keeps `stance.md` (v1.1). A case
set to this computer runs every job on the local model. A case set to the cloud whose model cannot run
(no key, or a model not in that list) waits with the reason; it does not move to the local model by
itself. The choice is the latest `set_cloud` entry in the case's
audit log (inside the case database, so an encrypted case keeps it encrypted).

Only filled-in prompts go out: for stance the assumption, the record, nearby messages, the claim and a
group chat's member list; for the other jobs the text their signed prompts name
(docs/SECURITY_PRIVACY.md lists it). The answer is checked like the local model's: strict JSON, quote
verified verbatim by code. The verdict rules and the expert's review are the same.

No mixed models (`core/audit/_local_model.py` CloudPort). In a case that opted in, every
answer comes from the cloud model. No network, a rejected key or the API down (after a
120-second timeout and two retries) pauses the audit. The expert then resumes to retry the
cloud model, or turns cloud AI off for the case and runs it again, which runs the whole case
locally (stored outputs are keyed by model, so no cloud answer is reused). A refusal or a
cut-off answer drops that one label, as a local model's bad answer is. The report's "Stance
labels" row and each item's "Labeled by" line name the model.

What was sent (`SentLog`). Before each request, Mabillon writes it to the case's hash-chained
audit log (action `cloud.sent`): the time, the endpoint, the attempt number and the request body
exactly as sent. The key is in a header and never logged. Mabillon retries a retryable failure (no
connection, a timeout, 408, 409, 429, 5xx) itself, up to twice, logging each send; the SDK's
own retries are off. If the entry cannot be written, the request is not sent and the audit
pauses; if the client cannot be built, nothing is logged. An answer reused from stored outputs
sends nothing; a stored cloud answer that failed its quote or format check is not reused.

Which model labeled an item. Evidence ids come from content (assumption, record, stance,
quote), so a case that switches between cloud and local can produce the same item twice. The
row then names the model of the latest run that produced it, with that run's rationale; the
expert's reviews of that content carry over, as on any re-run, unless the claim itself was
reworded or given another type since: then the audit asks again (`core/review/reworded.py`).

Retention at Anthropic. Mabillon sends to the Claude API (`api.anthropic.com`) under the key the
expert saved, so Anthropic's terms for that key's organization apply. Read them rather than our summary:
[commercial data retention policy](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data),
[API and data retention, including zero data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention),
and the [Commercial Terms](https://www.anthropic.com/legal/commercial-terms) ("Anthropic may not
train models on Customer Content from Services"). Two points from those pages matter here.
Content flagged by Anthropic's trust and safety systems may be kept for up to 2 years even
under zero data retention. With structured outputs, only the JSON schema is cached; Mabillon's
schema is fixed and holds no case data. Zero data retention is arranged with Anthropic per
organization; Mabillon cannot turn it on.

## Not in scope
Acquisition or extraction, deleted-file recovery, broad artifact coverage, automatic
leader/follower labels, AI-written expert opinions, audio and video.
