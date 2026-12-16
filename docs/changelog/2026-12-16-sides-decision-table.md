## 2026-12-16: One decision table for message and call sides; a record that contradicts itself stores no side (PR #325)
- Changed: Scored import check run 2 (main 404aa89) and its shapes baseline found two
  failure families (G2: 32 received messages on the three public Reader 7.48 packages stored
  outgoing because their `Status` says Sent while the chat marks another member as the owner's;
  G1: 2 a12 Instagram calls with Role General parties stored with the owner as callee) and
  further rows where the package contradicts itself but a definite side was stored (Wickr calls
  Incoming with the owner as From; Discord calls naming one id on both sides; imo messages whose
  sender is also in `To`). The overseer asked for one decision table instead of per-app fixes.
  New docs/ingest/sides.md holds it: every input that bears on sender, receivers, caller,
  callee and direction (direction columns read together, `Status` alone, the sender's owner
  marks across the record and its chat, a `To` with the owner's mark, the sender also a
  receiver; for calls the columns, owner marks on each side, one id on both sides, parties with
  no role) and the stored result for each, rows M1-M14 and C1-C12. When any two statements
  disagree the record is stored with direction unknown and no side, its accounts still recorded
  with no owner mark taken from it, and counted on the attention line (new counters
  `messages_direction_columns_disagree`, `messages_sender_also_receiver`,
  `messages_direction_disagrees_with_owner_marks`, `calls_owner_marks_disagree`,
  `calls_one_party_both_sides`, `calls_direction_disagrees_with_owner_marks`; flags listing the
  records). A direction only `Status` states counts only beside an owner mark saying the same,
  else unknown (`messages_direction_only_in_status`). A sender marked not the owner's makes an
  unstated direction incoming, and a From marked the owner's with no id makes it outgoing (both
  were lost). Parties with no From or To role are placed by the owner's mark and the direction
  (G1). Directions the phone's own accounts settle (rows M7, M11-M14) are decided again once
  every record is read, so where a record sits in the file never changes what is stored (a UFDR
  keeps those records in a temporary table of the import's connection while it reads, so memory
  still follows one batch). Every counter shows on the coverage with its count and every
  disagreeing or Status-alone record is listed to open, in each format (flags
  `direction_only_in_status`, `call_sides_disagree` now also for disagreeing call columns,
  `call_party_unattributed`). Importers: cellebrite 0.4.4, ufdr 0.4.4, axiom 0.3.4 (shared mapper
  `core/ingest/cellebrite_common.py`). ufdr-check 0.5.0 and the import check's
  eval/validation/import_rules.py (import_check 1.3.1, after #324's 1.3.0) are restated from the table, not from the importer.
- What G1 and G2 rows could do to a verdict (read in code on main 404aa89; the accuracy thread
  is tracing the three phones' claims, so unverified): a G2 row put a received message on the
  outgoing side with its true sender, so a check reading direction could count it among
  messages the phone sent; a G1 row put the owner as callee of a call the owner placed and
  dropped the other party, so a caller or count check over that call found no other side
  (count holds open on "calls with a party that name no other side"). After the change both
  hold no side: the sender check reports "no recorded sender" and stays inconclusive; message
  absences and counts hold open (`incomplete_beside`); call absences and "at most" counts need
  a full extraction, which a UFDR, Excel or AXIOM report is not; "exactly N" never carries a
  claim to supported by code alone (rule 3c'); "at least N" can only lose rows. No path found
  moves a verdict toward supported or contradicted. Cost (overseer, 2026-12-16): G2 under M4
  loses the written sender as well as the direction, so a13 D097 (gold contradicted) stays
  unproven; the accuracy thread had assumed "incoming".
- Where: branch claude/project-thread-xzej2k (draft PR #325)
- Verified: tests/test_sides_table.py imports all 120 message combinations (direction columns
  x sender marks x To mark x sender in To) and 135 call combinations (direction columns x
  roled, one id, or role-less parties x both sides' marks), each row M1-M14 and C1-C12 met;
  the stored values, ufdr-check (0 differences) and import_rules all equal the table, and each
  counter equals its rows. The run-2 shapes (G1, G2, Threema Status alone, imo, WhatsApp and
  Wickr From marked not the owner's, a From of only the owner's mark, Wickr and Discord calls,
  Instagram Status Unknown) rebuilt with synthetic ids store what the table says;
  tests/test_import_check.py plants G1 and G2 back into a clean import and the check reports
  party and direction wrong on each. The same records in file order and reversed (every
  message combination, owner marks on one record only, an SMS counterpart) store identical
  sides, directions and counts (fails without the settling step). One test per counter: each
  shows on the coverage with its count and its record listed; Excel rows too. Existing import tests updated where they assumed the old
  behavior (a `To` naming the sender kept as written; Type Outgoing beside Incoming call
  owner marks; a fixture placing an Outgoing PA row in Inbox). Claude review round 1 (8
  findings, each with a test that fails before the fix): an Incoming call with a status not
  read ("Established (Wi-Fi)") keeps its sides; ufdr-check reads a `To` of only the owner's mark
  as R, compares numbers as the importer does for M3, and does not check a direction an owner
  mark on another record settles; another owner id is no "no" on the phone's own messaging (an
  iMessage from the owner's Apple ID e-mail); copies held twice are compared on what each
  states when the direction waits on the owner; a top-level SMS naming no app is read as SMS;
  AXIOM counts every flagged row past the 50 listed. Round 2 (3 findings, each with a test
  that fails before): a second From's owner mark is another identifier's, not the sender's (it
  made the first From's message outgoing); ufdr-check reads every direction word the table
  names; a Status-only SMS with no From is grouped with its written To. Round 3 (4 fixed, each
  with a test that fails before): a top-level SMS whose direction is settled after the last
  record moves to the thread that direction gives (an emptied thread is taken out; the
  reverse-order test now compares threads); a copy waiting on the owner beside one stating its
  direction is listed as may be held twice when the two differ when read; "another id is the
  owner's" (O Other) is an inference that only makes a stated Sent disagree (M4) and no longer
  sets incoming by itself (M12 needs an explicit false); ufdr-check holds a UserAccount to its
  own app, as the importer does. Round 4 (4, each with a test that fails before): Excel and AXIOM
  read an owner mark on the sender's chat member as the sender's (O); the SMS copy key holds no
  thread, so a copy threaded apart when read is still compared; a RelatedModels copy differing
  only in a "not the owner" mark, or in a From or To of only a mark, is listed, not matched; a
  settled SMS takes the copies quoted in it to its new thread. Round 5 (1): copies waiting on the owner are also
  compared on their role-less parties, so two SMS to different numbers are never one copy.
  Round 6 (2): every top-level SMS copy is compared on its role-less parties (a received SMS
  stored with no side was matched to one sent to another number); a sender this record marks
  not the owner's that the phone's accounts hold as the owner's now disagrees (no side,
  `messages_owner_marks_disagree`, listed) instead of being stored outgoing. Round 7 (3; the
  overseer ruled on the first): IsPhoneOwner false sets incoming (M12) only where the owner is
  known for the app (a party of the record or its chat marked true, or a UserAccount for the
  app); else unknown, counted (`messages_not_owner_mark_without_known_owner`) and listed (M12').
  Cost: the shapes baseline's group D rows a13 WhatsApp `Chat[165]/Messages[1-4]` (4) and Wickr
  `Chat[135]/Messages[1]` (1) go unknown unless the package names the owner for that app
  (synthetic rebuilds of both shapes go unknown; counts on the public packages not run). With
  several Froms, a name-only sender takes only its own From's mark; held-twice SMS copies
  compare role-less parties without the owner's own, and parties that only add to one copy
  list the pair as may be held twice. Round 8 (1): "the owner known for the app" reads only a
  UserAccount, never an owner mark on another record's chat member (that had settled such a
  message incoming where ufdr-check and the import check say unknown). Round 9 (5): a record
  marking its sender not the owner's gives its other owner marks only once every record is read
  and only if the phone does not hold that sender as the owner's (M2; order-free); O Other for a
  sender named only by name; C5 and C6 read "marked not" only where the owner is known for the
  call's app (a party of the call marked true, or a UserAccount), as M12 (an incoming call whose
  callee alone is marked false, no UserAccount: kept as read, C7); the import check gives no
  outgoing alternative to a sender marked not the owner's; held-twice copies also compare
  whether the owner is named and the app. Round 10 (2): the M2 judgment counts every other
  record's waiting marks at once (two records naming each other's sender the owner's both stay
  M2 and mark no owner); ufdr-check compares a RelatedModels copy's IsPhoneOwner false and its
  mark-only parties, as the importer's copy key does. The overseer accepted the C5/C6 change
  (round 9) and its cost; a True mark stays a statement: an Incoming call from a party marked
  the owner's (a13 Wickr) is C5 with no side, pinned by a test. Round 11 (3): a copy waiting on
  the owner and one read with sides are listed as possibly held twice only if the parties one
  names are all among the other's; ufdr-check reads a copied chat's member marks (false, and
  members of only a mark) and an owner mark on a party naming no one, as the importer does.
  Round 12 (2, ufdr-check only): a name-only sender marked the owner's on another record is
  left unchecked, as one with an identifier; a chat message's own Participants never name the
  owner for it (the importer reads its chat's). Round 13 (1): two copies that both wait on the
  owner are dropped only when they state the same; differing only in marks (they may settle
  alike), they are listed as possibly held twice, never imported twice silently. Round 14
  (3): M8 (Status Received alone) is settled once every record is read, like M7: a receiver that is a known owner account (the sender none) corroborates it,
  as M13 does without a Status; a sender marked not the owner's corroborates it only where the
  owner is known for the app (M12's ruling), else unknown, counted and listed; ufdr-check reads
  a name-only chat member's owner mark. Round 15 (1, the last review round: the overseer moves
  the rest to run 3): M4 reads a sender marked false only where the owner is known for the app,
  as M12 and C6 do; with none known a stated Sent keeps its sides (M9), and Status Sent alone
  stays M7. Not run on any public package:
  the next scored run is a fresh session's, seeded from this PR's merge commit.
- Open: a note to self (a WhatsApp "Message yourself" chat, an SMS to one's own number) is
  stored with no side under M3, kept that way so the import check's sweep (sender among
  receivers) stays a fault signal; a later table change can keep its sides when the owner's
  mark says it is the owner's. Whether Line and Telegram write Status Sent on received messages as a rule (G2); if an
  examiner or the image's public documentation settles it, row M4 can change, with that
  evidence. Whether Cellebrite Reader 7.48 writes `IsPhoneOwner` false on every party it has
  not identified as the owner (an examiner or Cellebrite's documentation can settle it): until
  then false sets incoming only where the owner is known for the app (M12'). Excel and AXIOM
  give only an owner mark, never a "not the owner" one.
  Two copies of one message held twice are compared on what each states when both wait on the
  owner's accounts or both contradict themselves; when only one does, one is dropped only when
  both hold the same sides and direction when read, else both are kept and listed as
  `may_be_held_twice` (a count over them holds open). A kept copy whose direction the owner's
  accounts settle later could then differ from the dropped one (not seen, unverified). LEAPP is unchanged (its own rules, docs/ingest/leapp.md).
- Affects: capabilities (sides and directions stored for some UFDR, Excel and AXIOM records
  change; more records carry direction unknown and are listed); no privacy or performance
  change; no customer-facing claim.
- Status doc: pending: in "Importers (main)", add after the AXIOM entry: "Since 2026-12-16
  (this PR) the UFDR, Cellebrite Excel and AXIOM importers (ufdr 0.4.4, cellebrite 0.4.4,
  axiom 0.3.4) follow one side and direction table (docs/ingest/sides.md): a record whose
  statements disagree is stored with direction unknown and no side, and listed; `mabillon
  ufdr-check` 0.5.0 checks the same table."
