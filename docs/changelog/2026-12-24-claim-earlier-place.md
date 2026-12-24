## 2026-12-24: Claim proposal can send the one earlier place a paragraph points to
- Changed: a paragraph can leave out its date ("At 4:04 p.m."), or cite a table row or an earlier
  paragraph. `core/claims/places.py` (code, before the call) picks at most one earlier place that
  gives it, and picks none when two could be meant. It is sent only when the claims prompt has a
  `{place}` slot. The signed v1.1 has none, so nothing is sent and nothing changes until v1.2 is
  signed. A claim may use dates, names and numbers from the place exactly as written, and may quote
  a cited row or paragraph but not a sentence sent for its date. Set up marks such a claim ("Date
  taken from paragraph 5") with the sentence, and "Accept all" leaves it to the examiner. The
  `claims.proposed` audit-log entry says where the place stands; its words are in the logged prompt.
- Where: local only (branch local/prompt-v12)
- Verified: `tests/test_claim_places.py`, `tests/test_claim_places_sent.py` and one page test.
  With v1.1, a $0 replay of the stored answers of 2026-12-15 and 2026-12-24 gives the same
  prompts, claims and drops as before (1,772 kept). 17 of 345 paragraphs of d1-d6, x4a, x4b and
  case03-06 (development data) get a place. With each paragraph's own date hidden, a day was
  picked for 2 of 64, both right. `make eval` not run on this branch.
- Open: prompt v1.2 is not signed and has not been run on any model; the picks have not been judged
  blind. No place for a day named by an event the document does not define, for a night, for "the
  next day", or for several cited messages. A paragraph with no date takes the day of the one just
  before it when its times go on within an hour, which is an inference.
- Affects: capabilities, privacy (once v1.2 is signed)
- Status doc: pending: once claims prompt v1.2 is signed, in the claim proposal entry add "Claim
  proposal sends one paragraph and, when it leaves out a date or cites a table row or an earlier
  paragraph, the earlier sentences or rows that give it (picked by code); a claim that uses them is
  marked and left to the examiner."
