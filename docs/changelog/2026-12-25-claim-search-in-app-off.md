## 2026-12-25: Claim search in the app, off, with its prompt unsigned (#377)
- Changed: a step that searches the records for each claim the rules leave Unproven and proposes,
  part by part, what they show (`core/audit/claim_search.py` 0.3.0, on
  `core/audit/record_search.py` 0.7.0 and `core/audit/claim_answer.py` 0.6.1). It runs after the
  audit, on the case's model, in rounds: the model asks for up to 8 searches, code runs them and
  prints what they find, and the model answers with the claim's own words in parts, each called
  shown, differs, confirm or open, with record ids, exact quotes and searches. At most 8 rounds;
  one more try after a refused or unusable reply; then no answer.
  - Code checks every answer and only refuses. Every claim word is in a part, each quote is in its
    record, and each search finds the same number of records again. In a part called shown or
    confirm, a clock time, day, phone number, call length and quoted word must fit the records it
    rests on. A part stays open when it says what somebody meant or whose an account is, that
    people spoke when only calls are cited, that there was none without a period the claim names
    end to end, or who wrote while a message says somebody else was using the phone or account.
    A count called shown must be one its searches or records make up, and a record that went the
    other way does not show who called or wrote.
    A part called shown is refused when the cited record names another app, direction, sender,
    weekday or kind of call than the claim; a part called differs, when another record between the
    same two sides fits the claimed day and minute.
    Words the model quotes in its reason must be in the claim, a cited record or something it read.
  - Claims and records stand in the prompt between lines with a random marker that no text in them
    can hold. Tests plant instructions in a message, a contact's name, an attachment's name, a chat's
    title, a source file's name and a claim.
  - It writes no evidence item, assumption or verdict. Each round is logged (`claim_search.round`),
    then the answer (`claim_search.answer`). `mabillon verify-bundle` runs the searches and checks
    again on the stored replies with no model. A bundle without the phone's other records leaves
    these entries out.
  - The claim page has a card, "What the records show for this claim", with Accept and Reject for each
    part (`claim_search.accept`, `claim_search.reject`). A decision is tied to a hash of the part and
    its records, and does not change the verdict. The report prints nothing new.
  - The Audit progress page counts the claims searched, and Stop ends the search after the claim in
    hand. The audit is complete by then: a stop, a cloud pause or an error in this step leaves every
    verdict, and the line on the page says so.
  - On an untested claim's page, "No record was searched for this claim" (the other change in this
    PR) gives way to a link to the card once the search looked for it.
  - Off: `Components.claim_search` is None, nothing in the app or `mabillon audit` sets it, and it
    cannot load its prompt until a signed copy is in `core/audit/prompts/`. The draft is
    `docs/prompts/claim_search_v1.md`.
- Where: PR #377
- Verified: `tests/test_claim_search.py` (synthetic case01) and `tests/test_claim_search_checks.py`
  (a small made-up case; each check with an answer it refuses and one it lets through),
  `tests/test_claim_search_wrong_details.py`, `tests/test_claim_search_wordings.py` and
  `tests/test_claim_search_hostile.py` (broken replies and records), scripted
  models only. With the step off, a case01 audit's whole database as SQL, report and three bundles
  (whole case, default, records and prompts) were byte for byte those of main `55df6292` (fixed
  clock and build label; Linux cloud container, 2026-12-25). The claim and progress pages were
  looked at in Chromium at desktop and phone width with scripted answers.
  Practice runs outside the app, 2026-12-25, Opus 5.5 in Claude Code sessions, are development data
  the search was tuned on and no claim to customers. On 587 claims, 0 wrong shown and 1 wrong
  differs (disclosed); right on 84% of 265 answerable claims on real phones and 76% of 122 synthetic
  ones. On two sets of 120 new claims written by agents: 0 wrong; right on 81 and on 76 of 90
  answerable ones. A second agent confirmed the second set's keys; no person did. After that run,
  three needless refusals were fixed (0.6.0 to 0.6.1); every stored answer still passes.
- Open: the prompt, the CLAUDE.md agent line and the privacy text need Arsh's signature, and a blind
  run on 400 unseen claims comes first. No real model has run the step in the app, so its quality
  there is unverified. A cloud request would carry search results: names, numbers, record ids (which
  hold the record's place in its file) and file names, more than the other steps send. The local
  model at its 8,192-token window has no room for this prompt: on synthetic case01 the step ends all
  20 claims with "no room" and asks it nothing, so today only a cloud case could use it.
- Affects: none while off (capabilities and privacy once signed and turned on)
- Status doc: pending: section 8, after the "Testability step" bullet and its go/no-go bullet, add
  the bullet "**Claim search (built, off, prompt unsigned):** after an audit the case's model
  searches the records for each claim the rules leave Unproven and proposes what they show, part by
  part; code checks each answer, an examiner accepts or rejects each part on the claim page, and no
  verdict reads it (`core/audit/claim_search.py` 0.3.0). Nothing in the app or `mabillon audit` turns
  it on (#377)." Section 9, add at the end of the numbered list "**The claim search has not been run
  with a real model in the app.** At 8,192 tokens the local model has no room for its prompt, so
  the step gives a local case no answer (#377)."
