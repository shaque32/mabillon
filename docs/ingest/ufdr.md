# Cellebrite UFDR import (unverified)

Importer: `core/ingest/ufdr.py` (`UfdrImporter`, importer `ufdr` 0.5.0). It implements
`EvidenceImporter` and writes the same canonical rows as the Excel and PDF importers, through
the same record mapping in `core/ingest/cellebrite_common.py`, so retrieval, checks, rules, the
review screen and the report work unchanged.

**Format support is unverified.** Cellebrite does not publish a full UFDR specification. This
importer was built from public descriptions of the package and of `report.xml`, tested on
synthetic packages (`eval/synthetic/ufdr.py`) and run on three public test-phone packages whose
`report.xml` states `reportVersion` 7.48 (#117, #130; reported in their changelog entries). Its
counts have not been compared with Cellebrite Reader's own (see the last section), so every
import:

- records `"format_support": "unverified"` in its coverage record;
- shows, first among the items to review, that the reader is not yet verified (its record counts
  have not been compared with Cellebrite Reader's own) and that each record should be compared
  with Cellebrite Reader before it is relied on (`format_unverified`), so every UFDR import needs
  review, report version 7.48 included. The coverage headline starts "Unverified format." on the
  case screen and in `mabillon import`, and the report's Limitations say the same;
- records its `reportVersion` as written, and whether it is in the tested set
  (`core/ingest/tested.py`), in the coverage record (`format_check`) and in the audit log
  (`import.format`). The case overview, the setup screen's file list, each claim page that rests
  on the package and the report (Limitations and each such claim) print the same notice:
  "Imported without errors from three public test-phone packages (UFDR report version 7.48).
  Counts not yet compared with Cellebrite Reader. Not tested on your case data." for
  `reportVersion` 7.48 exactly, else "Not tested: Cellebrite UFDR report version <as written>
  has not been tested with Mabillon. Check results against the source tool." (or "(no report
  version stated)"). The notice never changes a verdict;
- imports with `fidelity = unknown`, so no absence or count finding can rest on it, whatever the
  package says about how complete it is.

## What we assumed

Everything below is an assumption to confirm against a real package.

### The package

A zip file (`.ufdr`, or `.zip` if renamed) holding one `report.xml` and the extracted files it
points to (pictures, attachments, databases). `report.xml` is the shallowest member with that
name, case-insensitive; two at the same level are refused. Nothing in the package is extracted
to disk. Encrypted members are not read.

### report.xml

```
project (xmlns http://pa.cellebrite.com/report/2.0, reportVersion, ...)
  sourceExtractions/extractionInfo (type, deviceName, IsPartialData, ...)
  sections/section/metadata/item (name) value           device and extraction details
  decodedData/modelType (type)/model (type, id, deleted_state, decoding_confidence, ...)
    field (name, type)/value                             one simple value (written twice: sides.md)
    multiField (name)/value*                             several simple values
    modelField (name)/model                              one nested model (a Party)
    multiModelField (name)/model*                        nested models (Participants, Messages)
    any other named child (nodeField, ...)               not read; listed as a field not read
    RelatedModels/model*                                 copies of other records (see below)
  taggedFiles/file                                        counted, not imported
```

Element names are matched without their namespace; an unfamiliar namespace is read the same
way and noted. A document type or entity declaration is refused (no external or expanding
entities are ever read). Field names are matched case-insensitively.

| Model type | Imported as | Fields read |
|---|---|---|
| `Chat` | thread + its messages (`Messages`, or any other field holding message models: none is left unread) | `Source` (app), `Id` (thread key), `Name` (title), `Participants` |
| `InstantMessage` (in a chat, or on its own) | `messages`, `message_recipients`, `attachments` | `Source`, `From`, `To`, `Body`, `TimeStamp`, `Direction`, `Folder`, `Status`, `Type` and `MessageType` (the message service only, below), `Attachments` |
| `SMS`, `MMS` | `messages` in one thread per counterpart | `Source` (else `SMS`), `Parties` with `Role` From/To, `Folder` (Inbox, Sent), `Status`, `Body`, `TimeStamp`, `Type` and `MessageType` (the message service only), `Attachments` |
| `Call` | `calls` | `Source` (else `unknown`), `Type` (Incoming, Outgoing, Missed), `Direction`, `Status` (an incoming call whose `Type` or `Status` is Missed, Rejected, Declined or NotEstablished... is missed: Reader 7.48 writes these as Direction Incoming), `TimeStamp`, `Duration` (`[d.]hh:mm:ss[.fff]` or seconds; fractions dropped), `VideoCall` (the call's kind, below), `Parties` with `Role` |
| `Contact` | `contacts`, one row per entry | `Name`, `Entries` (each entry's `Value`) |
| `UserAccount` | the phone's own `accounts` | `Source`, `Username` (else the first entry), `Name` |
| `Party` | accounts | `Identifier`, `Name`, `IsPhoneOwner`, `Role` |
| `Attachment` | `attachments` | `Filename`, `ContentType` (MIME type), a path to the file in the package (`attachment_extracted_path`, `LocalPath`, else the `Local Path` of the `taggedFiles` file its `file_id` names), a stated `SHA256` |

A message's `Type` is not read for direction, only for a word that says it was not sent (docs/ingest/sides.md, row MU). An MMS or e-mail `Subject` is not stored; a record with one is listed (`subject_not_stored`), and so is one whose attachment has a transcript (`attachment_transcript_not_stored`). Every other field that holds a value and is not read is listed in coverage by name, up to 200 names a record type, those of an attachment as "X (of an attachment)" (importer 0.5.5).
Known types not imported yet (`Location`, `Email`, `WebBookmark`, ... see `NOT_IMPORTED_TYPES`)
are listed with their counts; any other type is listed for review as not recognised.

**Message service and call kind** (importer 0.5.0). Stored in the side tables `message_services`
and `call_kinds`, with the value as written, only when a field of the record itself states it. The
model's type (`SMS`, `MMS`), the app, the source and the record's shape are never read for one.

- A message whose `Type` or `MessageType` is `IMessage`, `Sms`, `Mms` or `RCS` (in any case or
  spacing) went by that service. `AppMessage` (a chat app's) states none.
- A call is a voicemail when its `Direction`, `Type` or `Status` is `Voicemail` and the others are
  blank, `Unknown` or a word for a kind of call, as an Android call log's voicemail rows read.
  Beside a direction, or a word saying how the call ended (`Rejected`, `Answered`), no kind is
  stored: it may be a call sent to voicemail (listed when another field says voice).
- Else a call is video when `VideoCall` is True or one of those three says video, and voice when
  `VideoCall` is False or one says voice. `FaceTime`, `Cellular` and `VoIP` name a service or a
  network, so they state no kind. `VideoCall` False on an `Unspecified App Call` states none:
  Reader writes it on every one (34 of 34 on the public iOS 15 phone). Nor does it on a call with a
  `ServiceIdentifier` and no `Source`, whose app is not named either (no public package has one).
- Any doubt stores nothing and lists the record (attention). Fields that disagree, one that names
  another service or kind inside other words (`SMS/MMS` beside `IMessage`, `Missed Video Call` beside
  `VideoCall` False), are `service_columns_disagree` or `call_kind_columns_disagree`; a field written
  twice counts with both its values. A value naming a service or kind only inside other words (`Visual
  Voicemail`), and any other `Type` on the phone's own messaging, is `service_not_read` or
  `call_kind_not_read`.
- No row means the package did not say. An Android phone's own calls carry no `VideoCall`, so they
  have no kind. `Sms` is stored as SMS, but the checks count it toward a claim about SMS only as a
  maybe, as they do iLEAPP's `SMS`.

Measured 2026-12-22 on the three public packages (imported before and after this change): every
message, call, recipient, thread, account and copy-held-twice list is unchanged, and 388 messages
and 205 calls gained a service or kind. On Android 13, 72 texts with one recipient and no
attachment are written `Mms`; they are stored as MMS, as the package states, though they may be RCS
(a guess, not checked).

**Messages held twice** (importer 0.4.0). The public Reader 7.48 packages hold many phone texts
twice, outside RelatedModels: Android 13 writes Google Messages' copy of a message-store row
(its `Identifier` is `content://sms/N` or `content://mms/N`, naming the store's row N; an MMS
store row's `Identifier` is N, an SMS store row has none) beside the store's own row, and some
Google Messages rows twice; iOS 15 writes each iMessage and SMS in two chats with the same GUID.
A later message is not imported when it is the same message as one already imported (the same
GUID or content:// id; the same app message id in the same thread; Google Messages' copy and the
store row it names; or, for an SMS store row with no id, Google Messages' SMS copy in the same
thread) and says the same: sender and recipients (on the phone's own messaging, a phone number
by all its digits, the country code dropped from a number written `+1` and ten digits, since the two
stores write `+19195550100` and `9195550100`; `09195550100` and `9195550100` stay two numbers;
an e-mail address in any case; any other app's user id exactly as written), direction, text,
attachments (each by name, MIME type and the SHA-256 of its file; a message with an attachment
that names no file and no name is never dropped), time within two seconds, and the same deleted state as written (an unknown state matches only an
unknown one); neither may be forwarded, carry an embedded message, be carved or be decoded with
less than high confidence, since the kept row would not show it; and the two must
say the same about their message service, read or not. It is counted
(`rows_skipped.held_twice`, attention, with the first locators) and every one is listed,
uncapped, with the locator of the message kept (`ufdr.held_twice`). What reading it added to
the counters (direction, deleted state, no text, attachment files), the flag counts and lists,
and any account only it named is taken back out, so they describe the messages imported. A
further copy with the same id is a copy of the message kept. A chat whose every message is such a copy stays, empty, and is
flagged (`thread_holds_only_messages_held_twice`, attention, listing its first copy). A store row and its Google
Messages copy pair once each, so a text really sent twice stays two messages. Only SMS, MMS and
messages with a GUID or content:// id are compared; apps number messages per chat, so an app's
message number never matches across threads. One that has the same id or names the same store
row but says something else (the store's MMS text with its emoji written `????`, an
attachment only one of them lists), or says the same in another record state, is imported, flagged (`may_be_held_twice`, attention) and
listed with the message it may repeat in `numbered_copy_records`, so a count over either never
passes. Measured 2026-12-15 on the public packages: Android 13, 159 imported once and 36
flagged; iOS 15.3.1, 0 and 38 (its 30 two-chat copies differ in deleted state: `Unknown` in one
chat, `Intact` in the other); Android 12, 6 and 3. `mabillon ufdr-check` checks each one on its
own (docs/ingest/ufdr_check.md). Memory: the match keeps one small entry (about 300 bytes,
unmeasured) per SMS, MMS or GUID/content:// message for the whole import, so a phone with a
million such messages needs a few hundred MB more; an SMS is looked up by its words in its own
two-second slot and the two beside it, so repeated short texts are not compared one by one.

**RelatedModels.** Public Cellebrite Reader 7.48 packages end many models (chats, messages,
calls, contacts, accounts, locations, cookies) with a `RelatedModels` element holding other
models of the same type, each with an id of its own: the record holding it, decoded again from
another source. On the three public packages checked (2026-10-21) every copied message has the
same text, time, sender, deleted state and attachments as the message holding it, and the
messages of every copied chat match the holder chat's messages one to one; a few spell a
recipient's number differently. Calls, contacts and accounts are copies of their holder too, but
for one call copy that lacks its duration. So a RelatedModels element is never read as part of
the model holding it (its messages are not the chat's, its attachments and parties not the
message's), and its models are not imported. Each copy of a message (also inside a copied chat,
or inside a copy), call, contact or account is counted (`related_copies`, info) and matched to
its holder: a copy must say what the record holding it says, in every field the record's mapper
reads, as written (messages: model type, app, text, time, Direction, Folder and Status, message service, each party with its
side and IsPhoneOwner, parties with no sender or recipient role in order, deleted state,
attachments by count and name, whether it is marked forwarded, and any embedded message (at
every level); calls: app, time, duration, Direction,
Type, Status and VideoCall, parties with each side in order, and deleted state; contacts: name and entries;
accounts: app, identifier and name; a copy from another source points at its own file, so paths
and file ids are not compared), and a copied chat's
messages are matched one to one to the holder chat's messages, so two messages with the same
words in the same second cover two copies, never three. A copy that does not match is listed for
review (`related_copy_unmatched`, attention, at the holder's locator plus `/Related[n]`). Copies
are counted per type in `ufdr.related_copies_by_type`. A call copy matches only with each party
on the same side (a copy that swaps caller and callee is listed). Copies are matched at any
depth: copies inside copies, and chats copied inside a copied chat. A copied chat's messages are
reduced to their content key as each one closes, so a long copied chat is never held whole, and
a content key is kept only for a record that holds copies. A message embedded in another
(`/Embedded[n]`), in a record (an SMS or MMS too) or in a copy, can hold copies too, matched
to it, numbered across all of the message's embedded fields in the order written. A copy held
by a message (a top-level one, one in a chat or one inside a copy) is a message whatever its
type is named. A copy held by a call, contact or account whatever its type is named is matched
to it too, so one of another type is listed. A copy's recovery marks
(carved, decoding confidence) must match its holder's. Copies are matched as each record is
mapped and then dropped. A copied chat's
messages match the holder chat's only when the two chats also say the same around them (app,
id, name and participants, as the message mapper reads them). Copies are numbered across all of
a holder's RelatedModels elements.

Metadata items read (by name, letters and digits only, case-insensitive):
`DeviceInfoExtractionStartDateTime` (extraction time), `DeviceInfoSelectedDeviceName` or
`DeviceInfoDetectedModel` (device, with `DeviceInfoSelectedManufacturer` in front when it is not
already there), `DeviceInfoOSVersion`, `DeviceInfoTimeZone` (stored on the
device; a file that states two different zones, as a report of two extractions can, sets none, and
the coverage page lists both, 0.5.6), and a
Physical Analyzer version item when present (each has other names it is also read under:
`META_KEYS`; `UFED_PA_Version`, the name the public packages use, is not one of them, so their
version is not stored). The extraction type comes from `extractionInfo`
`type`; several different types give `unknown`. Extractions naming more than one device are
refused: Mabillon imports one device per file and cannot attribute the records.

### Mapping

Parties come with their own identifier, name, owner flag and role, so nothing is parsed out of a
display string. From there the rules are the Excel importer's (docs/ingest/cellebrite_report.md):
direction from a stated value first, else from the owner flag (none when the record and its
chat mark the sender's identifier `IsPhoneOwner` both true and false); recipients from `To`
(none when the record has a `To` that names no one readable, such as only `IsPhoneOwner`),
else the chat's participants other than the sender (a member with the sender's identifier,
whatever names the two carry; on the phone's own messaging `+19195550100` and `9195550100` are
one number); a chat with no `Id` and no participants is one thread; a record with no `Source`
but a `ServiceIdentifier` keeps app `unknown` and is counted (a top-level SMS or MMS is stored
under `SMS`, so is not); an SMS thread per counterpart; a
name-only party is
scoped to its chat; first display name seen is kept; the phone's own accounts come from
`UserAccount` and `IsPhoneOwner`. A `UserAccount` without a `Username` takes its first `UserID`
entry, else its first other entry. Picture entries (`ProfilePicture`, `ContactPhoto`: any entry
type naming a picture or photo) hold an image link, so they are never an account's or a
contact's identifier.

Times: UFDR times are ISO 8601 with an offset (`2026-03-05T21:31:00.000-05:00`); the offset is
kept, the time stored in UTC, and the value as written kept in `ts_raw`. A time with no offset
gets no UTC time. Any other form goes through the same parser as the reports, so a day/month
order is never assumed: it is read only when the package decides it or the expert states it
(`date_order`). XML readers turn a raw carriage return into a line feed, so a body keeps a CR
only when report.xml writes it as `&#13;`.

Record states: the `deleted_state` attribute (`Intact` gives 0; `Deleted` or `Trash` gives 1;
anything else, or none, gives NULL). Every value seen is counted in coverage. Mabillon never says a
record was deleted; the flag records what the package stated.

A record with no time value is listed (`no_time`), as the reports' missing time column is.
A message or call whose model `id` repeats an earlier record's (the same record listed twice,
say inside a chat and on its own) is imported once when it says nothing the earlier one does not:
the two are the same, or the later one only leaves fields out. It is listed for review. Compared as
written: words, people, time, direction, folder, status, app, service, record state, attachments
(names and MIME types), forward marks, recovery marks, and a call's length, type and status. A chat's
message that names no receiver is read as sent to the chat's members. One that says anything else is
imported under its own locator, flagged (`same_id_says_something_else`, attention) and listed with
the earlier one in `numbered_copy_records`, so no count over either passes. An original carried
inside another message is still not imported when an earlier record has its id
(`embedded_messages_already_imported`). None of the three public packages repeats an id.

Recovered records: a model marked `carved` (attribute or field) or with a `decoding_confidence`
other than `High` is imported and listed for review by locator, with a count per record type.
The canonical tables have no per-record recovery flag, so the evidence screen does not mark
these records one by one; the coverage list is where the expert finds them.

Attachments: when the attachment names a path that exists in the package, that file is SHA-256
hashed (streamed) and the hash stored. A stated hash that differs from the file is listed for
review; a path missing from the package is listed; an attachment with neither a name nor a file
is listed and not recorded. No other file in the package is read.

## Ids and locators

Ids follow the frozen scheme with the source id as file stem: `msg:`, `call:`, `contact:` ...
`#<entry>`, `att:` ... `:<n>`, `thr:<source>:<app>:<chat key>`, `acct:<source>:<app>:<identifier>`,
`dev:<source>`. Account and thread ids are identical to the Excel importer's for the same phone.

The locator is a short XML path, 1-based, counted in document order per model type across
`decodedData`: `Chat[3]/Messages[17]` is the 17th message of the 3rd Chat, which is
`(//decodedData/modelType/model[@type='Chat'])[3]/multiModelField[@name='Messages']/model[17]`
with the namespace ignored. Top-level records read `SMS[12]`, `Call[4]`, `Contact[2]`.
Metadata items are located as `metadata[<n>]`. No new locator kind was needed: the contract
already says the UFDR locator is an XML path.

## Streaming

The package is hashed in 1 MiB chunks. report.xml is read twice through expat, in chunks: first
for metadata, extractions, the phone's own accounts, per-type counts and the date order; then for
the records, which go to the database in batches of 5,000 rows inside one transaction. A chat's
messages are held until the chat closes (so a chat's own fields can come after its messages);
nothing else is held but the account and thread lists. A 263 MB report.xml with 200,000 messages
imported in about 40 seconds on the build machine; a 26 MB one peaked at about 11 MB of memory.
The package is hashed again before the transaction commits; if it changed, nothing is stored.
Both reads must count the same records of each type, and the same messages in chats, and every
message the second read counts must be imported or listed as skipped, or nothing is stored.
report.xml states no count per type to compare with: the `ModelCount` attribute on `project`
did not equal the number of records on the public packages, so it is not used.

## Coverage

The payload is the reports' (docs/ingest/coverage.md) with `layout: "xml"` (record types, not
sheets), `format_support`, per-type `flag_counts`, and a `ufdr` block: the report member and its
SHA-256 and size, namespace, report version, extractions (and which say partial data), metadata
read and where, tagged files, package files and how many were hashed, model counts per type, and
the record states seen. Codes added: `format_unverified`, `carved`,
`decoding_confidence_not_high`, `attachment_file_not_in_package`, `attachment_hash_differs`,
`attachment_without_name`, `duration_unread`, `no_time`, `partial_extraction`,
`rows_skipped_same_id_as_an_earlier_record`, `same_id_says_something_else`, `forwarded`, `service_not_read`,
`service_columns_disagree`, `call_kind_columns_disagree`, `call_kind_not_read`,
`embedded_message_not_imported`, `related_copy_unmatched` (attention);
`several_extractions`, `unknown_namespace`, `package_files`, `tagged_files`, `record_states`,
`attachment_files_hashed`, `attachment_files_encrypted_not_hashed`, `chats_without_messages`,
`related_copies`, `related_copies_matching_a_record` (info).

## Not imported yet

Tagged files and examiner tags or bookmarks (`bookmarked` stays NULL), locations, emails, web
history and the other types above, message language, files not attached to a message, and the
`source_index`/`extractionId` link from a record to its extraction.

## Checked against public samples (2026-10-15)

No public UFDR made by Cellebrite with a license that allows this use could be found or reached.
Public phone images (Josh Hickman's on Digital Corpora, NIST CFReDS, the Cellebrite CTFs) are raw
extractions, not Reader reports: making a UFDR from them needs Physical Analyzer, which needs a
Cellebrite license and Windows. Two third-party samples were run through `mabillon ufdr-check` and
every record was compared by hand with report.xml. Neither is in the repo.

| Sample | Where it is from | Records | What it showed |
|---|---|---|---|
| `test.ufdr` from FlorianRudolf/autopsy-udfr (LGPL-2.1, commit 6f8f66d, SHA-256 `43d5eedc...c812`) | Hand-made and anonymised by that project's author from a report version 5.3.1.0 package (German case fields) | 4 messages, 2 contacts, 1 attachment, an Email and 2 InstalledApplication (not imported) | An Attachment can name its file only through `file_id`, a `taggedFiles` entry and its `Local Path` (Windows separators). Mabillon did not follow it, so the file was never hashed. Fixed. |
| IPED's UFED model fixtures (GPL-3, sepinf-inc/IPED commit 129ce8f) wrapped in a minimal report.xml shell | IPED's tests, one described as a synthetic sample of the PA 10.10 message model | 13 messages, 5 attachments, 2 UserAccounts | A UserAccount whose first entry is a `ProfilePicture` got the picture's link as the phone owner's account identifier. Fixed. |

Forwarded messages: a message marked `Forwarded` (in its `Labels`, in a plain `Label` field, by a
`ForwardedMessageData` model or an `OriginalSender` (importer 0.5.5), or on a `MessageLabel` or
`QuotedMessageData` in its `MessageExtraData`) is listed for review (`forwarded`, attention). A
message carrying a forwarded or quoted original (`EmbeddedInstantMessage`, nested or not) is
listed too (`embedded_message_not_imported`); the original's text and attachments are not
imported, and never as the forwarder's words. Every such message id goes, in full, into the
coverage record under `forwarded_records`, and downstream fails closed
(`core/ingest/forwarded.py`): the model's supports or contradicts on it is stored as
complicates, a check resting on it is inconclusive, the sender check never names the forwarder
as the writer, and the claim page and report warn. The Excel importer does the same for a
`Label` cell reading Forwarded. Since the schema change Arsh signed on 2026-10-16, both importers
also set `messages.forwarded = 1` on such a message; the UFDR importer fills
`messages.forwarded_from_raw` with the embedded original's sender, as written, when the package
names exactly one (never guessed). A quote is not a forward: `forwarded` stays NULL. The sender
field still shows the forwarder. The fail-closed handling is unchanged, and a case made before
the columns existed keeps only the coverage list.

Picture entries (`ProfilePicture`, `ContactPhoto`) are never identifiers; how many were skipped
is counted (`picture_entries_not_identifiers`, info). A `taggedFiles` id listed twice with
different paths links to no file: such attachments are not hashed and are listed
(`tagged_file_ids_repeated`, `attachment_file_ambiguous`, attention, shown under Limitations).

A system message ("You joined the group") is imported as a message from a party
named "System message", with direction unknown unless the record states one (row M11' of
docs/ingest/sides.md). These samples are not Cellebrite output, so they move nothing to
verified.

## Before calling it verified

1. An expert runs `mabillon ufdr-check` on a real UFDR on their own computer
   (docs/ingest/ufdr_check.md). Nothing leaves the computer except the check's shareable
   report, which holds no case content. The package itself never goes into the repo or a prompt.
2. The report compares Mabillon's import with report.xml record by record and lists every record
   type, field and value shape Mabillon did not read.
3. The expert opens the sampled records (20 of each kind, in the private file) in Cellebrite
   Reader and compares sender, recipients, time and offset, text, record state and attachments,
   and notes the counts Reader shows per category.
4. Fix what differs, add a synthetic variant that reproduces each difference, then set
   `FORMAT_SUPPORT = "verified"` in `core/ingest/ufdr.py` in the same change and say which
   package versions were checked. Deciding whether a UFDR can count as a full extraction (and
   support absence findings) is a separate, explicit decision.
