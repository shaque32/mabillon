## 2026-12-29: The examiner's decisions on a claim's parts reach the verdict
- Changed: rules and contracts 0.12.0 (signed by Arsh, 2026-12-29; the diff word for word, but two
  docstring paragraphs rewrapped) and the signed CLAUDE.md lines on the claim search. The search
  proposes what the records show for each part of a claim; now a person's decision on each part can
  make the claim Supported or Contradicted. Off with the claim search (#377): a case whose claims
  were never searched decides as before.
  - A claim is Supported through its parts only when a person accepted every one and rule 5b's other
    conditions hold, and Contradicted when a person accepted a part that differs and rule 5a's hold.
    No proposal does either by itself.
  - On the claim page the examiner accepts or rejects each part, takes a decision back, or records
    their own finding with a reason and the record it rests on. An open part has no Accept, and
    the code that records a decision refuses one: only the examiner's own finding settles it. When accepted parts rest on records nothing links, the page
    asks once whether they are about the same event. A part that waits for an identity link or a
    phone's time zone says so and links to that page; accepting a part never confirms either.
  - The card, "What the AI found for this claim", never tells the AI's reading as a fact: a part
    says "The AI reads this as shown" or "The AI reads this as different" until the examiner accepts
    it, then "The records show this. Accepted by" and their name. It asks the examiner to check who
    did it, every number and every "not", since Mabillon's own checks do not catch every misreading.
    Each part has its records beside it, and there is no way to accept several parts at once.
  - The verdict is re-run only when a decision changes one. Each re-run logs the parts the rules
    read (`claim_search.parts`, `core/audit/parts_of_claim.py` 0.1.0): searches run again, cited
    records hashed, code's checks run again. A decision is tied to a hash of the claim, the part and
    its records, and does not carry over to a part that changed.
  - The rules read counsel's Accept as counsel_reviewed, never confirmed, and an expert's decision
    overrides it. The app takes decisions on parts from a named expert only.
  - A case on the local model is refused by code (`claim_search.create`), and the local model is
    never loaded for this step: its window has no room for the prompt.
  - Report 0.66.0 lists each part, its records or searches, what was found, who decided it and their
    reason. Bundle 1.8.0 has a "claim parts" check, and always holds the parts the latest verdicts
    read, decided or not, with the text of the records they cite, also without `--include records`.
    The list the examiner confirms before an export, and `METHOD.md`, say so and count the parts
    accepted, rejected, settled by the examiner's own finding and not decided.
  - The invariants refuse a verdict that cites a part no person accepted.
  - A full audit asks the search again and keeps the decisions on parts that come back the same.
    Its verdicts do not read them, so such a claim says "The last verdict run did not read what was
    decided on its parts. Re-run verdicts." instead of standing Unproven as if up to date.
  - Checker 0.14.0: "differs" is refused where the message asks the same in the same words and gives
    the same single number ("told NOOR to meet at 5" for "meet me at 5" or "meet me at 5 p.m."), so
    accepting it cannot make a true claim Contradicted. "5:30", "5 or 6" and "after 5" still differ.
    A number that the message has only with a word on it ("after 5", "5 or 6", "at least 5", "5
    lamps" for "$5") no longer shows the bare one. Four closed lists (`claim_undone.py`) refuse
    "shown" for a message that leaves the act undone ("I almost lost it"), gives another half of the
    day or rate, has two names or amounts the other way round, or whose writer will do it themselves.
  - With no parts, rules 0.12.0 differs from 0.11.0 in one way: a claim whose open "complicates"
    label rule 3d' set aside, although a person had accepted a record its count does not name, is
    Unproven again. One untrue reason line under rule 3c is corrected.
  - The page and the report print the claim's words in a rule's reason as the document has them. The
    rules write a part as Python does, so words with both an apostrophe and a quotation mark came
    out with a backslash. Found by the citation checker on a practice phone, 2026-12-31
    (`core/report/names.py`). The stored reasons and the signed rules are unchanged.
  - Four faults in the text signed on 2026-12-29, found by our own review and corrected before any
    release (rules stay 0.12.0): a model's "complicates" label that rule 3d' sets aside for code
    checks now stands against a claim carried by its parts, where rule 5b said Supported, the
    invariants refused it and the re-run of every verdict stopped; a role with a number after it
    ("HAULER1") and a name in capitals with an accent, in another alphabet, "McDONALD" or initials
    is asked about like any other; and a phone whose file writes its zone in words Mabillon cannot
    read is settled once an expert gives the zone.
  - The report takes a part's finding from the decision on it, not from the verdict, which an
    override may have changed, and names the record an expert put under their own finding. A
    decision taken back on a part the verdict cites marks the claim "Not current", also when the
    verdict stays the same. A part whose decision no longer counts says that it needs a new one.
- Where: PR #377 (its second part)
- Verified: `tests/contract/test_rules_0120.py`, `tests/contract/test_rules_0120_break.py`,
  `tests/contract/test_part_people.py`, `tests/contract/test_part_zones.py` and
  `tests/test_parts_of_claim.py`: on synthetic case01 with scripted answers, a claim turns Supported
  only after every part is accepted, goes back when one is taken back, and its bundles verify in
  four scopes; forged parts and decisions fail the check. The parts the app builds from the 1,384
  stored practice answers that code let through (4,922 parts) are those of the version the rules
  were tested with, without a difference (2026-12-29, Linux cloud container, no model run).
  Its two changes to the checker change none of the 1,500 stored practice answers (2026-12-30, Linux cloud
  container, no model run; `tests/test_claim_marks.py`, `tests/test_claim_undone.py`).
  One fresh reader (Opus 5.6, 2026-12-30, before the four lists) made up 160 wrong answers on
  numbers, denials and who did what: code alone let 103 through, 95 of them plainly wrong, and
  refused 3 of 51 right ones. With the lists, made with those answers in hand, 73 of the 160 pass
  and no more right ones are refused. So code alone stops about half of such answers at best: the
  person who reads the message beside each part is the check that counts.
- Open: adding a person to the case after a part was accepted changes what the part waits for, so it
  has to be decided again; the page says so. The checker leaves "$250" open beside "250 pls". A name
  in ordinary letters that the case does not know ("Toby") is not asked about. The rules' stored
  reason says "rests on no record" of a part an expert settled by their own word, also where they
  named a record. No real model has run the claim search in the app, and no unseen claim has tested
  it with an examiner's decisions. Outside the app an examiner who accepted every proposal on the
  practice claims got 0 wrong of 587 but one disclosed claim, whose key rests on a log outside the
  phone (development data, no claim to customers). The setup page must name the claim search before
  any case turns it on. Confirming an identity link after the audit still marks every claim "Not
  current" until a full audit.
- Affects: capabilities (none while the claim search is off)
- Status doc: pending: section 3, row 11 and the table of outcomes, "rules 0.8.1" becomes "rules
  0.12.0" and SUPPORTED gains "or, where the claim search answered it, every part shown and accepted
  by a person (rule 5b, off)", CONTRADICTED gains "or a part that differs, accepted by a person
  (rule 5a, off)"; row 14, report 0.66.0; section 8, the claim search bullet's "and no
  verdict reads it" becomes "and rule 5 reads only what a person decided".
