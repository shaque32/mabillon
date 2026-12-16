## 2026-12-16: A message's sender is never stored among its receivers (F1, F2 of the scored import check)
- Changed: The first scored import check (eval/validation/import_check.py at #319's merge, on
  the public Reader 7.48 packages) found two importer defects, both in the shared message
  mapper (core/ingest/cellebrite_common.py `_messages`, used by the UFDR, Cellebrite Excel and
  PDF, and AXIOM importers). F1 (a12 Chat[49], 11 messages; a13 Chat[68], 1): an incoming SMS
  whose `To` is only the owner's `IsPhoneOwner` mark, with no identifier or name, read as having
  no `To`, so its receivers came from the chat's members; the sender was removed from them only
  on an exact identifier-and-name match, so the member `9198887386` (the sender `+19198887386`
  written without +1) was stored as the receiver. F2 (iOS Clubhouse Chat[112], 7): the owner's
  message names its sender by id alone, the chat's member with that id carries a name, so the
  sender was stored among its own receivers. Now: a record that writes a `To` (or a party with a
  receiver's role) naming no one readable stores no receivers (`recipients_written_without_
  identifier`), never the members; a member is the sender when the two identifiers are the same
  (`party_key`: on the phone's own messaging a +1 eleven-digit number and its ten digits are one,
  an e-mail in any case; other apps exactly), whatever names they carry; the member dropped as
  the sender still gives the sender's account its name and owner mark (F2's message stays
  outgoing), and a receiver written with the owner's mark, even one naming no one, still makes
  an unstated direction incoming. Rulings from the same
  run: a message whose record and chat mark the sender's identifier `IsPhoneOwner` both true and
  false (a13 TikTok Chat[151]; a top-level SMS or MMS across its own parties; one number written
  two ways counts as one identifier there) has no direction, counted on the attention line
  (`messages_owner_marks_disagree`; ufdr-check 0.4.2 expects the same), and that message gives
  the sender's account no owner mark from its member (the chat's other messages still read
  their members' marks as written: the contradiction is ruled per message); a message or call with no `Source` but a
  `ServiceIdentifier` keeps app unknown and is counted on the attention line
  (`records_app_given_only_as_service_id`), the id not mapped (a top-level SMS or MMS is stored
  under SMS, so is not counted); a chat with no `Id` and no
  members (iOS Threema Chat[99]) is one thread (`threads_keyed_by_chat_record`). Both attention
  lines list the records to open. Importers:
  cellebrite 0.4.3, ufdr 0.4.3, axiom 0.3.3. The checker (import_check 1.2.0, import_rules)
  restates the receiver rule and the owner ruling (merged after #321: the sweep, the per-app
  hand read and the number forms also run on LEAPP's phone tables, sweep hits on its other
  tables counted apart as `outside_scope`); I2 gains a sweep over every stored row for
  shapes no mapping allows (a message's sender among its receivers, a call with one party on
  both sides, each by account or by the same number written two ways), every hit counted and
  any the package does not itself write so failing I2; the hand read grows to the 30 drawn plus
  one record of each app and kind they miss, drawn by the same seed; and I2 lists, as a fact and
  not a pass condition, the phone numbers stored under more than one written form
  (`i2.number_forms`; the importer still stores `+1` and bare ten digits as two accounts, a
  later importer change).
- What a wrong row could do to a verdict (unverified; the accuracy thread is tracing it): F1
  stored a received text as sent to someone other than the owner, so a check that reads
  receivers could fail to see the owner received it (a count of texts to the owner too low, or
  an absence of texts to the owner passing); F2 stored the owner as a receiver of the owner's own
  message, which could add it to counts of messages the owner received if a check reads
  receivers without direction.
- Where: PR #322 (branch claude/project-thread-4h12hj)
- Verified: tests/test_import_traps.py rebuilds each shape from the locators the run named
  (synthetic only): F1 with the owner-only `To` and with no `To`, F2, the TikTok marks, a
  service id with no Source on a message and a call, the Threema chat, and the same rows through
  the Cellebrite Excel importer; each failed on main and passes. Other apps' ids stay exact, and
  a `To` that names the sender (imo) is kept as written. tests/test_import_check.py: a package
  of these shapes passes with the package-written ones explained; F1 and F2 planted in stored
  rows and a call given one party on both sides are each caught by the field check and the
  sweep; the old importer (both old steps run in process) fails the check on F1 and F2. All
  existing import tests pass. After the first Claude review (6 findings, all fixed): F2 is
  rebuilt as the public row writes it (From with no owner mark) and stays outgoing; a `To` of
  only the owner's mark gives incoming (UFDR and Excel `(owner)`); the owner ruling on a
  top-level SMS; the coverage text lists both new attention reasons; the sweep explains an
  embedded imo From = To and an SMS whose counterpart is its sender. Each of these failed before
  its fix. Second Claude review (6 findings, all fixed): a contradicted member mark no longer
  marks the owner; marks compared across two spellings of one number; every disagreeing message
  counted past the 50 listed; the chat-record counter worded per message; the sweep never reads
  a name-only account as the sender; an SMS with only a service id is not counted as app
  unknown. Third Claude review (4): ufdr-check now applies the same owner ruling; a To naming
  only the owner's mark still lets the chat's owner-marked members name the phone's own
  accounts (as when they were read as receivers); the sweep explains a name-only party the
  record writes as both From and To; the per-message scope of the owner ruling is stated here.
  Fourth Claude review (2): an owner mark a dropped held-twice copy alone gave through its chat's
  members is taken back; ufdr-check reads a top-level message other than SMS/MMS, and its app,
  as the importer does. Fifth Claude review (1): AXIOM hits keep their recipient cells as
  written, so a recipient cell naming no one readable stores no receivers there too (test on
  the XML and the Excel export). Each failed before its fix. `make eval` unchanged from main. Not run on any public package: the next scored run is a fresh
  session's, seeded from this fix's merge commit.
- Open: LEAPP's chat tables store no receivers and its iOS SMS reader removes the sender from
  members by exact handle (one handle table, so one spelling); the LEAPP sweep comes with #321.
  Role-less voicemail parties stay unattributed and counted (`calls_party_unattributed`), as
  designed; LEAPP's voicemail side is PR L.
- Affects: capabilities (receivers stored for some messages change; direction unknown on a
  self-contradicting owner mark); no privacy or performance change; no customer-facing claim.
- Status doc: pending: under the UFDR / Cellebrite / AXIOM import rows, add "a message's sender
  is never stored among its receivers; a To naming no one readable stores none (cellebrite
  0.4.3, ufdr 0.4.3, axiom 0.3.3)".
