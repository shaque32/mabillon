## 2026-12-25: A call's Status "Unknown" no longer clears the direction the export states (#394)
- Changed: A UFDR, Cellebrite Excel or PDF, or AXIOM call with Direction "Incoming" and Status "Unknown"
  was stored with direction unknown, so nobody was shown to have placed it. A Status of only "Unknown"
  is now read as a blank one: the stated direction stands, whatever the call's length. An outgoing or
  missed call was already read that way. Every other Status keeps its effect (missed, blocked,
  voicemail, cancelled), so does a Type or Direction of "Unknown", and a call whose parties
  contradict its direction still has none (rows C1 to C6 of docs/ingest/sides.md). Every Direction,
  Type and Status column of a call is now read, not only the first of each: a second one saying outgoing,
  missed, blocked or voicemail is never hidden by a first that says nothing (found by the review of
  #394). So an AXIOM call with Direction "Incoming" and Call Type "Missed" is missed; it was incoming. An
  Excel notice whose party cell holds "System Message" twice is read as a notice. `mabillon
  ufdr-check` and the import check read the same rule on their own.
  A second Direction or Type with a word Mabillon does not read ("Cancelled", "Busy", "Failed", "Hung
  up", "Unknown") was passed over, so an Incoming call kept its direction; in the first column the
  same word cleared it. Now it does in any column, and is listed as unread (duet review of #394). Only
  a listed kind ("Voice") or label ("Phone", "Cellular call", `_CALL_LABELS`) says nothing, and that
  too in any column: an Incoming call whose first Type is "Phone" was unknown and is now incoming.
  Versions: Cellebrite 0.5.3, `ufdr` 0.5.3, AXIOM 0.4.3, ufdr-check 0.6.3, import check 1.4.3.
- Where: PR #394
- Verified: 2026-12-25, cloud container, on #394 at 4f36bc29: full tests pass (19,423) and make eval prints
  the same numbers with and without it. The three public UFDRs imported before and after: exactly five
  calls change, all Instagram, from unknown to incoming (Android 12 `Call[32]`; Android 13 `Call[38]`,
  `[40]`, `[42]`, `[44]`), and in each the export marks the called party as the phone's owner; no other
  record changes. ufdr-check 0 differences on all three. Free replays of the Android 13 and iOS 15
  claims, imported again: no verdict moves. Claim D130 stays unproven on its own; its check now names the
  incoming call in the minute the claim states, and an expert can now contradict the claim with it.
  Every column read, 2026-12-25, on #394 at bf0a652e: full tests pass (19,466), eval the same. 12,000
  random UFDR calls with up to four values a field: the import, ufdr-check and the import check's rules
  agree on every one, and no stored direction goes against a value of the call. The three public UFDRs
  store the same records as before it, ufdr-check 0 differences, and the Android 13 and iOS 15 replays
  move no verdict or check.
  Any column order, 2026-12-25: 40,000 random calls with up to three Types and two Directions and
  Statuses: the importer's mapper, ufdr-check and the import check's rules agree on every one, and
  shuffling the columns changes none.
  The practice phones imported again with it store the same 3,100 call rows (four phones), and the
  three public UFDRs the same rows of every kind (cloud container, 2026-12-25).
- Open: A Type that names the network or the device in a word not on the list (an app's name) leaves an
  incoming call's direction unknown, and is listed. A message's second Direction, Folder or Status is still not read, only its first (none of the three
  public phones writes one twice). No real Excel or AXIOM export with such a call was seen; both are tested on synthetic files. Import
  check run 3 (45ffb96) does not cover this; the fresh import check does. "Incoming" says who placed the
  call, not that it was answered: a call with no length still does not end a "no contact" claim.
- Affects: capabilities (such a call can support or contradict a claim about who called). Verdict
  rules, privacy, performance and customer-facing claims none.
- Status doc: pending: importer lines `cellebrite` 0.5.1 -> 0.5.3, `ufdr` 0.5.1 -> 0.5.3, `axiom` 0.4.1 ->
  0.4.3 (a call's Status "Unknown" leaves its stated direction as it is; every Direction, Type and
  Status column is read, in any order).
