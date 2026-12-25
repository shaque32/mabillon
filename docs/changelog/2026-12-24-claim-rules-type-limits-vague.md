## 2026-12-24: Code rules for a proposed claim's type, dropped limits and vague wording (#383)
- Changed: three checks by code on what the model proposes, after the claim extraction checks of
  2026-12-15 and 2026-12-24 failed bars B3, B4 and G1. None changes a claim's words. (1)
  `core/claims/safe_type.py` (1.2.0): a communication, timing or count claim that rests on something
  outside the phone's records (an event in the world, a place, an act, who a person is, what words
  meant) is stored as event, identity, content meaning, role or absence, never the other way. It
  keeps its type only when every lower-case word outside quotes is on a closed list of record, time
  and grammar words, so a word nobody thought of moves it. Any word for deleting, erasing, removing,
  wiping or taking back a message always moves it, and so does a name in capitals after "from" or
  "in" once the claim says who reached whom ("called REYES from Newark"), unless it is an app, a
  phone, a label or a language. A time counted from an event the document itself names as a label
  (`the "SEARCH"`) keeps its type, since the audit makes any event it cannot read a core assumption
  for a person (`core/audit/assumption_filler.py`); a timing claim that is only a count of whole
  days from such a label still moves. The model's raw answer stays in the model calls, and the
  `claims.proposed` audit entry gains `retyped` (claim, from, to, words) and `type_rules_version`.
  Set up says what changed and why, and one button sets the model's type back: logged as
  `claim.type` under the expert's name, only for a claim code retyped, once, refused while an audit
  runs; after an audit the case asks for a new one. `verify-bundle` accepts that logged change and
  no other, and the report says "The claim type changed after this audit" (report 0.54.0). (2)
  `core/claims/limits.py`: a proposed claim that drops a limit of the sentence it came from (about,
  at least, only, not, none of, according to, the period or app of an absence), or adds a "not",
  "only", "at least", "exactly" or "at most" that its paragraph does not have, is marked on Set up
  with the words. So is a claim that quotes part of a message when the rest holds a "not", "never",
  "only", "if" or the like (the paragraph quotes "i did not take it", the claim "take it"), also when the
  message is only interrupted ("I will," he wrote, "never pay you") or the same words are another whole
  message there, with the
  whole message. (3) `core/claims/guard.py` 1.2.0: every claim type; words that point outside the
  claim ("row 5 of Table 1", "that number", "later that night"); a clock time, telephone number or
  account is an anchor only with a date. "Accept all" leaves (2) and (3) for one-by-one decisions,
  as it does an unwritten name. Several marks on one claim show as a list, and a claim that names no
  record now says so in its own row.
- Where: PR #NNN, in place of #383
- Verified: tests/test_claim_safe_type.py, test_claim_type_events.py, test_claim_type_back.py,
  test_claim_deleted_count.py, test_claim_limits.py, test_claim_guard.py, test_claims_left_out.py,
  test_start_case.py, test_screen_log_words.py. Counted on the stored, graded proposals (no model
  call). Unsafe types, before these rules and now: 25 and 16, now 0 and 0 (2026-12-24 set, d1-d6,
  pass 1 and pass 2; d6 has no pass 2); 52, 55 and 12, now 1, 5 and 0 (2026-12-15 set, case01 and
  case03-06, pass 1 and pass 2, and x4). Safe claims also moved: 12 of 143 and 7 of 113; 15 of 205,
  17 of 195 and 3 of 59. Gold communication, timing and count claims moved: 21 of 227, 2 of them
  labeled supported. Lost limits marked: 4 of 4 and 4 of 4; 12 of 20, 8 of 13 and 18 of 19; good
  claims also marked 17 of 386, 13 of 314, 6 of 419, 5 of 414 and 9 of 131. Vague communication and
  timing claims held: 14 of 14 and 11 of 12 (7 and 4 before), 72 of 80, 66 of 75 and 13 of 19. Gold
  communication and timing claims held: 7 of 98 (d1-d6), 0 of 28 (x4), 6 of 47 (case03-06). Good
  proposals that wait for a one-by-one decision: 47 of 349 and 37 of 282; 50 of 313, 48 of 318 and
  23 of 90 (unwritten names not counted). Planted errors, from real sentences: of 1,721 claims with
  a limit dropped, changed or added, 117 got no limit mark and 87 passed "Accept all" (819 and 618
  with the first version). Of 9,833 claims given an added event, place, person, act or meaning, none
  keeps its type. Claims written for this test by sessions that saw no code, 100 unsafe and 100 safe
  in each set, each set run once unseen: set 1 moved 99 unsafe and 36 safe, set 2 moved 98 and 23,
  and after widening the list set 3 moved 98 and 10 (bars: at least 95, at most 10). After set 3 a
  few words were added. The overseer then ran a set of its own (40 unsafe, 30 safe): 37 and 1 moved.
  Its three misses are fixed, no unseen set has been run since, and with 88 matching messages in the
  file a claim that someone deleted 88 messages stays Unproven, as an event and as a count. Quotes
  cut from a longer message: 2 of the 1,842 stored proposals, both one message ("not home rn," and then
  "im outside.") read as the end of another; of 414 made from the stored
  paragraphs' messages by leaving out the listed word, 413 are marked (the other quotes "K.", read
  as a label). The counts on the graded sets show no regression, not a rate for new documents. Full
  tests: 17,695 passed. `make eval`: identical to main at 67dca15. Cloud container, 2026-12-24.
- Open: a moved claim has no count check and no checks-alone support until the examiner sets it
  back. Not caught by the type rule: who used a phone when the claim only names it ("texted the
  COURIER from the BURNER"), a role written in capitals, and a place in capitals in a claim that
  names one side only ("received a call from Newark"), a place that shares a word with an app, a
  language or a phone ("Signal Hill", "Spanish Harlem", "Phone Booth Plaza"), a road or street
  address ("I-95", "14 Birch Ave."), "near Weston", and "that no longer exist on the device"; with
  88 matching messages the audit still left six such place wordings Unproven (overseer's check).
  "Recovered fourteen deleted messages" moves too, though the report can show it. About one safe
  claim in ten written in words off the list moves and needs the examiner. Not marked: a dropped
  "first", "last", "missed" or "outgoing", a split claim that drops its sentence's period, and a
  vague name for a thing in the world ("the second controlled purchase"), and a cut quote whose
  missing words change it without one of the listed words. The share of vague proposals itself is
  unchanged; that is the prompt's job.
- Affects: capabilities
- Status doc: pending: in "Report version", change the number on main to "0.54.0 on main" and add
  "0.54.0 a claim whose type the examiner set back after the audit says so"; in "Other versions
  (main)", change "claim proposal guard 1.1.0
  (`core/claims/guard.py`, #301)" to "claim proposal guard 1.2.0 (`core/claims/guard.py`), claim
  type rules 1.2.0 (`core/claims/safe_type.py`)"; in the "4. Claims" row, replace the sentence
  starting "\"Accept all\" leaves" with "Code moves a communication, timing or count proposal that
  rests on something outside the phone's records to a type checks alone cannot support, logged
  and shown, and the examiner can set the model's type back in one logged step
  (`core/claims/safe_type.py`). \"Accept all\" leaves for one-by-one decisions a proposal
  that does not say which record it means (`core/claims/guard.py`), leaves out or changes a limit
  of its paragraph (`core/claims/limits.py`), or writes a name its paragraph does not"; in "Claim
  proposal.", replace "Since #301, \"Accept all\" leaves communication and timing proposals with no
  quote, clock time, telephone number, account or file name for one-by-one decisions
  (`core/claims/guard.py`)" with "\"Accept all\" leaves proposals that do not say which record they
  mean, or that drop a limit of their paragraph, for one-by-one decisions
  (`core/claims/guard.py` 1.2.0, `core/claims/limits.py`)".
