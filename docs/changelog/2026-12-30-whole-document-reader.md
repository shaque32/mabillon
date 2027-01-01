## 2026-12-30: A claim reader that reads the whole document, on for cases on Opus 5.6 (reader 1.0.0)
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
  - Switched on 2027-01-01 (Arsh) for a case on Claude Opus 5.6, the one model it was measured on through
    the app. A case on this computer or on another cloud model keeps the paragraph reader. Its eight prompts
    are signed (`core/audit/prompts/whole/`).
  - In such a case the full text of the government's document goes to Anthropic, in several requests. The
    attestation, the setup page, `docs/SECURITY_PRIVACY.md` and the site say so, in words Arsh signed. A case
    attested under the earlier words must choose again.
- Where: branch claude/project-thread-hpp3hd (PR #414), on top of #409. The app's default model on this branch
  is still Opus 5.5, so the reader starts to work once the model PR (#422) is in too.
- Verified: new tests; the whole suite runs in CI. Every test used synthetic documents the designer had not seen.
  Claims found under their own paragraph, bar 95%, **met in none**: three free tests on 2026-12-30 with Claude
  Code sessions on Opus 5.6, 94.1%, 94.1% and 85.0%; then one paid run through the app on Opus 5.6 on
  2026-12-31 (Mac, four documents, 188 claims, $4.47, 23 minutes), 70.2%. 55 of its 56 misses were list items
  or table rows that the key files under the sentence before them. Counting a claim found under another paragraph
  that states it: 97.7% in the third free test and 99.5% in the paid one; that count was set after two misses. In the
  paid run 1 of 290 suggestions was not stated by its paragraph, and there was no made-up fact, no wrong date and
  no request without an answer.
- Open: a topic that somebody asked about can come out as a plain fact (the one above), and nothing holds it
  back; "told us" can be written as "told the Task Force". Four short documents, by one writer whose others the designer knew, prove no rate. The
  paragraph reader, which other cases keep, found 62.1% in its last paid test (Opus 5.5) and is unmeasured on the local model.
- Affects: customer-facing claims: claim finding is a suggestion, never a full list; no percentage goes to
  customers. Privacy: the whole document is sent. Cost: about $0.80 to $1.40 a document in the paid run
- Status doc: pending: in section 7, "Claim proposal", add at the end: "In a case on Claude Opus 5.6 a reader
  that reads the whole document makes the suggestions (`core/claims/whole/`, reader 1.0.0, signed prompts); it has
  met its 95% bar in no test. Any other case keeps the paragraph reader. The app offers every proposed claim as a
  suggestion: it says that some can be missing and that the examiner reads the document." Where the page says that
  claim proposal sends one paragraph at a time: "sends the full text of the government document, in several requests".
