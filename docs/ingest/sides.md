# Who sent it, who received it, which way it went (UFDR, Cellebrite Excel, AXIOM)

A record can say several things about its sides and direction: who is in From and To (or a
party's Role), which of them carries the phone owner's mark (IsPhoneOwner, or "(owner)" in an
Excel or AXIOM cell), what its chat's members are marked, and what its Direction, Type, Folder
and Status columns say. Each is a statement. The rule (overseer, 2026-12-16):

- When the statements agree, Mabillon stores what they say.
- When any two disagree, the record is stored with direction **unknown** and **no side** (no
  sender or receivers, no caller or callee). Each party's account is still recorded, with no owner
  mark taken from that record. The record is counted on the attention line and listed, so the
  examiner opens it in the tool. No side is guessed.

The tables below are the rules. The importer follows them (core/ingest/cellebrite_common.py:
`message_sides_disagree`, `status_only`, `_messages`, `call_sides_disagree`, `_calls`; the UFDR
inputs in core/ingest/ufdr.py, `_sender_owner`). ufdr-check (core/ingest/ufdr_check.py) and the
import check's rules (eval/validation/import_rules.py) are restated from this page, not from the
importer. tests/test_sides_table.py imports every combination in both tables. LEAPP has its own
rules (docs/ingest/leapp.md). Rows are checked in table order: the first row that matches
decides.

## Inputs

- **Stated direction (S):** every Direction, Type, Folder and Status the record writes, one written
  twice or in a second column included, each read alone, then together.
  - Direction, Type and Folder count when their first word (lower case) is incoming, received,
    inbox or in (received), or outgoing, sent or out (sent). Outbox was read as sent until
    cellebrite 0.5.5: it holds what has not been sent (row MU). (The import check's plain
    reader, like ufdr-check, does not read a message's Type: on a UFDR it names the kind, Sms or
    Mms.)
  - Status counts only when it is received or incoming, or sent or outgoing.
  - For a call, row C1 needs two columns that really disagree. An Incoming call beside a
    status that says it connected in words the importer does not read as a direction
    ("Established (Wi-Fi)") is not C1: its sides are kept, its direction is unknown and it is
    counted under `incoming_calls_status_not_read`.
  - Read together, S is **Both** when one column says sent and another received; else **Sent**
    or **Received**; else **None**.
  - **Status alone:** S comes only from Status (Direction, Type and Folder state nothing).
- **Not shown as sent (U):** a message's Direction, Folder or Status that holds any word outside
  one closed list, or a Type that says draft, unsent, outbox, failed, pending, queued, sending,
  scheduled, undelivered, or not sent or delivered. The list is the words that fit a message sent or received: sent,
  outgoing, out, delivered, received, incoming, inbox, in, read, unread, seen, unseen, viewed,
  opened, played, unknown, default and none, and the plain words beside them ("Sent Items",
  "Delivered to recipient"). Outbox, inbox and unsent are one word however a tool parts them ("OutBox",
  "Out-box", "un-sent"); "box" beside any other word but "sent" is outside the list. So "Unsent", "Not sent", "Draft", "Failed", "Sent (failed)", a folder
  such as "Recents" and a word of another language are all U: a word Mabillon does not know never
  reads as sent. Unknown and Default are the tool's words for a state it does not give. U is a
  **draft** when a word of it is draft, unsent or outbox, or it says not (or never) sent.
- **Sender owner (O):** what the record says about whether its sender is the phone's owner.
  - The marks read: the IsPhoneOwner of every From model (and every Parties model with role
    From; a top-level SMS or MMS also its Participants), even one that names no one; when the
    sender (the first From) is named by an identifier, only a From naming that identifier, or
    a lone From naming none, counts (a second From's mark is another identifier's); and the
    marks on the sender's identifier across the record's own From, To and Parties and its
    chat's members. On the phone's own messaging apps (Native Messages, SMS, MMS, iMessage,
    Messages) one number written two ways is one identifier (+1 and ten digits are the ten
    digits; an e-mail in any case); on any other app identifiers are compared as written.
  - **Yes:** marked true only. **No:** marked false only. **The owner known for the app:** a
    party of the record or a member of its chat is marked true, or a UserAccount names the
    owner on the message's app; without it, No says only "not identified as the owner" (M12'),
    and a known-owner sender marked No is no clash (M2 needs the owner known for the app).
    When several Froms are written, only the sender's own From (by identifier, or by name
    when the sender has none) gives its mark. **Other:** not marked (a sender named only by
    name too), while another identifier there is marked as the owner's (not on the phone's own messaging apps, where
    the owner writes from a number and an Apple ID e-mail alike). Other is an inference, not a
    statement: it makes a stated Sent disagree (M4) and nothing else; for every other row it
    counts as None. **Both:** marked true and false. **None:** nothing said.
  - An Excel or AXIOM row gives only Yes (an owner mark on its sender) or None.
- **Receiver owner (R):** a written To (or a party with role To, Cc or Bcc) carries the owner's
  mark, even one that names no one.
- **Sender also receiver:** an identifier a From names is the identifier of a written To party
  (compared as for O).
- **Known owner:** an account the importer holds as the phone's own once every record is read:
  a UserAccount, or an owner mark on a side of any record whose statements agree (a copy
  dropped as held twice gives none). A record marking its sender No gives its marks only if,
  once every record is read, neither the owners every other mark and UserAccount name nor the
  waiting marks of any other such record include that sender (row M2: the record and the
  phone disagree, so it names no owner, and it is stored as M2). The rows that use it (M7, M11-M14) are decided again after
  the last record (`settle_owner_directions`), so where a record sits in the file never changes
  what is stored (tests/test_sides_table.py imports the same records in reverse order). While
  a UFDR is read, those records wait in a temporary table of the import's connection, never in
  the case database.

## Messages

| Row | S | O | R, other | Stored direction | Stored sides | Counter (attention line), flag |
|---|---|---|---|---|---|---|
| M1 | Both | any | any | unknown | none | `messages_direction_columns_disagree`, flag `direction_columns_disagree`; listed as MU's are |
| M1' | any | two senders that are not one, or a party written two ways ("Written twice") | any | unknown | none | `messages_sides_written_twice`, flag `sides_written_twice` |
| M2 | any | Both; or, with S None, No while the sender is a known owner | any | unknown | none | `messages_owner_marks_disagree`, flag `owner_marks_disagree` |
| M3 | any | any | sender also receiver | unknown | none | `messages_sender_also_receiver`, flag `sender_also_receiver` |
| M4 | Sent | No with the owner known for the app, or Other | any | unknown | none | `messages_direction_disagrees_with_owner_marks`, flag `direction_disagrees_with_owner_marks` |
| M5 | Sent | None | R yes | unknown | none | same as M4 |
| M6 | Received | Yes | R no | unknown | none | same as M4 |
| MU | any, with U; not where the record shows it received (S Received, or S None with O No or Other or R yes), unless U is a draft | any left | any | unknown | the receivers as written, no sender | `messages_not_shown_as_sent`, flag `not_shown_as_sent` |
| M7 | Sent, by Status alone | not Yes, sender not a known owner | | unknown | as written | `messages_direction_only_in_status`, flag `direction_only_in_status` |
| M8 | Received, by Status alone | not No with the owner known for the app | R no, and no receiver a known owner (with the sender none) | unknown | as written | same as M7 |
| M8' | Received, by Status alone | not Yes, sender not a known owner; the sender is the app itself (M11') | any | unknown | as written | same as M7 |
| M9 | Sent | any left | | outgoing | as written | `direction_stated` |
| M10 | Received | any left | | incoming | as written | `direction_stated` |
| M11 | None | Yes, or sender a known owner | | outgoing | as written | `direction_derived_from_owner` |
| M11' | None | not Yes, sender not a known owner | the sender is the app itself: "System Message" or "system" (its identifier, or its name when it has none) | unknown | as written | `messages_app_notice_without_direction`, flag `app_notice_without_direction` |
| M12 | None | No, the owner known for the app | | incoming | as written | `direction_derived_from_owner` |
| M12' | None | No, no owner known for the app | | unknown | as written | `messages_not_owner_mark_without_known_owner`, flag `not_owner_mark_without_known_owner` |
| M13 | None | None | a sender, and R yes or a receiver a known owner | incoming | as written | `direction_derived_from_owner` |
| M14 | None | None | otherwise | unknown | as written | `direction_unknown` |

M11' is a notice the app put in the chat itself ("You called.", "X created the group"). No person
sent it, so the tool's "not the owner" mark on such a sender and the owner's place in the chat do
not say which way it went. Until cellebrite 0.5.1 these were stored incoming, so "You called."
showed as received (fidelity run of 2026-12-22, public iOS 15 UFDR). For the same reason the marks
do not back up a Status that alone says received (M8'). A direction the source states in any other
column (M9, M10) is still read as stated.

A message of rows M1 to M6 that also says U, draft or not, is stored with no direction and no sides
as its row says, and is listed as MU's are too (counter `messages_not_shown_as_sent`, flag
`not_shown_as_sent`); so is every M1 message, with each column that states a direction: whether it
went out is not known. An owner mark that disagrees says nothing of the sending and lists nothing.

MU (cellebrite 0.5.5): the sender's account is still recorded, but no one is stored as having sent
the message, and what its columns say is kept in the coverage record
(`messages_not_shown_as_sent`), printed beside it wherever it is cited, and read by the time
check, which never dates a claim by such a message. A state that may name a person (an address, a
number of four digits or more, or longer than 60 characters) is listed without its value. A message
the record shows as received that says Failed or Pending keeps its sides and is listed
(`status_not_read`). On the three public phones no Status, Folder or Type holds such a word but
Folder "Recents", on 14 rows of the iOS phone that have no words and no direction.

A message with no words and no attachment is imported and listed (`no_body_or_attachment`). No check
counts it as a message or takes it as contact; it holds an absence, an "exactly" and an "at most"
open. One with only an attachment is a message like any other.

"As written" means the following:
- The sender is the first From (or Parties with role From).
- The receivers are the To parties (and Parties with role To, Cc or Bcc). A To that names no one
  gives no receivers. With no To at all, the receivers are the chat's members other than the
  sender, whichever From names them (a second person in the one From cell is still a member).
- A top-level SMS or MMS adds its counterpart (a party with no role, not marked the owner's) on
  the side its direction gives: a receiver of an outgoing message, the sender of an incoming one
  that names none (several of them: "Written twice").

Shapes from the scored import check of 2026-12-16 (run 2, SHAPES_BASELINE.md in project files)
and the row that now decides each:
- **G2** (a12 Line `Chat[28]`-`[30]`, Telegram `Chat[24]/Messages[1]`; a13 Line `Chat[163]`,
  `Chat[164]`; ios Facebook Messenger `Chat[3]`, 32 messages): received messages whose Status
  says Sent, while the chat marks another member as the owner's. M4: unknown, no side (they were
  stored outgoing). The written sender is not stored either. Open question: whether Line and
  Telegram write Status Sent on received messages as a rule; if an examiner or the image's
  public documentation settles it, this row can change, with that evidence.
- **Status alone** (ios Threema `Chat[99]`, 12, no From, To or members; a12 Telegram
  `Chat[23]/Messages[1]`): M7, unknown (they were stored outgoing).
- **imo `Chat[40]`** (ios, 8; the sender is also in To): M3 (the sender was also stored as a
  receiver).
- **TikTok clash** (a13 `Chat[151]`, 15: From says not the owner, the chat says the owner): M2,
  as before. GroupMe (every member marked not the owner) and Snapchat `Chat[157]/Messages[2]`
  stay unknown, as before.
- **From marked not the owner, stored with no direction before:** a13 WhatsApp
  `Chat[165]/Messages[1-4]` (From `0@s.whatsapp.net` marked not the owner; a WhatsApp
  UserAccount names the owner) and Wickr `Chat[135]/Messages[1]` (name-only From marked not
  the owner; the chat marks thisisdfir@gmail.com as the owner's): the owner is known for both
  apps, so M12, incoming, as written (import check run 3, commit 45ffb96, read the same). Had no
  owner been known for the app, M12' would hold them unknown and listed (overseer, 2026-12-16: a
  tool may write false on every party it has not identified). ios `InstantMessage[1]` (From
  marked the owner, no id): M11, outgoing.

## Written twice

A record may write one field twice, or in two columns that mean the same. Two values that agree are
one. Of two that differ, the first is never kept in silence (cellebrite 0.5.4; none of the three
public test phones writes any field twice, so this rests on synthetic files):

| Field | Agree when | Two that differ |
|---|---|---|
| Direction, Folder, Status (a message) | they state the same direction, or only one states any | sent and received: M1. A value that states nothing changes nothing; the record is listed (`field_written_twice`) |
| Time | the same instant, the same text, or with no offset the same clock time; one written to the minute or second agrees with a finer one it cuts short, and the finer is the time | no UTC time; both kept as written, joined by " \| " (time problem `written_twice`) |
| From, or the caller of an outgoing call (every pair) | one identifier (as O compares them), one name (capitals and spaces aside), a name beside an identifier that carries it, or in Excel, PDF and AXIOM one phone number of which one writing holds a space, with no other name beside it | M1' or C1': no direction, no side; each one's account is recorded, listed with the record (`records_with_sides_written_twice`), named beside it in the report and shipped with it in a bundle |
| A party's Identifier, Role or owner mark (its Name, when it has no Identifier) | one identifier (as O compares them); the same role; both marks true or both false | M1' or C1' (a chat member's: every message of the chat) |
| Text | the same but for spaces at the ends | both kept, one under the other with a line holding ‖ between them, which no quotation may take in, and listed (`body_written_twice`). The sender, time and weekday checks on quoted words stay open on such a message, a count holds it as a possible copy of a row with either text, no near miss is named beside it, and an exhibit is matched in one of its texts |
| Duration | the same length. Of two of which one or both cannot be read the first is kept (none, when that cannot be read), and the record is listed (`field_written_twice`) | two that can be read: no length, and listed (`duration_written_twice`), and the report gives both beside the call (`call_lengths_written`). A call with two lengths above 0 was answered (`calls_with_two_lengths`), so it still speaks against "no contact"; with one of them 0, that is open |
| To, the caller of any other call, or a party with no role (Excel and PDF `Parties`, `Party`, `Number`, `Phone Number`; AXIOM `Partner`, `Phone Number`, `Number`), under any of the field's names | one party (as From) | every receiver is kept, and in Excel, PDF and AXIOM the record is listed; a call that names two callees, or (unless outgoing) two callers, who are not one: C13; a text that names several, below |
| Any other field of a message or call (app, chat id, a party's Name beside its Identifier), or in a UFDR of its chat (id, name, app) | the same text | the first is kept, and the record is listed (`field_written_twice`) |

- **A record stored with no side** by row M1' or C1', or by any other row (C12 too) where a further field
  writes a side or its direction, is in that same list. "No contact", "exactly" or "at most" N, and the caller check
  stay open on it for any two people it names, whoever owns the phone. Where it names no sender or no receiver, they
  stay open for anyone beside a person it names, as where it is written once: the list holds "someone who could not
  be read from it" in that place. Of a call, not where its direction says that side is the phone owner's.
- **A text (SMS or MMS) that names several people in `Parties`** (AXIOM `Partner`), in one field or two: only
  the first who is not marked the phone's owner is read there, as the receiver of an outgoing text or the sender of
  an incoming one. The record is listed (`text_names_several`) when it names anyone else who is not in its From or
  To. "No contact" can still pass for a person named only there: reading such texts in full is a change of its own.
- **A chat's members** under two AXIOM names (`Partner` beside `Participants`) are all members.
- **Any other AXIOM field under two of its names** (`Chat ID` beside `Thread ID`) is read from the first,
  and the other is named on the coverage page as not read.
- **Two times of which neither can be read** (day and month unclear, a date with no time) keep that as the
  reason; both are kept as written, and the record is listed.
- A blank value says nothing, so the first filled one counts.
- On a PDF page the line breaks inside a cell are set aside when two values are compared.
- **A message held twice** (two rows of one message id) is still one when each row only repeats what
  it says; one that writes a second value is never dropped, because the kept row might not show it.
- **A time beside an instant that contradicts nothing** leaves the instant as the time, and the record
  is listed (`field_written_twice`), because the two are not shown to be one: a time with no offset
  that a zone in use (UTC-12 to UTC+14, in quarter hours) shows for that instant, a date alone near
  it (an Excel date cell at 00:00:00 may be one), or a value that cannot be read.
- **Zone names are not applied**, so two times with two zone names are two times, and one with a zone
  name beside one with none is listed.
- **Each time column is read as its own header says**, its offset and its order of day and month, the
  first or only one included. Where a column's own values contradict the date format its name states, a
  date that could be read either way is not read. A placeholder no UTC date can hold (year 1 at UTC+3) is kept as written. The
  report's time zone is not given to a column whose header names another ("Device local") in a table
  with a further time column.
  Where a sheet has a Date column and several Time columns, each is read with the date. Two clocks
  whose zones put them on two days give no time: the date is the day of one, and which is not
  written. Full values in the Time columns need the Date to be the day of one of them.
- **A name in one From and an identifier in another** are never joined: whether the two are one sender is
  not known, so M1' or C1' (C13 on a call that is not outgoing), with both kept as accounts. Only an identifier that carries that very name is
  the same sender, stored by the identifier, unless one only of the two is marked the owner's. Two lines of one Excel or AXIOM cell are one field, not two: a line with
  no identifier may be the rest of the name above it, so the first line is the sender, as before, and
  the record is listed; two identifiers are two senders. A name broken over the lines of one cell that
  another column of that side writes whole ("Maria", "Reyes" beside "Maria Reyes") is that one name.
- **AXIOM's `Sender ID` beside a filled `Sender`** is only compared, never stored: beside a name it adds no
  second sender, and the record is listed unless the Sender ID carries that name too; one that is another
  identifier than Sender's lists it as well. The number is not made an account: an account with no message
  would let "no contact" pass for it, where a party with none on the app holds the claim open. The owner's
  mark counts on either.
- **A phone call's numbers** (a call naming no app, or "Phone") are compared as O compares those of the
  phone's own messages: +1 919 555 0100 and 919 555 0100 are one caller.
- **The same party listed twice** in a call counts once, with the name and the owner's mark of either writing.
- **A time of day beside a whole time**, with no Date, is read on that day or on the one before or after:
  21:31 may be the local evening of 02:31 UTC. It is kept as its own cell writes it.
- **A receiver a further To column gives by name alone**, whom another To column names with an identifier, is
  one receiver. A UFDR's To holds many parties, so there each is kept.
- **A message's From or To that only a further column gives, by a name alone** (`Recipient` "Sam" beside a blank
  `To`), stays empty, as the first column leaves it: the name may be the phone owner's. So does the other side of a
  text whose first Parties column (`Phone Number`) is blank, where a further one gives a name alone or several
  people. No account is made of them, and the record is listed (`side_named_unsurely`). An identifier, or a party
  marked the phone's owner, is read.
- **An incoming text whose From only a further column gives**, beside another number in its first Parties column
  (`Phone Number`): that number is the sender, as where it stands alone. **A From beside someone else whom only a
  further Parties column names**: the From is the sender. Either way no account is made of the other, and the
  record is listed (`text_names_several`).
- **A chat member whom only a further From names** is no receiver, but stays in the case with its owner mark.
- **A second Account column** (Excel, PDF): only the first filled value names the owner's account, and a
  record where the two differ is listed.
- **A call's caller or callee written twice**, marked the owner's once and not the owner's once, says two
  things of one party: C1'.
- **A word after a comma in one cell** may be the rest of the name before it ("Acme, v2"): the first is the
  sender, as before, and the record is listed. Initials and short forms ("Acme, Inc.") are the name.
- **A time column whose name says anything else than a zone or a date format** ("Timestamp (Delivered)"
  beside "Timestamp (Sent)") is another moment, listed as a column not read, in AXIOM too.
- **Which columns are compared.** In Excel and PDF a second time column only when its name means the
  message's own time (Timestamp, Date/Time and the like); "Start Time", or a "Date" beside a Timestamp,
  may be another time and is listed as a column not read. "Timestamp: Date" and "Timestamp: Time" beside a
  "Timestamp" are the same time split in two, and are read with it: they agree when they write its own
  day or clock time, are listed when only another zone would show them so, and else give no time. Any
  other Date and Time beside a whole time ("Call Date" beside "Timestamp") are read as before, and the
  column not read is named. A UFDR call's StartTime is read only where it
  writes no TimeStamp or DateTime; beside one, two StartTimes that differ list the call. In AXIOM a time field of the same name with another zone or date
  format is read in its own.
- A record that writes anything twice is never dropped as a copy of another.
- A contact's or account's field written twice is only named on the coverage page, first value kept.

## Calls

The direction columns are read as in docs/ingest/ufdr.md (Direction, Type and Status together;
a call kind such as Voice is skipped, and so are a Direction or Type that names the network, the
device or the sort of call, such as Phone, and a Status that is only "Unknown"). Every Direction,
Type and Status is read ("Call Type" beside "Type", a field written twice), so none hides what
another says and their order says nothing. "Owner's mark" is IsPhoneOwner true; "marked not" is
IsPhoneOwner false. "Owner known": a party of the call carries the owner's mark, or a
UserAccount names the owner on the call's app (read before any call); without it, "marked not"
says only "not identified as the owner", as for messages (M12').

| Row | Direction columns | Parties | Stored direction | Stored caller, callee | Counter, flag |
|---|---|---|---|---|---|
| C1 | disagree (Outgoing and Incoming, or missed and connected) | any | unknown | none | `calls_direction_columns_disagree` (info line, with the values), flag `call_sides_disagree` |
| C1' | any | on an outgoing call two callers that are not one, or on any call a party written two ways ("Written twice") | unknown | none | `calls_sides_written_twice`, flag `call_sides_disagree` |
| C2 | any | the owner's mark on a caller and on a callee | unknown | none | `calls_owner_marks_disagree`, flag `call_sides_disagree` |
| C3 | any | no From or To role; the owner's mark on more than one party | unknown | none | same as C2 |
| C4 | any | the caller and the callee the call would store have one identifier | unknown | none | `calls_one_party_both_sides`, flag `call_sides_disagree` |
| C5 | incoming or missed | the owner's mark on a caller, or every callee marked not (owner known) | unknown | none | `calls_direction_disagrees_with_owner_marks`, flag `call_sides_disagree` |
| C6 | outgoing | the owner's mark on a callee, or every caller marked not (owner known) | unknown | none | same as C5 |
| C7 | as read | From or To roles written | as read | the one of each, as written | |
| C8 | outgoing | no role; one marked the owner's | outgoing | the owner, the other party | |
| C9 | incoming or missed | no role; one marked the owner's | as read | the other party, the owner | |
| C10 | outgoing | no role; none marked the owner's | outgoing | none, the party | |
| C11 | incoming or missed | no role; none marked the owner's | as read | the party, none | |
| C12 | unknown or none | no role | unknown | none | `calls_party_unattributed`, flag `call_party_unattributed` |
| C13 | as read | after C7 to C11, a side that names two people or more who are not shown to be one ("Written twice"): a group call, a name in one To and a number in another, or two parties with no role and no owner's mark | as read | the first of that side, the other side as read; each one's account is recorded, and listed with the call (`calls_naming_several_on_a_side`) | `calls_with_extra_parties_dropped`, flag `call_side_names_several` |

Every counter shows on the import's coverage with its count (attention, except C1's, an info
line listing the values), and every flag lists the records to open, in each format (one test
per counter in tests/test_sides_table.py; the Excel reader in tests/test_cellebrite_excel.py).

C13 (cellebrite 0.5.4): a call stores one party on each side, the first; of a side a UFDR writes in
several From, To or Parties fields, the first of the last list, else the last single party, as before. A
number that gives no role in the first Parties column (a UFDR's last Parties field), beside a further one that
gives roles, is placed as where it stands alone (C8 to C11). Before, the others were only
counted, so a "no contact" claim about one of them could pass. The import now lists everyone such a call
names, and "no contact", "exactly" or "at most" N calls, and a claim about a call's length stay open on a
call that names the claim's party beside the first, and name it; where the claim says who called, only on a
call that person may have placed. The report and the claim page name them beside a cited call. The caller and time checks still read the
first only. None of the three public test phones has such a call.
One such call is still not listed, as before: where a cell lists two entries and either is a name alone
("Alice", then "+19195550102 Bob" on the next line), the second may be the rest of the first, so the call stores
the first and does not list the other. A count or a "no contact" claim about the other can still pass beside it.
Two parties with no role and no owner's mark, one of them the phone's own number, are listed on one side too:
where the phone's owner is confirmed and the direction says that side is the other person's, the checks read
the empty side as the owner's, and the call holds nothing open for a third person.

A side the call's first fields leave empty (the first From, To or Parties column; a UFDR's last field of that
name) is filled from a further one only by an identifier or a party marked the phone's owner. Where a further
field gives it a name alone, or a name alone with no role stands beside it, whose name it is is not known, the
phone owner's perhaps: the call is read by its first fields only, no account is made of those only the further
ones name, and it is listed (`side_named_unsurely`). A number with no role in the first Parties field keeps the
side the direction gives it, and is the one stored, beside a From or To that only a further field gives. One with an identifier and no role, beside a side that only a further
field gives, may be on either side and is listed on both; a side no one else is on is then also listed with "someone who could not be read from it". A number whose direction is not read, beside a column
that gives roles, leaves both sides empty (C12).

Only a callee side whose every party is marked not the owner's disagrees (C5): a group call
lists other callees marked not, beside the owner.

Shapes from the scored import check and the row that now decides each:
- **G1** (a12 Instagram `Call[31]`, `Call[33]`: Role General, Direction Outgoing, one party
  marked the owner's): C8. Mabillon had stored the owner as the callee and dropped the other
  party.
- **Wickr** (a12 `Call[78]`; a13 `Call[6]`, `Call[8]`: Direction Incoming with the owner as
  From): C5 (they were stored incoming).
- **Discord** (ios `Call[96]`, `[98]`, `[99]`, `[101]`: Incoming, one id on both sides, To marked
  not the owner's): C4 (they were stored incoming with one account on both sides).
- **Instagram Status Unknown** (a12 `Call[32]`; a13 `Call[38]`, `[40]`, `[42]`, `[44]`: Direction
  Incoming with Status Unknown): incoming, C5 to C11 by their parties (overseer, 2026-12-25). A
  Status "Unknown" says no more than a blank one, so the stated Direction stands, whatever the
  call's length. "Incoming" says who placed the call, not that it was answered: the checks read
  that from its length. They were unknown by the rule of #297, which still holds for every other
  Status the importer does not read (Cancelled, Busy: `incoming_calls_status_not_read`).

## What it does to a verdict

Before this change the G1 and G2 rows were stored with a definite side or direction the package
did not state. After it they, and every other row above that disagrees, hold no side. What each
check then does (read in code on main 404aa89; the accuracy thread is tracing the claims of the
three phones):
- Sender check (core/audit/checks/sender.py): a message with no sender is listed "has no
  recorded sender" and the check stays inconclusive; it never passes or fails on it.
- Message absences and counts: `incomplete_beside` (core/audit/checks/_common.py) holds them open
  on a message with no sender or no receiver in a chat with a message the party sent or
  received, or in a chat where no message names a side.
- Call absences and "at most" counts need a full extraction (absence.py, count.py); a UFDR
  (fidelity unknown) and an Excel or AXIOM report (curated) are not, so those stay inconclusive
  whatever the sides. An "exactly N" count never carries a claim to supported by code alone
  (rule 3c'). An "at least N" count can only lose rows, so it can only stop passing.

So a disagreeing record can move a verdict from supported or contradicted toward unproven; no
path found in the code moves one toward supported or contradicted. Before the change, a G2 row
could put a received message on the owner's outgoing side, and a G1 row could put the owner as
the callee of a call the owner placed (and drop the other party).
