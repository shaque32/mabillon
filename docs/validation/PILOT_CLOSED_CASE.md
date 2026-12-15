# Pilot closed-case comparison (protocol)

Status: **draft for Arsh's approval (2026-12-15). Not run with any examiner yet.**

Before a pilot examiner uses Mabillon on a live case, they run it on closed cases they already
worked, and we compare its verdicts with the answers they reached. This is how Mabillon's
verdicts meet real phone data for the first time. Everything below happens on the examiner's
computer, and the Mabillon team receives counts and kinds of problems, never case content.
With cloud AI on, the files still stay on the computer, but each model job's filled-in prompt
goes to the cloud AI provider under the examiner's opt-in at case setup, which attests that the
order allows it: for stance labels the assumption, the record, nearby messages, the claim and a
group chat's member list; for the other jobs (such as assumption filling, which sends the
affidavit paragraph) the text their signed prompts name (CLAUDE.md, Data safety). "On this computer"
sends nothing out.

**What it is not.** The examiner's answers are expert opinion, not ground truth, and the cases
are a handful from one examiner. A result is never called validation and is never quoted
outside the pilot without Arsh's written OK.

## 1. Which cases
- Closed: no pending proceeding or appeal the examiner knows of.
- The examiner still has the phone files, the government's document making the claims (an
  affidavit, complaint or report), and their own finished work on it.
- The examiner confirms that the protective order or engagement terms let them process the
  material with a tool on their own computer. Cloud AI only where the order allows it and the
  case does not concern sexual material or conduct involving a minor or someone presented as
  one, CSAM included (CLAUDE.md, Data safety); otherwise "On this computer".
- Proposed: at least 3 cases and at least 60 claims in all, at least one from a UFDR.

## 2. Steps (examiner)
1. **Import check first.** Follow `docs/PILOT_ONBOARDING.md` (the `ufdr-check` and count
   comparison steps). If the counts disagree with the source tool, stop: that is an import
   finding, reported as one, and the case is not audited.
2. **Fix the claim list.** Add the government's document. Every claim it makes about the phone
   evidence is in the list: you may split a claim in two or correct its wording to match the
   document, but never drop one because it looks hard. Claims you cannot answer stay in, marked
   Not examined in step 3. Do not run the audit.
3. **Write your answer sheet before any verdict exists.** Copy `answer-sheet-template.csv`
   (section 5) to `answers.csv`. For each claim give Supported, Contradicted, Unproven or Not examined, from your
   earlier report and notes (you may re-read the records; never Mabillon's output), how sure you
   are (certain or judgment call), and for Supported or Contradicted the records you relied on,
   in your own tool's terms. The sheet stays on your computer.
4. **Seal it.** Compute its SHA-256 (`shasum -a 256 answers.csv` on a Mac,
   `Get-FileHash answers.csv -Algorithm SHA256` on Windows) and send only the hash, the claim
   count and the date to the team by the agreed route. The team records when it arrived. This
   shows the answers came before the run. `answers.csv` is never opened for editing again. A
   correction is a whole new sheet (for example `answers-2.csv`), sealed the same way before
   the run; the latest sheet sealed before the run is the active sheet, and both hashes are
   reported. Steps 5 and 6 use the active sheet.
5. **Run the audit** with its defaults. Make `comparison.csv`: a copy of the active sheet's rows
   with `comparison-template.csv`'s four extra columns, and work only there. Before reviewing anything,
   write Mabillon's verdict for each claim in `mabillon_unreviewed` (from the Claims page or the
   report). Record Supported, Contradicted, Unproven or `no verdict`: "Support found: do you
   agree?", "Contradiction found, confirm to finalize" and "Unproven (rules not written yet)"
   are recorded as Unproven until you act on them, and a claim with no verdict ("Not audited",
   "Labeling incomplete", or a run that stopped) is recorded as `no verdict`, which every
   measure counts as Unproven.
   Then review as you normally would, and write the verdicts after your review in
   `mabillon_after_review`, by the same mapping. Note your review time.
6. **Check the seal.** Hash the active sheet (and any earlier sealed sheet) again and report
   whether each still matches the hash you sent. A mismatch is reported, and that case's result is not counted.
7. **Look again at every disagreement** where either side said Supported or Contradicted and the
   other did not agree. Mark each: (a) Mabillon was wrong, (b) my earlier answer was wrong, or
   (c) both readings are defensible. For (a), describe the kind of problem without content (for
   example "sender read wrong in a group chat", "time zone", "wrong record cited").
8. **Count and send** (section 4), with the pilot feedback form (`docs/PILOT_FEEDBACK_FORM.md`).

## 3. Measures and stop rules (fixed before any case is run)
Every claim in the list is scored. Counted from the unreviewed verdicts (the comparison that is
not circular), and reported again after review. "Not examined" claims are left out of every
rate, counted, and reported beside the result. They are still checked: a Supported or
Contradicted from Mabillon on a Not examined claim is looked at in step 7, and if it is
confirmed wrong it is a confirmed (a) and the stop rule applies.

| Measure | Over | Rule |
| --- | --- | --- |
| False Supported | claims the examiner did not answer Supported (Not examined included for the stop rule only) | **any confirmed (a): stop** |
| False Contradicted | claims the examiner did not answer Contradicted (Not examined included for the stop rule only) | **any confirmed (a): stop** |
| Decided recall | claims the examiner answered Supported or Contradicted | reported with its interval |
| Agreement, beside the always-Unproven baseline | all answered claims | reported |
| Disagreements by category (a), (b), (c) and by kind | | reported; (c) never counts for Mabillon |
| Review time, against the examiner's estimate for the case without Mabillon | | reported |

**Stop** means: live use waits; the team finds the cause from the kind description and, where
possible, a synthetic case that reproduces it; the fix ships in a new version. A retest of
that case reuses its original sealed sheet (never a new one) and shows the fix works; it is
reported apart and does not count toward the gate below, because the case is no longer blind.
The gate is met only on fresh closed cases with their own sealed sheets. Each stop and its fix
are reported in the changelog.

**Live use may start** after at least 60 answered claims with 0 confirmed false Supported and 0
confirmed false Contradicted, unreviewed. Even then, 0 of about 40 not-Supported claims still
allows a false Supported rate of up to about 9% (Wilson 95% upper bound): a clean result is a
gate, not an error rate.

## 4. What the team receives (and never receives)
Receives: each sealed hash, its date, which one was active, and whether each still matched
after the run; per case, the 4 by 4 tables (examiner answer: Supported, Contradicted,
Unproven, Not examined; by Mabillon verdict: Supported, Contradicted, Unproven, no verdict),
unreviewed and after review; the not-examined count; disagreements by category and
kind; review time; Mabillon version, rule version and model mode; the feedback form.
Never: claim text, records, names, numbers, quotes, screenshots, the answer sheet, the case
database or the report. A screen share showing evidence is not part of this protocol.

## 5. Sheets
- `answer-sheet-template.csv` (sealed before the run): `para_no, claim_id, examiner_answer,
  confidence, examiner_records`. Answers use the words Supported, Contradicted, Unproven, Not
  examined; confidence is certain or judgment call.
- `comparison-template.csv` (filled after the run, in a copy): the same five columns, then
  `mabillon_unreviewed, mabillon_after_review, disagreement_category, problem_kind`. Mabillon
  verdicts use Supported, Contradicted, Unproven or no verdict (step 5).
