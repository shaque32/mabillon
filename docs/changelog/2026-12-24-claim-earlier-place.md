## 2026-12-24: Claim proposal can send the day an earlier paragraph gives; "Not covered" lists words that point back
- Changed: some of this works now, some waits for signed prompts. Now:
  - "Not covered" on Set up lists the paragraphs whose claims use words that stand for something
    said earlier ("VOSS's number", "the day VOSS reported"; `core/claims/back.py`). It holds no
    claim back.
  - Proposal reads the document once for a job, not again for each paragraph (`whole_document` in
    `core/claims/propose.py`): a made document of 1,000 pages takes 15 seconds beside the model's
    time (cloud container, 2026-12-24). Before, it was not through after six minutes.
  - "Row 2" counted by the model is allowed when that line of the table holds the claim's times; a
    claim that only says what a table lists is dropped, and listed as left out; "ROSS's number,
    (555) 555-0118" makes a claim one about identity (type rules 1.3.0).
  Once claims prompt v1.2 and the days prompt are signed (they are not in this PR, so none of
  this runs yet):
  - Many paragraphs give a time and no date. `core/claims/days.py` sends the case's cloud model the
    whole document once and asks which earlier paragraph writes the day. Code keeps an answer only
    when the date stands there word for word as one calendar day, the paragraph writes none, and the
    words that tie them are its own. A date like 2/3/2026 is refused: day and month could be
    swapped. A day written without its year gets none.
  - `core/claims/places.py` (code) also finds a cited table row or paragraph. What is found goes
    beside the paragraph. A claim may take from it only what stands there. Set up shows it under
    the claim with its paragraph, and "Accept all" leaves the claim to the examiner.
  - A failed days call does not stop the proposal: it goes on without days, and its end says so.
    A document too long for the call (over 600,000 characters, or over 600 paragraphs without a
    date) is not sent for days, and "prompt is too long" from the API counts as failed. A key,
    credit, rate or network failure still pauses. The call may take 10 minutes, not 2.
  - Off: `core/claims/links.py` names the earlier sentence words such as "his number" mean. It missed
    its bar, so the app never creates it and has no setting for it. Only the eval may run it.
  - Eval: `eval/probe/claim_extraction.py` 1.1.0 proposes a fresh document as a cloud case, records
    each prompt's sha256, and can run a second arm with links (`--links-from`), for information only.
    The next re-measure's eight PDFs are allowed by hash.
- Where: branch claude/project-thread-hpp3hd-prompt
- Verified: with Claude Code stand-ins, not the product's model, and two blind graders:
  - Days, last unseen set: 0 wrong in 194 passages where no day may be taken, 0 wrong among 91
    given, 65 of 70 found. An earlier set failed (1 wrong of 102, and 16 of 27 years from a code step
    that is now deleted). Both sets: 1 wrong of 193 given, upper 95% limit 2.4%.
  - Links, same set: 1 wrong of 267 (bar 0), 66 of 67 found.
  - 11 development documents, 528 claims to find: 91.3% found with days and without links, 97.2%
    with both; the lowest document 70% and 92%. Of 681 claims proposed there with both on, none had
    a wrong date.
  - The new list names 21 of the 29 misses in the two lowest documents, on which it was also
    written, and 3 more were already listed as left out. Of 19 paragraphs it lists in all 11, 4 had
    nothing missing.
  - $0 replay of 1,842 stored answers to the signed v1.1: the same claims and types as #384, 16
    dropped, each for a full stop or comma inside a closing quote mark (as on main).
- Open: prompts v1.2 and days are unsigned and have not run on claude-opus-5-5. Affidavits that
  name a phone or person once and refer back later will still get claims with a gap.
- Affects: capabilities now; privacy once signed (a request then holds the whole document's text)
- Status doc: pending: in the claim proposal entry add "'Not covered' also lists paragraphs whose
  claims point back to something said earlier without naming it (code only)." In "Failure handling", after "Timeout 120 s", add "(600 s for the
  document's days call, once its prompt is signed)".
