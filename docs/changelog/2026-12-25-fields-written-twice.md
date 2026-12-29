## 2026-12-25: A field a record writes twice is never settled by the first value (own PR after #394)
- Changed: A UFDR, Cellebrite Excel or PDF, or AXIOM message that writes its Direction, Folder,
  Status, time, sender or text twice was stored with one of them (a second From in a UFDR with the
  last), and the record itself was not listed. Now every value is read (docs/ingest/sides.md,
  "Written twice"), and each such record is listed on the coverage page:
  - Sent beside received, two different senders, or one party written two ways (identifier, role,
    owner mark): no direction and no sender or receiver. The two callers of an outgoing call: the same.
  - Two different times: no time, both kept as written. One written without its seconds is the same
    time, and the finer is kept. A time with no offset, a date alone or a value that cannot be read
    beside a time with an offset leaves that time where the two can be one.
  - Two texts: both kept, one under the other with a line holding "‖" between them, so no quotation
    matches words that run from one into the next, and neither the quote check (1.2.1)
    nor a claim's own quotation matches words that take in the bar. A call's two lengths: no length; beside one that cannot be read the first is kept, as
    before, and the record is listed. Two receivers of a message: both kept.
    Which of the two the message said is not known: the sender, time and weekday checks (1.4.4, 1.6.7, 1.2.5)
    stay open on a claim that quotes either and say that the record holds two texts. The count check (1.6.6)
    holds such a record as a possible copy of a row with either text. A record of two texts gives no near-miss
    hint, and none is named beside one that is close (nearest_record 1.1.2). The exhibit matcher (1.1.1) looks
    in each text on its own, and prefers one the exhibit quotes whole. The report (0.54.0) and the claim page say beside a cited record that it holds
    two texts.
  - A call with two lengths that are both above 0 was answered, whichever is right, so it still contradicts
    "no contact" (absence 1.4.3), and it counts as a connected call, which can make "at least 2 calls"
    supported where it would stay open (count 1.6.6). The time and caller checks read it as answered too, so
    "answered" can pass on it as on a call of one length; any other stated length stays open and the check says
    that the call writes two (caller 1.2.4). With one of them 0 the claim stays open, and the check
    says why.
  - A call that names two or more callees, two or more callers (unless it is outgoing), or two people with no
    role and no owner's mark (a group call), stores
    the first, as before, and is now listed with everyone it names. "No contact" with one of the others could
    pass, "exactly 1 call" could be supported, and a claim about a call's length could be contradicted, though
    the call names them too. Such a claim now stays open and names the call (where it says who
    called, only a call that person may have placed), and the report and the claim page name them beside a cited
    call. Where one of two parties with no role is the phone's confirmed owner, and the direction says who the other
    is, the call holds nothing open for a third person. Someone such a call names without a name gets the first name a later record gives. The caller and time checks still
    read the first only; reading everyone in full is a later change.
  - Every name of the field is read: a call's Callee beside To, a message's Recipient beside To, and AXIOM's
    Partner beside Phone Number, of which only the first was read.
  - A side whose first column is blank is read from a further one only where that gives an identifier or a party
    marked the phone's owner. A name alone may be the owner's own: such a side stays empty, as before, and the
    record is listed. So does the other side of a text of which only a further column names several people.
  - A record stored with no side because it writes two senders or callers, or one party in two ways, is shown
    with everyone it names, and a call that writes two lengths with both, beside the record in the report
    and on the claim page. A bundle ships those accounts with the record. The import's coverage record goes into
    every bundle whole, so its lists of accounts hold no number: each account is the start of the SHA-256 of
    its id, as short as tells it from the source's others. Many numbers share such a code, but a reader who
    already suspects a number, or finds one in the bundle, can see that it fits a call the bundle leaves out (said in `docs/bundle.md`). The two lengths of a call are in it as written.
  - Such a record, and any other stored with no side where a further field writes a side or its direction, holds a claim about any two people it names open (about anyone beside one it names, where it names no sender or no receiver), whoever owns the phone: "no
    contact", "exactly" or "at most" N, and who called whom (absence 1.4.3, count 1.6.6, caller 1.2.4). "No
    contact" and the counts name the record.
  - A text (SMS or MMS) that names several people in one Parties field is stored as before, by the first, and is
    now listed. "No contact" can still pass for the others. Reading such texts in full is a later change.
  - The paired audit matches a record that writes two texts by either, and a call that writes two lengths by its
    time, app and direction, so it does not call such a record "not found in the larger source". The records
    shown beside a claim and the selection audit know a copy on another phone by either text too.
  - The Timeline and the paired audit say "two different lengths" of such a call, and the count check gives it a
    line of its own, where they would say that it has no length. A near-miss hint and the "another clock" search
    read a call of two lengths above 0 as answered.
  - A date format in a time column's name is no longer listed as a zone that was not applied.
  - An AXIOM message with no time that fills only a field's other names (Text, where others fill Message) was
    skipped as empty, and is imported.
  - A name in one From column and an identifier in another are never joined: whether they are one sender is
    not known, so a message or an outgoing call has no direction and no side, and a "no contact" claim stays open on it. An identifier
    that carries the same name is the one sender, and so is one phone number that one of the columns writes
    with a space.
  - Any other such field (app, chat id) keeps its first filled value.
  A record that writes something twice is never dropped as a copy of another.
  Also changed on the way:
  - AXIOM's Sender ID beside a filled Sender is compared with it, where it was not read: the owner's mark
    counts on either, and a record whose two identifiers differ, or whose Sender is a name that the Sender ID
    does not carry, is listed.
  - A second time column is read with its own offset and its own order of day and month, where it was
    not read. The report's time zone is not given to a "Device local" column beside another time column.
  - "Timestamp: Date" and "Timestamp: Time" beside a "Timestamp" are read with it. A Date alone was not
    read and not named, and the two together hid the Timestamp and its offset, so no time was stored.
  - The first time column too is read in the date format its name states ("Timestamp (DD/MM/YYYY)"), where
    only the values, or another table of the report, decided. The coverage page says so, as for AXIOM.
    Where the column's own values contradict its name, a date that could be read either way is not read, in
    AXIOM too, where the name decided against the values.
  - A placeholder time that no UTC date can hold (year 1 at UTC+3, year 9999 at UTC-3) stopped the whole import.
    It is now kept as written, with no UTC time.
  - A From or To cell of one contact named "Acme, Inc." or "Reyes, M." is one party with that name, where
    "Inc." was read as a second one.
  - An AXIOM field filled under two of its names (Chat ID beside Thread ID) is named on the coverage page
    as a column not read.
  - The line "more than one sender, where only the first was kept" no longer counts one sender
    written twice.
  - `mabillon ufdr-check` and the import check read the same rule on their own. Four checker faults
    are fixed: ufdr-check reported a difference for a Status "Received" with the phone's owner among
    the chat's members and no To, for a receiver named only by a name, and for a chat message whose
    own Participants give a role; the import check expected "outgoing" for a Status "Sent" whose
    sender the record marks not the owner's.
  - The citation tracer reads the coverage page's new lines, and those beside a cited message of two texts,
    word for word, and a text or a time kept
    twice against the record's own fields.
  Versions: Cellebrite 0.5.4, `ufdr` 0.5.4, AXIOM 0.4.4, ufdr-check 0.6.4, import check 1.4.4, citation
  tracer 0.8.2, quote check 1.2.1, sender check 1.4.4, time check 1.6.7, weekday check 1.2.5, count
  check 1.6.6, caller check 1.2.4, absence check 1.4.3, nearest_record 1.1.2, exhibit matcher 1.1.1,
  retriever 0.4.2, report 0.54.0.
- Where: PR #398
- Verified: 2026-12-25 on #394 at 12323e4d and again 2026-12-29 on main at 6b7ae2b6, cloud container. tests/test_written_twice.py reads each case
  (a UFDR by the importer, ufdr-check and the import check's rules; Excel and AXIOM by their importers).
  27,500 random UFDR messages and calls that write fields up to three times: the three readers agree on
  all but one, where the import check does not know a sender named only by a name as the phone's owner
  (it holds owners by identifier only, as before). 5,600 random rows in pairs of one message id: the
  importer and ufdr-check agree on every copy. 12,000 random Excel and AXIOM rows: the order of the columns changes nothing. 10,000 random
  Excel and AXIOM files that write nothing twice store the same as before. 1,853 random rows with a Date or a Time column beside a
  Timestamp match the rule written separately. The Android 12, Android 13
  and iOS 15 public UFDRs, imported before and after: no stored record differs, none writes any field
  twice, and ufdr-check finds 0 differences. Android 13 and iOS 15 claims on a fresh import: 0 verdicts,
  checks, labels or pieces of evidence moved (150 and 106 claims, stored answers only). 663 stored claims
  checked again: no result and no wording changed. `make eval`
  prints the same numbers as before.
  2,520 random calls, texts and chats, each in its own time window: what the caller, time, count and "no contact"
  checks answer before and after, read against who each record names. One call newly passes "no contact" with
  someone it names: it says another person called them. 18 texts and chats do, all read as a record that writes its
  fields once: the person is named by a name alone or only in Parties, is another receiver or member
  of the chat, or someone else sent it. Calls whose answer is lost are outgoing ones with
  two callers, ones where a party is written two ways, or ones naming someone another record marks the owner.
  8,100 more, each in a file of its own (2,250 of them AXIOM), asked about every two people: where a record names both and "no
  contact" newly passes, a third person placed or sent it to both, or both to a third, or one of them is only a
  member of the chat or the second line of a cell. The same record written once passes on main too: a text from the owner to A and B, asked
  about A and B, passes "exactly 0" there and here.
- Open: A call whose one To, From or Parties cell lists two entries, either of them a name alone ("Alice", then
  "+19195550102 Bob" on the next line), stores the first and does not list the other, as before this change: a count
  or a "no contact" claim about the other can still pass beside it. This is on the follow-up list.
  No real export that writes a field twice was seen: the rule rests on synthetic files, in every
  format. AXIOM's field names are assumed. A contact's or
  account's field written twice is named on the coverage page by column only, first value kept. Import
  check run 3 (45ffb96) does not cover this; the fresh import check does.
- Affects: capabilities (such a record no longer supports or contradicts a claim about its direction,
  sender, time or length on one of two values). Verdict rules, privacy, performance and
  customer-facing claims none.
- Status doc: pending: importer lines `cellebrite` 0.5.3 -> 0.5.4, `ufdr` 0.5.3 -> 0.5.4, `axiom` 0.4.3 ->
  0.4.4 (a field written twice with two values is never settled by the first); quote check 1.2.0 -> 1.2.1 (no
  quote takes in the bar between two texts of one record), exhibit matcher 1.1.0 -> 1.1.1, sender check
  1.4.3 -> 1.4.4, time check 1.6.6 -> 1.6.7, weekday check 1.2.4 -> 1.2.5 (open on a record that holds two
  texts); count check 1.6.5 -> 1.6.6 and nearest_record 1.1.1 -> 1.1.2 (the same record), absence check 1.4.2 ->
  1.4.3 (a call of two lengths above 0 was answered), report 0.53.0 -> 0.54.0 (says when a cited record holds
  two texts). A call that names several people on one side stores the first and holds "no contact" and counts open for the others. A record stored with no side for what it writes twice holds them, and the caller check, open for any two people it names.
