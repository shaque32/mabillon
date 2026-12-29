## 2026-12-24: The day an earlier paragraph gives is built and switched off; "Not covered" lists words that point back
- Changed: claims prompt v1.2, the days prompt v1.0 and the links prompt v1.0 (eval only) are
  signed: Arsh approved their exact text, the privacy wording of then and one paid re-test
  on 2026-12-25. By code alone:
  - "Not covered" on Set up lists the paragraphs whose claims use words that stand for something
    said earlier ("VOSS's number", "the day VOSS reported"; `core/claims/back.py`). It holds no
    claim back.
  - Proposal reads the document once for a job, not again for each paragraph (`whole_document` in
    `core/claims/propose.py`): a made document of 1,000 pages takes 15 seconds beside the model's
    time (cloud container, 2026-12-24). Before, it was not through after six minutes.
  - "Row 2" counted by the model is allowed when that line of the table holds the claim's times; a
    claim that opens "Table 2 lists" or "sets out" is kept, marked as pointing to a table, and left
    out of Accept all; "ROSS's number, (555) 555-0118" makes a claim one about identity (type rules
    1.3.0).
  Built with the signed days prompt, and SWITCHED OFF in the app (`ON` in `core/claims/days.py`,
  2026-12-29; why is in the entry of 2026-12-25 for #396). No such request is sent and no day is
  taken from it:
  - Many paragraphs give a time and no date. `core/claims/days.py` sends the case's cloud model the
    whole document once and asks which earlier paragraph writes the day. Code keeps an answer only
    when the date stands there word for word as one calendar day, the paragraph writes none, and the
    words that tie them are its own. A date like 2/3/2026 is refused: day and month could be
    swapped. A day written without its year gets none.
  - On, by code: `core/claims/places.py` finds a cited table row or paragraph. What is found goes
    beside the paragraph. A claim may take from it only what stands there. Set up shows it under
    the claim with its paragraph, and "Accept all" leaves the claim to the examiner.
  - Off with it: a failed days call does not stop the proposal: it goes on without days, and its end says so.
    A document too long for the call (over 600,000 characters, or over 600 paragraphs without a
    date) is not sent for days, and "prompt is too long" from the API counts as failed. A key,
    credit, rate or network failure still pauses. The call may take 10 minutes, not 2.
  - Off: `core/claims/links.py` names the earlier sentence words such as "his number" mean. It missed
    its bar, so the app never creates it and has no setting for it. Only the eval may run it.
  - Eval: `eval/probe/claim_extraction.py` 1.1.0 proposes a fresh document as a cloud case, records
    each prompt's sha256, and can run a second arm with links (`--links-from`), for information only.
    The next re-measure's eight PDFs are allowed by hash.
  - Privacy wording: `docs/SECURITY_PRIVACY.md`, the explanation of Fast on Set up and
    `site/privacy.html` say that each paragraph is sent on its own with the earlier sentences or
    table rows it cites. Arsh approved it on 2026-12-29, in place of the wording of 2026-12-25 for the
    days call, which is off.
- Where: PR #396, in place of #385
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
- Open: prompts v1.2 and days have not run on claude-opus-5-5 (one paid re-test follows), and v1.2
  has not been tried on the local model. The replacement for the dropped full-stop quotes is a pull
  request of its own; the coverage above was measured with that step in. Affidavits that
  name a phone or person once and refer back later will still get claims with a gap.
- Affects: capabilities; customer-facing privacy wording. Privacy: a paragraph now goes with the
  earlier sentences or table rows it cites, from the same document; no request holds the whole document
- Status doc: pending: in the claim proposal entry add "'Not covered' also lists paragraphs whose
  claims point back to something said earlier without naming it (code only)." In "Signed prompts on
  main", change claims v1.1 to "claims v1.2 (signed 2026-12-25, #385)" and add "claim days v1.0
  (signed 2026-12-25, switched off in the app since 2026-12-29, #396)", with "no result on the
  product's model yet".
