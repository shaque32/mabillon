## 2026-12-22: An app's own notice is no longer stored as a received message (#364)
- Changed: A notice an app puts in a chat itself ("You called.", "X created the group") names
  "System Message" or "system" as its sender. When the source states no direction for one, a UFDR,
  Cellebrite Excel or PDF, or AXIOM import now stores the direction as unknown; it stored incoming,
  from the owner's place in the chat or the tool's "not the owner" mark, so "You called." showed as
  received. The same when only its Status says received (row M8'): a mark on a notice does not back
  that up. The notices are counted and listed to open (`app_notice_without_direction`). A direction
  the source states in any other column is kept, and the sender is stored as before. New rows M8'
  and M11' in docs/ingest/sides.md. `mabillon ufdr-check` and the import check read the same row on
  their own. Versions: Cellebrite 0.5.1, `ufdr` 0.5.1, AXIOM 0.4.1, ufdr-check 0.6.1, import check
  1.4.1.
- Where: PR #364
- Verified: Full tests pass (17,852 on the whole PR over #388) and make eval prints what it prints
  on main. The three public UFDRs (Android 12, Android 13, iOS 15) imported before and after,
  2026-12-22, cloud container: 45 notices went from incoming to unknown (1, 18, 26), and every other
  row of every table is the same; ufdr-check 0 differences on all three. Free replays of the Android
  13 and iOS 15 claims, before and after, 2026-12-24: no verdict, check outcome or check detail
  moved. 660 labeling questions that show a notice nearby change wording (Android 13: 266, iOS 15:
  394), and what the model answers to them is not measured: with the answers stored for the old
  wording reused, no label moved; with them left unanswered (unanswered questions 685 -> 951 and 598
  -> 992), no verdict moved either.
- Open: "System Message", "System message" and "system" are the forms the three public UFDRs hold;
  a tool or app may use another word, and such a notice still takes the direction the owner's
  place in the chat gives. Real Excel and AXIOM forms are not known. LEAPP is unchanged: its
  tables state each row's direction themselves. The stance question shows a record's direction,
  so a stored answer for one of these notices no longer matches its question.
- Affects: capabilities (a notice is shown with its direction unknown). Only the sender check reads
  a message's direction on these imports: it no longer fails a claim that the owner sent the
  words because the phone "received" the notice; it stays inconclusive. Verdict rules, privacy
  and customer-facing claims none.
- Status doc: pending: importer lines `cellebrite` 0.5.0 -> 0.5.1, `ufdr` 0.5.0 -> 0.5.1, `axiom`
  0.4.0 -> 0.4.1 (an app's own notice with no stated direction is stored with direction unknown).
