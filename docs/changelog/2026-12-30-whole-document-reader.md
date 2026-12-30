## 2026-12-30: A claim reader that reads the whole document, built in and switched off (reader 1.0.0)
- Changed: Claim proposal reads one paragraph at a time, and most of what it misses needs a date, an
  app or a person that stands in another paragraph. New in `core/claims/whole/`: the model reads the
  whole government document, writes the claims, two further readers check each claim's facts and look
  for what is missing, and a last one reads each claim without the document. Code holds every step:
  - A claim keeps only names, numbers, dates and quotes that its paragraph or the place it names has,
    word for word. A fact taken from another paragraph is stored with that place.
  - "Accept all" leaves every claim with such a fact for the examiner, and step 3 shows the place and
    its words beside the claim.
  - Where two readings do not agree, or a sentence gave no claim, step 3 lists the place ("Places to
    read yourself"). Lines set aside, such as headings, are listed too ("Set apart").
  - A payment, a contact's saved name, or a person the claim calls only "he" or "she" makes a
    communication, timing or count claim an event, so code checks alone never support it.
  - A paragraph or sentence cut by a page is read whole.
  - Each answer is stored as it comes. A reading that stops goes on from there.
  - Code compares the reader's lists with the document: a sentence that gave no claim and stands in no
    list is shown under "Sentences with no proposed claim".
  - Claims are offered as suggestions (Arsh, 2026-12-30), whichever reader made them. The claims step,
    Add a claim, the list of steps and `docs/METHODS.md` say that some can be missing and that the
    examiner reads the document. The step names, with their pages, the paragraphs no usable answer came
    for and those whose claims no second reading checked. Nothing enters the audit until the examiner
    accepts it, as before.
- Where: branch claude/project-thread-hpp3hd, on top of #409. **Off in the app**: `ON = False` in
  `core/claims/whole/job.py`, and its prompts are drafts (`docs/prompts/whole/`) that nobody has signed.
  With it off, claim proposal runs as before.
- Verified: 138 new tests; the whole suite except the tests named case02, which CI runs. `make eval`
  passes (gated case01 1.00, 0 false supported). Three locked tests on 2026-12-30 with Claude Code
  sessions on Opus 5.6 as readers and graders, on synthetic documents the designer had not seen. Claims
  found under their own paragraph: 94.1%, 94.1%, and through this code 85.0%, against a bar of 95%. The
  design has **not** met its bar. In the third, 97.7% were found when a claim under another paragraph
  that states it counts; that count was set after two misses. 3 of its 937 claims were not stated by
  their paragraph and 1 gap was not shown to the examiner. No made-up fact and no wrong date in any.
- Open: two of the three claims and the gap came from a table's last row read together with the
  paragraph after it; mended here with a test, not measured again. "Told us" can still be written as
  "told the Task Force". The app's own model, Opus 5.5, is unmeasured. Turning it on needs signed
  prompts and new privacy wording (the whole document is sent, not one paragraph). Time and cost for a
  document on Opus 5.5 are not measured.
- Affects: customer-facing claims: claim finding is a suggestion, never a full list. The reader itself
  affects nothing while it is off
- Status doc: pending: in section 7, "Claim proposal", add at the end: "A reader that reads the whole
  document (`core/claims/whole/`, reader 1.0.0) is in the code and switched off: its prompts are unsigned
  drafts and it has not met its bar. The app offers every proposed claim as a suggestion: it says that
  some can be missing and that the examiner reads the document."
