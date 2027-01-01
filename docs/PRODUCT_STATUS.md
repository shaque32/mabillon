# Mabillon product status

The technical source of truth for what Mabillon (formerly Baker) does today. Every statement is
checked against code, tests or recorded runs. Where something exists only on an unmerged branch,
or is only reported in a changelog entry or project record, it says so.

- **As of:** 2027-01-01 (status refresh after #408, #411, #413, #416, #417, #419, #420, #424, #423,
  #422, #425, #427 and #428)
- **main:** `b19bd892` (merge of #422), and #425, #426 and the citation checker (#427), which merge
  together with this refresh. Everything merged up to them is covered.
- **Verified on:** main `45ffb96` for every version below, read from the code at that commit, except
  the constants changed since, re-read at main `ab3978e` or later: rules 0.8.1 (#335, re-read at
  `3cae9a2`), claims prompt v1.1 with the claim proposal checks and 1,500-character limit (#305,
  re-read at `4eb28b0`), citation tracer 0.5.1 (#331; 0.3.1 since #369, 0.5.0 since #376, 0.5.1
  since #388, re-read at `21654f0`), and the versions #289 set, re-read at `1c3e59c`: contracts and
  schema 0.10.0, `leapp` 0.4.0 (0.4.1 since #341, re-read at `0d41274`; 0.4.2 since #307, re-read at
  `bf703c0`; 0.4.3 since #369 and 0.4.4 since #336, re-read at `21654f0`), report 0.45.0 (0.45.2
  since #370, re-read at `906655e`; 0.47.0 since #369 and 0.48.0 since #388, re-read at `21654f0`),
  assumption filler 20 (21 since #311, re-read at `2063484`; 22 since #354, re-read at `aed8800`; 23
  since #312, re-read at `fd4bb2a`; 24 since #332, re-read at `4125399`; 25 since #303, re-read at
  `7192e65`; 26 since #304, re-read at `8d25ce0`), retriever 0.3.0, alternatives 1.1.0 (1.2.0 since
  #323, re-read at `418c014`) and the check versions (count 1.5.0, absence 1.2.0, sender 1.3.0, time
  1.3.0 (1.4.0 since #307, re-read at `bf703c0`; 1.5.0 since #304, re-read at `8d25ce0`; count
  1.5.1, absence 1.2.1 and caller 1.0.1 since #308, re-read at `38a4eb3`), weekday 1.1.1,
  same_account 1.0.2; absence 1.3.0, caller 1.1.0, count 1.6.0, sender 1.4.0, time 1.6.0 and weekday
  1.2.0 since #323, re-read at `418c014`), affidavit reader govdoc-pdf/5 since #365, re-read at
  `d382116`, validation scorer 1.8.0 since #367, re-read at `8380143`, and absence 1.3.1, caller
  1.1.1, count 1.6.1, sender 1.4.1, time 1.6.1, weekday 1.2.1 and alternatives 1.2.1 since #372,
  re-read at `906655e`, and import check 1.3.2 since #369, bundle format 1.4.0 since #388 and rules
  0.8.1 again, re-read at `21654f0`. Every version that #391 to #418 changed was re-read at
  `eabfcd7`: rules 0.11.0, report 0.60.0, quote check 1.2.1, assumption filler 42, retriever 0.4.2,
  alternatives 1.2.5, the checks absence 1.4.5, caller 1.2.5, count 1.6.8, sender 1.4.4, time 1.6.9,
  weekday 1.2.7, same_account 1.0.4, contact 1.1.0, nearest_record 1.1.4 and claim_weekday 1.0.0,
  phone-zone hold 1.1.0, `ufdr` 0.5.6, Cellebrite Excel and PDF 0.5.5, AXIOM 0.4.6, `leapp` 0.4.7,
  `ufdr-check` 0.6.5, affidavit reader govdoc-pdf/6, claim proposal guard 1.2.0, claim type rules
  1.4.0, claim place rules 2.2.0, claim day rules 1.0.0 (switched off), claim link rules 1.0.0 (eval
  only), testability step 0.5.0, Context Restore matcher 1.2.0, request letter 1.2.0, import check
  1.4.6, validation scorer 1.10.0, claim extraction check 1.1.1 and citation tracer 0.16.0; bundle
  format is still 1.4.0. Every version that the PRs after #418 changed was re-read on the code this
  refresh merges into: report 0.65.1, quote check 1.2.4, assumption filler 46, retriever 0.4.4,
  alternatives 1.2.7, the checks absence 1.4.13, caller 1.2.10, count 1.6.16, sender 1.4.11, time
  1.6.14, weekday 1.2.12, same_account 1.0.10, contact 1.1.7 and nearest_record 1.1.10, phone-zone
  hold 1.1.1, `leapp` 0.4.8, testability step 0.8.0, identity proposer 1.1.1, Context Restore
  matcher 1.3.0, pipeline 0.2.4, bundle format 1.7.0 and citation tracer 0.22.2. The 2026-12-17
  refresh applied the 52 pending `docs/changelog/` edits of the PRs merged from #248 to #325, set
  `Where:` to main on the 77 entries of the PRs merged from #246 to #325, and took each PR's merge
  date from GitHub; the 2026-12-19 refreshes applied the pending edits of #326, #302, #329, #316,
  #337 and #334, and the 2026-12-20 refreshes those of #335, #305, #289, #344, #341, #346, #350,
  #307, #308, #311, #354, #312 and #332, and the 2026-12-21 refreshes those of #303 and #304, and
  the 2026-12-22 refreshes those of #323 and #365, and the 2026-12-24 refreshes those of #367, #372
  and #370, and the 2026-12-25 refresh those of #382, #369, #376, #380, #379, #336, #386 and #388,
  and the 2026-12-31 refresh those of #391, #394 (with #364, #389 and #392), #398, #396 (in place of
  #383, #384 and #385), #399, #403, #397, #402, #405, #404, #400, #406, #401, #407, #415, #410, #412
  and #418, and the 2027-01-01 refresh after it those of #420, #408, #411, #413, #416, #417, #419,
  #424, #423, #422, #425, #427 and #428 (#393, one entry of #394, one of #399 and one of #404 record no
  status change; #358, #359, #363, #371, #373 and #381 record no status change; #387 adds the
  CodeRabbit review steps to CLAUDE.md, with no entry; #328 and #340 change a developer review skill
  and #330 adds a design doc, none with an entry; #331 and #345 record no status change). None
  re-ran `make check` or `make eval` (section 10 is still the 2026-11-08 run, with later figures
  marked reported), re-ran any timing, benchmark or validation figure (each is marked reported, with
  its hardware and date), or re-checked line numbers outside section 12 rows 1, 2, 6 and 8.
- **Source labels:** **main** (merged, checked in code), **open PR #N** (not merged),
  **reported** (a run recorded in a changelog entry or project record, not re-run here),
  **unverified** (built or claimed, not measured).
- **Rule version:** 0.11.0 on main (`core/audit/rules.py`; 0.3.0 #98, 0.4.0 #166, 0.5.0 #228,
  0.6.0 rule 3d' #275, 0.7.0 rule 3d'' #288, 0.8.0 #316, 0.8.1 #335; 0.9.0 rule 1c, 0.10.0 rule 3e' and
  0.11.0 rules 2d and 3g; 0.9.0 and 0.10.0 signed by Arsh 2026-12-24, 0.11.0 on 2026-12-25; all three
  merged in #391; section 6).
  **Contracts and schema:** 0.10.0 on main (`core/contracts.py`, `core/schema.sql`; 0.4.0
  forwarded columns #89, 0.5.0 `sent_by` and `each_way` #172, 0.6.0 person aliases #181, 0.7.0
  case events #201, 0.8.0 counsel reviews and the checked and counsel_reviewed bases #228, 0.9.0
  source kind `leapp`, signed by Arsh 2026-11-16, #264; 0.10.0 message services, call sides and
  kinds, signed by Arsh 2026-12-09, #289).
- **Quote check:** 1.2.4 on main (1.2.0 #76; 1.2.1 #398: no quote takes in the bar between two texts
  of one record; 1.2.2 #411; 1.2.3 #417: no quote cuts a number, an amount or a word short; 1.2.4
  #408: a quote in a script without spaces between words may start and end inside a run of letters),
  recorded on every run and printed in the report (`core/audit/quotes.py`, `VERSION`). Since #91 it
  also appears, with the Mabillon build and rule versions, in the report's top line, on the case
  overview screen and in the eval's `run.json`, and each model run's seed is in the report's
  versions table.
- **Report version:** **0.65.1 on main** (`core/report/html.py`, `REPORT_VERSION`). Since 0.10.0
  (#108): 0.11.0 a scoped bundle's report says what it left out (#104); 0.12.0 Examiner activity
  section (#111); 0.13.0 the product named Mabillon (#127); 0.14.0 each verdict traced and "What can
  be checked again" (#131); 0.15.0 states the local repeat-check result for the tested model file
  and prompt (#136); 0.16.0 a stance rationale with a forbidden word is withheld per item, with an
  expert acknowledgment logged before sign-off (`core/review/withheld.py`, #138); 0.17.0 lists the
  expert's names for each device (#139); 0.18.0 each source's tested or "Not tested" notice (#145);
  0.19.0 Native Messages holds iMessages and SMS together (#155); 0.20.0 to 0.30.0 the new look, the
  challenge and testability marks, rules 0.4.0, one-side counts and aliases (#149, #159, #162, #163,
  #166, #167, #172, #174, #178, #181); 0.31.0 case events (#201); 0.32.0 number names (#209); 0.33.0
  and 0.34.0 quoted words (#217, #218); 0.35.0 first-run fixes (#223); 0.37.0 plain verdict reasons
  (#216); 0.38.0 rules 0.5.0 labels (#228); 0.39.0 a refusal quoting the claim's words is cited
  (#235); 0.40.0 a phone time zone the examiner gave is listed in Limitations as the examiner's
  statement (#253); 0.41.0 a Timeline row cites the message words, call party and raw printed time
  it names, so source text never stops the report (#267); 0.42.0 a Why line names the tier after the
  assumption's quoted text (#306); 0.43.0 cited names and Timeline sentences kept whole, counsel
  reviews shown as counsel's (#299); 0.44.0 a paragraph read whole across page breaks and footnotes
  (#300); 0.45.0 message services and call kinds (#289); 0.45.1 explanation lines say only what
  their rows show, wording only (#372); 0.45.2 what two phones each hold of one exchange is counted
  by pairing the messages one to one, by words and time (#370); 0.47.0 a time LEAPP holds as a bare
  count of seconds is named beside the value ("printed 1706799845 (UTC epoch seconds)"), not inside
  it (#369; 0.46.0 was set aside for another change); 0.48.0, one number for the PRs merged together
  in #388: a name that holds a word Mabillon never prints is listed under the claim as a record's
  value (#380), a Timeline sentence no longer ends at a short month before its day or at a rank
  (#379), and a zone the expert gave a phone the import found to have changed zone is listed in
  Limitations as set aside, with who gave it and when (#336); 0.49.0 a near miss is listed for the
  expert with what differs, and a claim an expert said is wrong about its own date says so, and what
  that does not mean, under its verdict (rule 1c, #391); 0.50.0 a supported claim that two sides
  exchanged messages says so when its count of a message from each side is still open (rule 3e',
  #391); 0.51.0 a claim that states a number says which counted records an expert dismissed, or why
  the accepted ones do not make the number (rules 2d and 3g, #391); 0.53.0, one number for the
  second merge group (#394; 0.52.0 was never used): an exhibit's count of quoted messages leaves out
  the names and times printed beside them (#389), a record whose service is stored says so on its
  line under the Native Messages note (#364), a record from another day than an "on or about" date
  says so, and the timeline's chips say where a record is (At the stated time, Not at the stated
  time, Order or distance stated) and name the negations and time words it does not read; 0.54.0 a
  cited message that holds two different texts, or a call that names several callers or callees,
  says so (#398); 0.54.1 a claim whose type the examiner set back after the audit says so, and a
  paragraph that opens mid-sentence, may be the rest of the one on the page before, or holds a
  raised number that may be a footnote's mark says so (#396, in place of #383 and #384); 0.54.2 a
  claim whose typed words do not fit it, beside a call that may hold them, says so (#399); 0.55.0
  the phone-zone answers in Limitations and the waits line beside a window (#403); 0.56.0 under an
  exhibit line not found, the messages that hold the same words with other symbols or numbers are
  shown (#401); 0.58.0 a record with no usable time is shown as such, with what the file prints
  (#407; 0.57.0 was not used on main); 0.59.0 a cited message its file does not show as sent says
  what its columns say and that no sender is stored, and a sent MMS from a LEAPP output says it may
  have gone to more people than it names (#410); 0.60.0 the Timeline does not compare a phone the
  examiner said was in another zone, and says when a phone's zone is stated by its file alone or in
  words Mabillon does not read (#412); 0.60.1 the Timeline reads a time with no zone beside it in
  the zone the document states for all its times (#419); 0.61.0 an account the export shows by name
  only is marked so and never joined with another of that name (#411); 0.62.0 a claim with a word no
  check reads is not tested and names the word, and a time called approximate or a round call length
  says why it stays open (#413); 0.63.0 a change after the audit to something it read is named and
  asks for a full audit, a confirmed override stays an override with its note, and a record decided
  for other words of its claim is asked about again (#416); 0.64.0 quoted lines that are one and the
  same message are said to be, an exhibit's search is out of date once a file is added or replaced,
  and several days in one phrase are read (#417); 0.65.0 irrelevant answers are counted apart from
  the ones Mabillon could not use, and a claim names the records the AI gave no usable answer about
  (#408); 0.65.1 a number nobody is tied to that may be a party's is named under "at most",
  "exactly" and "no contact" (#423). Each entry in `docs/changelog/` names its own bump.
- **Importers (main):** Cellebrite UFDR `ufdr` 0.5.6 (`core/ingest/ufdr.py`; 0.3.0 #117, 0.3.1 #130,
  0.3.2 #145, 0.4.0 #297, 0.4.1 #299, 0.4.2 #318, 0.4.3 #322, 0.4.4 #325, 0.5.0 to 0.5.3 #364 and
  #394, 0.5.4 #398, 0.5.5 #410, 0.5.6 #412); Cellebrite Excel and PDF 0.5.5
  (`core/ingest/cellebrite_common.py`; 0.3.0 #129, 0.3.1 #139, 0.3.2 #145, 0.4.0 #297, 0.4.1 #299,
  0.4.2 #318, 0.4.3 #322, 0.4.4 #325, 0.5.0 to 0.5.3 #364 and #394, 0.5.4 #398, 0.5.5 #410); Magnet
  AXIOM 0.4.6 (`core/ingest/axiom.py`; 0.2.0 #116, 0.2.1 #145, 0.3.0 #297, 0.3.1 #299, 0.3.2 #318,
  0.3.3 #322, 0.3.4 #325, 0.4.0 to 0.4.3 #364 and #394, 0.4.4 #398, 0.4.5 #410, 0.4.6 #412). Since
  #364 (via #394) the three keep each message's service and each call's kind where the export states
  them (AXIOM's field names unverified on a real export); an app's own notice with no stated
  direction is stored with direction unknown, not as received (0.5.1, AXIOM 0.4.1); a call's Status
  "Unknown" leaves the direction the export states as it is, and every Direction, Type and Status
  column is read, in any order (0.5.2 and 0.5.3, AXIOM 0.4.2 and 0.4.3); a field a record writes
  twice with two values is never settled by the first (0.5.4, AXIOM 0.4.4, #398), and a call that
  names several people on one side stores the first and holds "no contact" and counts open for the
  others; a message whose file does not show it as sent (a draft, one that failed) has no direction
  and no sender (0.5.5, AXIOM 0.4.5, #410); a file that states two different zones for the phone
  sets neither and lists both (`ufdr` 0.5.6, AXIOM 0.4.6, #412). iLEAPP and ALEAPP output `leapp`
  0.4.8 (`core/ingest/leapp.py`; 0.1.0 #264, 0.2.0 #268, 0.3.0 #274, 0.3.1 #297, 0.3.2 #299, 0.3.3
  #337: an ALEAPP phone with no battery-table zone takes it from Samsung Digital Wellbeing's zone
  change log when that log names one zone only; 0.4.0 #289: message services and call kinds; 0.4.1
  #341: a database LEAPP read under two paths, such as a Magisk mirror, stores each record once;
  0.4.2 #307: a sent MMS's From is the phone's own account only when it is a number of 7 or more
  digits that no SMS, MMS or Google Messages row on the phone names as a party, at most two such
  numbers, and every messages table was read; 0.4.3 #369: raw times and message texts exactly as
  LEAPP wrote them, and an output where one message id names two messages is refused in plain words;
  0.4.4 #336: every zone source of the pinned parsers; 0.4.5 #394: a blank cell in Samsung's zone
  change log is not another zone (v6 amendment 8, signed 2026-12-25); 0.4.6 #410: a message its
  table does not show as sent has no direction and no sender, one call on several rows is one group
  call, a sent MMS may leave out receivers, and a module LEAPP says did not finish leaves its app
  not read in full; 0.4.7 #412: keeps when the phone recorded its zone, for the phone-zone hold;
  0.4.8 #420: a LEAPP run on one file is a curated report, not a full extraction): phone messages,
  calls and contacts, and the chat and app call tables that matched a UFDR of the same public phone;
  every other artifact is listed as not imported, and a table missing a column it reads is not read;
  a LAVA database over 2 GB (or a smaller one the computer lacks memory to load) is read from a
  temporary plain copy, removed (best effort) when the import ends; the Android zone is read from
  ALEAPP battery usage v4 and v9; since 0.4.4 also from iLEAPP Biome Device.TimeZone, ALEAPP Device
  Health Services battery tables and a bug report's zone, and a powerlog name whose stated offset it
  lacks sets no zone; a phone with no one zone has its known zone spans recorded and listed on the
  coverage page, not yet read by checks (#336); zone names that are one clock over the phone's
  records (the same UTC offset at every instant from its first to its last dated record) set one
  zone, the name recorded last, with every name on the coverage page (#297). Since #145 each records
  `format_check` and an `import.format` audit entry (format notice version 1.1.0,
  `core/ingest/tested.py`). UFDR, AXIOM and LEAPP record `FORMAT_SUPPORT = "unverified"`. A
  message's sender is never stored among its receivers, and a To naming no one readable stores none
  (#322). Since #325 the UFDR, Cellebrite Excel and AXIOM importers follow one side and direction
  table (`docs/ingest/sides.md`): a record whose statements disagree is stored with direction
  unknown and no side, and listed. `mabillon ufdr-check` 0.6.5 (`core/ingest/ufdr_check.py`; 0.3.0
  #130, 0.4.0 #297, 0.4.1 #318, 0.4.2 #322, 0.5.0 #325, 0.6.0 to 0.6.3 #364 and #394, 0.6.4 #398,
  0.6.5 #410) checks the same table, with the message services and call kinds.
- **Other versions (main):** identity proposer 1.1.1 (`core/identity/links.py`; 1.1.0 #139: name
  words keep a designation's number, so SUBJECT-1 and SUBJECT-2 are two people; 1.1.1 #416: a chat's
  member list and its own id name nobody); check versions (`core/audit/checks/`): same_account
  1.0.10 (1.0.2 #289; 1.0.3 #394: a Skype id written with and without "8:" is one id; 1.0.4 #394: a
  name that is part of the other holds it open; 1.0.8 #411: nor do two spellings of one number, or a
  name shown with no identifier, tell two accounts apart; 1.0.10 #416), contact 1.1.7 (#394: a
  number or e-mail address that is only in a contact list is looked up by the name the claim quotes;
  an examiner still accepts it; 1.1.4 #411; 1.1.7 #417), absence 1.4.13 (1.0.2 #264: a record with
  no receiver, or a source that read only some apps, blocks PASS; 1.1.0 call-only absences #287;
  1.2.0 #289; 1.2.1 #308: a call that names neither side holds it open; 1.3.0 #323: rows that may
  hold a party's number in another spelling hold it open, and a row that may name one line twice
  never decides; 1.3.1 #372, wording only; 1.3.2 #392 (via #394), wording only: a time LEAPP holds
  as a bare number says it is UTC epoch seconds; 1.3.3 #394: a source's "Mms" may be RCS, and only
  LEAPP output tells a phone's services apart; 1.3.4 #394: a call whose direction does not bear out
  its sides does not say who placed it; 1.4.0 #394: a call not shown answered holds a claim of no
  contact open instead of contradicting it; 1.4.1 #394: one Skype id; 1.4.2 #394: "on or about" a
  day passes on that day or stays open; 1.4.3 #398: a call written with two lengths above 0 was
  answered; 1.4.4 #407: a date before 1990 or more than two days after the import is no usable time;
  1.4.5 #410: a message with no words and no attachment is never contact found, and a sent MMS that
  names another receiver holds it open; 1.4.6 #419; 1.4.7 #411: a call on any app counts where the
  claim names none; 1.4.8 #413; 1.4.9 #416; 1.4.11 #423: "found none" is not said past a number
  nobody is tied to; 1.4.12 #425; 1.4.13 #428), sender 1.4.11 (1.2.0 #257, 1.3.0 #289, 1.4.0 #323: a copy from
  another spelling of the party's number, or of a phone's own line, is open; 1.4.1 #372, wording
  only; 1.4.2 #394: "Mms" may be RCS; 1.4.3 #394: one Skype id; 1.4.4 #398: a record that holds two
  different texts leaves the sender open; 1.4.8 #411: a phone with no confirmed user, or an account
  with two, never shows who wrote; 1.4.10 #416: a name saved with another number holds it open;
  1.4.11 #417), weekday 1.2.12 (1.0.3 #264, 1.1.1 #289, 1.2.0 #323: a quote copy on another spelling
  of a party's number keeps it from passing; 1.2.1 #372, wording only; 1.2.2 #392 (via #394),
  wording only; 1.2.3 #394: "Mms" may be RCS; 1.2.4 #394: one Skype id; 1.2.5 #398: two texts in one
  record leave the day open; 1.2.6 #407: no usable time; 1.2.7 #410: a sent MMS that names another
  receiver, or a message not shown as sent, leaves the day open; 1.2.8 #419; 1.2.9 #411; 1.2.11
  #416; 1.2.12 #417), time 1.6.14 (1.1.0 #257; 1.1.1 #264: a message or call that names no sender or
  no receiver holds them open; 1.2.0 a call row that leaves the phone's side blank is the phone
  owner's, #273; 1.2.1 #287; 1.3.0 #289; 1.4.0 #307: a received phone message (Native Messages) from
  a LEAPP source, iLEAPP or ALEAPP, that stores no receiver is to the phone's owner, by the
  device_owner stipulation; 1.5.0 #304: a call's stated length or "answered" fails when every call
  between the two sides in the window has another recorded length (policy P1), and a call that may
  fit with a number tied to no one keeps it open; 1.6.0 #323: the same copy, or a call on such a
  spelling that may be the claim's call, keeps it from failing; 1.6.1 #372, wording only; 1.6.2 #392
  (via #394), wording only; 1.6.3 #394: "Mms" may be RCS; 1.6.4 #394: one Skype id; 1.6.5 #394: "on
  or about" a day; 1.6.6 #394: a call logged at 0 seconds never contradicts a claim that gives only
  a longest length; 1.6.7 #398: a record that holds two different texts is never the message found;
  1.6.8 #407: no usable time; 1.6.9 #410: a message the source does not show as sent never dates or
  fails a claim; 1.6.10 #419: words that leave room for a time never contradict a record they can
  mean; 1.6.11 #411: calls on every app are looked at where the claim names none; 1.6.12 #413: a
  time called approximate and a round call length leave a near record open; 1.6.13 #416; 1.6.14
  #417), count 1.6.16 (1.2.1 #264: at most and exactly need every counted app read in full; 1.3.0
  and 1.3.1 look-alike rows, #265; 1.4.0 call counts, #287; 1.4.1 rows with no words within 2
  seconds may be one message and hold a count open, #334; 1.5.0 message services, #289; 1.5.1 #308:
  a call that names neither side holds an exactly or at-most call count open; 1.6.0 #323: rows that
  may hold a party's number in another spelling hold an exactly or at-most count open; 1.6.1 #372,
  wording only; 1.6.2 #394: "Mms" may be RCS; 1.6.3 #394: a call whose direction does not bear out
  its sides does not say who placed it; 1.6.4 #394: one Skype id; 1.6.5 #394: "on or about" a day;
  1.6.6 #398: a record that holds two different texts is a look-alike of a row with either; 1.6.7
  #407: no usable time; 1.6.8 #410: a message with no words and no attachment is never counted and
  holds "exactly" and "at most" open; 1.6.9 #419: a vague time whose readings give two counts stays
  open; 1.6.10 #411: "no more than" and like bounds are read, and a phone's name or number is no
  count; 1.6.11 #413; 1.6.12 #416; 1.6.14 #423: a number nobody is tied to that may be a party's
  holds "exactly" open, and "at most" when it could pass its number; 1.6.15 #425: also where that
  side is the phone's own number, or a party's number may be written another way; 1.6.16 #428: also
  where the phone's own line is the other party's), caller 1.2.10
  (`core/audit/checks/caller.py`, #255; 1.0.1 #308: a call that names neither side, or only the
  phone's own side, or on a phone no party owns only one party's side, holds it open; 1.1.0 #323: a
  call on another spelling of a party's number holds it open and is named; 1.1.1 #372, wording only;
  1.1.2 #392 (via #394), wording only; 1.2.0 #391: a claim that states one minute with "about"
  passes on the call between the two sides that began in it, when no other call between them may
  have; 1.2.1 #394: a call with a number nobody is linked to may hold a fail open; 1.2.2 #394: one
  Skype id; 1.2.3 #394: "on or about" a day; 1.2.4 #398: a call that writes two lengths above 0 was
  answered; 1.2.5 #407: no usable time; 1.2.7 #419; 1.2.8 #411; 1.2.9 #413; 1.2.10 #416);
  nearest_record 1.1.10 (`core/audit/checks/nearest.py`; 1.0.0 #391: run only when a core
  assumption's own checks all stayed open, it names one near record from a closed list of shapes for
  an expert to confirm under rule 1c, and decides nothing itself; 1.1.0 #391: a call placed the
  other way in the stated minute; 1.1.1 #394: no near miss in time when the claim's date is
  approximate; 1.1.2 #398; 1.1.3 #399; 1.1.4 #407: no usable time; 1.1.6 #419; 1.1.7 #411; 1.1.8
  #413: a message within half an hour of an approximate time is no near miss; 1.1.10 #417);
  claim_weekday 1.0.0 (`core/audit/checks/claim_date.py`, #391: calendar arithmetic on a weekday the
  claim writes right before a full date with its year, template `claim_date`; no record is retrieved
  and no model is asked); phone-zone hold 1.1.1 (`core/audit/zone_hold.py`, signed by Arsh
  2026-12-25; 1.0.0 #403, 1.0.1 #405, 1.1.0 #412, 1.1.1 #419; section 2 row 6); assumption filler 46
  (`FILLER_VERSION`, `core/audit/assumption_filler.py`; 6 #253, 7 #255, 9 #257, 10 #261, 11 #263, 12
  #265, 13 #273, 14 #279, 15 #282, 16 #283, 17 #285, 18 #287, 19 #300, 20 #289, 21 #311, 22 #354, 23
  #312: beside a call row with no caller row, words that say which way the call went keep a core
  event (an expert carries the direction); beside such a row a call claim is code-checked only in
  one of a closed list of direction-free sentence shapes (`_DIRECTION_FREE_SHAPES_RE`), and any
  other sentence keeps a core event; only a closed list of direction-free words may stand there
  (`_CALL_FREE_WORDS`), a word beside a side must be a neutral link, and quoted words a row does not
  read keep a core event; in every claim, a length unit with no number, a bare "second" and a span
  word (until, through, since) outside the kept window are words no check reads; 24 #332: a weekday,
  a time zone or (beside a call row) an app word outside the kept window that no row reads keeps a
  core event; 25 #303: an 'after/before X verbed' clause is a second act, so a row with no quote
  keeps no clock time; 26 #304: a claim that its one call was answered gives the call's time row a
  length of 1 second to a day, read only beside a caller row; 27 #391: a `claim_date` row for a
  weekday before a full date; 28 to 39 #394 (section 2 row 5); 40 #399; 41 #404; 42 #407: "no
  contact before" a date runs from the phone's first record with a usable date; 43 to 46: section 2
  row 5); retriever 0.4.4 (`core/audit/retrieval.py`; 0.3.0 #289; 0.4.1 #394: two spellings of one
  Skype id are one account; 0.4.2 #398: a copy on another phone is found by either text of a record
  that writes two; 0.4.3 #411; 0.4.4 #417: any shape of quote mark); alternatives 1.2.7
  (`core/hypotheses/explain.py`, #289; 1.2.0 #323: a row that may name one line twice reads with no
  side; 1.2.1 #372, wording only; 1.2.2 #392 (via #394), wording only; 1.2.3 and 1.2.4 #394: "Mms"
  may be RCS, one Skype id; 1.2.5 #407: no usable time; 1.2.6 #411: calls that name one side count
  as the owner's; 1.2.7 #416); claim proposal guard 1.2.0 (`core/claims/guard.py`; 1.1.0 #301, 1.2.0
  #396); claim type rules 1.4.0 (`core/claims/safe_type.py`, #396); claim place rules 2.2.0
  (`core/claims/places.py`, #396, on: picks at most one earlier place a paragraph cites to send
  beside it in claim proposal, section 7); claim day rules 1.0.0 (`core/claims/days.py`, #396,
  switched off: `ON = False`); claim link rules 1.0.0 (`core/claims/links.py`, #396, eval only: the
  app never creates it and has no setting for it); government document reader `govdoc-pdf/6`
  (`core/ingest/govdoc.py`, #300, #365, #396 in place of #384); challenge step 1.0.0
  (`core/audit/challenge.py`); testability step 0.8.0 (`core/audit/testability.py`; 0.3.0 #265;
  0.4.0 #399: it refuses a repair of "X told Y, (quote)" when a call may hold the words, as filler
  40 does; 0.5.0 #404: a repair's sender row must be the writer the claim's own words name, filler
  41; 0.6.0 to 0.8.0 follow fillers 43 to 45, #419, #411, #413); Context Restore matcher 1.3.0
  (`core/restore/match.py`; 1.1.0 #389, 1.1.1 #398, 1.2.0 #401, 1.3.0 #417); request letter 1.2.0
  (`core/report/letter.py`, #389: the draft says only what the case shows); pipeline 0.2.4
  (`core/pipeline.py`; 0.2.0 #104, 0.2.1 #299, 0.2.2 #413: an error on one claim leaves that claim
  not tested and does not stop the audit, 0.2.3 #416, 0.2.4 #408); reproducibility bundle format
  1.7.0 (`core/bundle/export.py`; 1.3.0 #299, 1.4.0 #388, 1.7.0 #416); validation scorer 1.10.0
  (`eval/validation/score_hickman.py`; 1.4.0 #259, 1.4.1 #262, 1.5.0 #263, 1.6.0 #271, 1.7.0 decided
  recall and the always-Unproven baseline on the card, `--plan v5|v6` bars, #294; 1.8.0 #367; 1.10.0
  #418: `--repeat` refuses pass 1's own run as its repeat; 1.9.0 is open PR #390's); import check
  1.4.6 (`eval/validation/import_check.py`, eval only; #319, #321, #322, #324, #325, #369; 1.4.0 to
  1.4.3 #364 and #394, 1.4.4 #398, 1.4.5 #410, 1.4.6 #418: every row an import stores is compared,
  not only the sample, except the `NOT_COMPARED` list in `eval/validation/import_file.py`); claim
  extraction check 1.1.1 (`eval/probe/claim_extraction.py`, eval only; 1.1.0 #396, 1.1.1 #418);
  citation tracer 0.22.2 (`eval/fidelity/trace_citations.py`, eval only; #299, #320, #331, #369,
  #376, #388; 0.6.0 #392 and 0.8.1 #394, 0.8.2 #398, 0.8.3 #399, 0.8.4 #403, 0.9.0 #397, 0.9.1 #405,
  0.10.0 #400, 0.12.1 #401, 0.14.0 #407, 0.15.0 #410, 0.16.0 #412, 0.16.1 #419, 0.20.0 #417, 0.21.0
  #408, 0.21.1 #423, 0.22.2 #427); key-evidence loss report 1.0.0 (`eval/loss_report.py`, #148).
- **Build stamp:** before #91, the version a report printed was `PIPELINE_VERSION`
  ("0.1.0", `core/pipeline.py`), a constant that cannot tell two builds apart. #91 (merged
  2026-10-18) also records each run's release (`pyproject.toml`, 0.0.1 today) and git commit, with a flag when
  tracked files had uncommitted changes, in the run's config as `build` (`core/build.py`), and
  prints them in the report, on the overview screen and in `run.json`. An installed copy has no
  `.git`: it reads the commit from the installer's `BUILD_INFO.json` (Windows already writes
  one; #91 makes the Mac installer write one, with whether the copied files differed from the
  commit). A folder made by `git archive` (the zip the Mac guide starts from) names its commit
  in `core/BUILD_COMMIT`. Where changed files are unknown (Windows, an unzipped archive), the
  stamp says "uncommitted changes not checked", as does an installed copy recorded clean (its
  files cannot be rechecked). A rules-only re-run also names the build its evidence came from.
  GitHub's own "Download ZIP" should fill `core/BUILD_COMMIT` in the same way; not checked.
- **Signed prompts on main:** stance v1.1 (local model) and v1.2 for a cloud model only (`stance_cloud.md`: v1.1 plus the told-frame sentences, signed 2026-10-15, #93), reviewer v1.1, claims v1.2 (signed 2026-12-25, #385, merged in #396: adds the earlier sentences that give a missing date, table row, name, number or message; v1.1 signed 2026-12-15, #305: keeps each record's details in one claim, keeps qualifiers and scope, types a claim by its strongest part; both unmeasured), claim days v1.0 (`claim_days.md`, signed 2026-12-25, #396; switched off in the app since 2026-12-29, `ON = False` in `core/claims/days.py`, so no request is sent; no result on the product's model yet), assumptions v1.0,
  testability agent v1.2 (`agent_testability.md`, signed 2026-11-04; v1.0 #159, v1.2 #211)
  (`core/audit/prompts/`). Stance v1.4 (`eval/probe/stance_v1_4_draft.md`, #182) is v1.1
  reordered for speed; it is not signed, and its Mac test led to no prompt change (#187).
- **Name:** the product is Mabillon. The command is `mabillon`, with `baker` kept as an alias for
  a release (`pyproject.toml`, #128). File format ids and the `baker_version` field keep the
  development name.

**Newer changes:** merged entries in `docs/changelog/` marked `Status doc: pending` are not yet
applied here and win where they differ (`python tools/changelog.py pending` lists them). One
status refresh PR applies them after merges; feature PRs do not edit this file.

## 1. What Mabillon is

Mabillon (formerly Baker) is a local app for defense forensic experts. It reads a government document (affidavit or
report) and the phone extraction reports. It splits the document into claims and marks each
claim supported, contradicted or unproven, with cited evidence. The expert runs it in a browser
on their own computer (`mabillon serve`, http://127.0.0.1:8765). Mabillon also opens in its own
window (`mabillon serve --window`; the Mac apps in ~/Applications and the Windows Start-menu
shortcuts), WebKit on a Mac and Edge WebView2 on Windows; seen working on a Mac 2026-11-06,
unverified on a Windows PC (#219). Cases live in ~/Mabillon/cases
and settings in ~/.mabillon; ~/Baker and ~/.baker are read when only they exist, and `BAKER_*`
variables are still read beside `MABILLON_*` (#128). Correctness matters more than
coverage: one wrong "supported" is the failure that counts most.

## 2. Pipeline (main)

| Step | What happens | Code | Model? |
|---|---|---|---|
| 1. Import | Opens each input read-only and SHA-256 hashes it. The browser case workflow also copies it into the case folder, and the importer refuses to store a copy whose bytes no longer match the upload's hash (nothing is stored; `tests/test_import_changed.py`, #88); `mabillon import` on the CLI reads the original path and keeps no copy. In an encrypted case each copy is renamed input-<random> once its import is stored; the real name is in the encrypted database (#230). Every evidence source shows a format notice (#145, section 8 item 1). A message whose file does not show it as sent (a draft, one that failed) has no direction and no sender, and one with no words and no attachment is no message for a count or an absence (#410). A date before 1990 or more than two days after the file's import is no usable time (`core/usable_time.py`, #407). A LEAPP run on one file is a curated report and shows no absence (`leapp` 0.4.8, #420) | `core/ingest/`, `core/casework/cases.py`, `cli/main.py` | No |
| 2. Normalize | Writes canonical rows; every row has a `source_ref`; times stored UTC with the original offset and raw value | `core/ingest/`, `core/schema.sql` | No |
| 3. Enrich | Full-text search, local time, derived record text | `core/enrich/` | No |
| 4. Claims | Splits the document into paragraphs; the case's model proposes atomic claims; the expert edits the list. Code moves a communication, timing or count proposal that rests on something outside the phone's records to a type checks alone cannot support, logged and shown, and the examiner can set the model's type back in one logged step (`core/claims/safe_type.py` 1.4.0, #396). "Accept all" leaves for one-by-one decisions a proposal that does not say which record it means (`core/claims/guard.py` 1.2.0), leaves out or changes a limit of its paragraph (`core/claims/limits.py`), or writes a name, number, date or time its paragraph does not (#379, #396). A full stop or comma the model put inside a closing quote mark is moved out, and that claim always waits for the examiner (#396). Set up shows where the document gives a proposed claim's missing date, table row or cited paragraph, and never picks a date (`core/claims/pointers.py`, #396). Before each paragraph's call, code picks at most one earlier place the paragraph cites (table rows or a cited paragraph's sentences, none when two could be meant) and sends it beside the paragraph; a claim may quote only the paragraph or that place (`core/claims/places.py` 2.2.0, `core/claims/extract.py`, #396); the day an earlier paragraph gives is built and switched off (`core/claims/days.py`, `ON = False`) | `core/claims/` | Case's model: local 14B, or on a cloud case Opus 5.6 or 5.5, as the case chose (#254, #422) |
| 5. Assumptions | Fills fixed templates per claim type; values must be tied to the document or case data, or the proposal is refused. A message's quoted words must sit inside quotation marks; a party the claim writes only as the one written to is never the sender; coverage is judged only on proposals that fit their template (#160). A count of "times" is refused; counts of calls (#169) and of one side's messages ("X sent Y three messages") or "exchanged" messages (at least one each way, never failed on one side's silence; #172) are filled, though #160 first refused them; a phone the claim writes as one side of such a count is its exact owner, an "exchanged" claim the model gave as one event is read as that count, and a direction count whose claim quotes anything but a side's name is refused (#255). Code adds a meaning assumption on the claim's one quoted message (a message quote may follow its recipient and app, 'wrote to Y on App'; none when the claim quotes two messages; #255) and a sender for the writer the claim names; every quoted message needs a sender; runs record the filler version. Code reads a call's parties from the claim on the one app it names; the time check reads a call with an app as that app's calls only. stated_sender reads more wordings of a message's writer; a phone written as an account is its own accounts on the named app; counts may be written in words (#164). It also reads native calls by number, one number written several ways as one party, a text message's number written on no app on the case's one app of a phone's own messages (never in the call log, never for a count or an absence), bare digits as the WhatsApp id holding exactly those digits (#255), writers from "instructed ..., writing" and "after receiving it from", part-day ranges on a stated day, and open no-contact ranges ("never", "before", "since") to the extraction's first or last dated record; a no-contact claim between one phone and one other party reads the phone as its own accounts, through its exact owner by confirmed stipulation, with the other party read from the claim's words (a number on every app the claim leaves open, an address only on an app it names), and refuses otherwise (#255); code-made assumptions say "Filled from the claim's wording." (#169). A person is read by their name or by an alias the expert entered (whole only; an alias two persons share matches neither) (#186). It reads a whole day tied to an event the expert entered (the day of, the day before or after, N days before or after; one-day events only; schema 0.7.0, #201). Code reads who placed a call from a claim's plain wording ("placed a call to", "called", "received a call from", "missed a call from") as a caller assumption (identity), with a core event assumption beside a missed call; a phone written as one side of a plain call clause counts as a side for a call count (#255). A communication, timing or count claim is tested only when every person it names, the one a quoted message went to included, is tied to the records its assumptions test, and a day it dates from another day has a time range (#257). A claim that times one act from another ("six minutes later"), or times what a message refers to, gets no time range from its stated time (#261). A communication, timing or count claim with words no check reads gets a code-made event that only an expert can carry; a message row gets the app the claim names; a row a check reads gets no minute range for a time stated to the second (#265). The filler refuses a person_identity naming no account, handle, time or quoted message, on a communication, timing or count claim, only when it names one person, the one confirmed owner of a phone whose accounts are exactly theirs, and every phone and app it names is one of their phones or an app their phones' accounts hold (a shared owner, another phone or another app keeps the row); reads "connected" beside a tested call length; reads a call 'that was answered (or connected) and lasted ...', 'placed a call from the TARGET PHONE to ...' (its exact owner only) and an unlabelled id beside a name (one account only) for its caller row; and times 'a call from SUBJECT-2's number, (919) ...' as the number when a core identity row ties them, with a core event row for the rest (#273). It reads who placed a call written with an ordinal ('a second Signal call', the ordinal keeping a core event) or with the other side named by what the log shows ('the party displayed as "X"', an account side only), and reads a stated length as tested only where it is the length a row tests, so any other stated length ('a 30 second call that lasted about two minutes') keeps a core event and the claim stays Unproven (#279). More ways to name a call's other side as a saved contact or a phone number ('the phone number "X"', '"X" (a number)', '"X", who is his contact') keep a core event, so such a claim stays Unproven until an expert accepts that part (#282). It reads no clock time for the second of two acts a claim joins in order (', after which X wrote', 'followed by', 'and then'), nor gives a quoted message that an answer answered the answer's time, and a row with no quote in a claim of two acts keeps no clock time unless the claim puts both acts at one time, so such a claim goes untested rather than tested in a borrowed window (v5 fidelity audit, V150; #283, #285). The claim's paragraph is read whole across page breaks and footnotes (filler 19, #300). A claim writing only "iMessage" or only "SMS" reads that stored service on an app holding both (filler 20, schema 0.10.0, #289). Every quoted span of a claim is read whole: words, digits or symbols no row's quoted words cover keep a core event, though added sentence punctuation (. , ; : or a lone dash or apostrophe) does not; an added ? or ! inside the quote holds the claim (filler 22, #354; filler 23, #312). Since #391 and #394 (fillers 27 to 39): a weekday right before a full date with its year gets a `claim_date` row (filler 27); a stated length "just over" or "nearly" a number has a far end on its own side of it, and waits for an examiner before Supported (28); a count of calls by who placed them or by kind, and an absence of calls one side placed, are read from a closed list of sentences (29); a claim's own clock time after a phrase such as "about six minutes later" is read, and how long after what is left to the examiner (30); who placed a call on no named app is read when its other side is a person the expert named or a display name on one account (31); no contact of any kind between a phone and one other party is read from a closed list of sentences, and a record contradicts it while finding none leaves it Unproven (32); a number or e-mail address only in a contact list is looked up by the name the claim quotes (33); a Skype id with and without its "8:" prefix is one id (34); a date or a call length is read only when the words beside it leave it as it is, and two separate days are never read as one range (35); "on or about" a day passes on that day, stays open on every other, and shows the examiner the records within 3 days of it (36); a date is read as the act's and a length as the call's only when they are the claim's own (37, 38); and a date and a call's length are read only when the whole claim is one of the plain sentences the code writes out (`core/audit/plain_sentence.py`) and names only people, phones, accounts and apps of the case, and a length only between the call's two parties; otherwise the claim stays Unproven (39, which replaces the word lists of 37 and 38). A claim that one party "told" the other some words stays Unproven when no typed message settles it and the log holds a call in the claimed time that may be theirs, and a quoted message is never tied to the person the claim says it was sent to (40, #399). A quoted message is tied only to the person the claim's own words name as its writer (41, `core/audit/named_writer.py`, #404). "No contact before" a date runs from the phone's first record with a usable date (42, #407). A zone the document states for all its times, or beside a time, comes before the phone's, and one Mabillon does not read means the claim is not tested; an open date or time ("before March 12", "after 9 p.m.") runs to the phone's own first or last record or its day's edge, never to the model's guess (43, `core/audit/document_zone.py`, `core/audit/loose_time.py`, #419). A phone's name or number is no count, bounds such as "no more than" are read, and "a text message" is any phone message service (44, #411). Each word of a claim outside its quotes is one that changes nothing, one a check used, or left over: a left-over number, name, date, app, denial or limit leaves the claim not tested and is named, and any other leaves it to the expert (45, `core/audit/whole_claim.py`, #413). A person's id is never taken over by somebody named after them (46, #416) | `core/audit/assumption_filler.py` | Case's model (#254) |
| 6. Checks | Deterministic checks: sender, identity, caller (#255), timing, weekday, count, absence. The sender check fails only when a record or a confirmed fact says the sender is someone else (a phone's own account, a confirmed link, or a copy the owner's phone received), and the sender and time checks never judge words that are only part of a sentence of a message (#257). The time check reads a call row that leaves the phone's side blank as the phone owner's call, by the one confirmed device_owner stipulation (#273), and reads a received phone message from a LEAPP source (iLEAPP or ALEAPP) with no stored receiver as to the phone's owner by the device_owner stipulation (#307). A call row that names neither side holds an absence, an exact or at-most call count and a caller open, and is cited; a call row that names only the phone's own side, or on a phone no party owns one that sets only one party's side, holds a caller open (#308). The absence check is inconclusive, never a pass, when a party holds no account on an app the claim names (#255); absences scoped to calls alone are tested on every app's calls, and call counts with no app named on the phone's own call log (#287). Rows that may hold a party's number in another spelling or form ("+1 X", "1X", "X", "tel:", an extension, seven digits, a chat app) hold absences, exact and at-most counts, the caller, time (a quote, or a call's length, also with one party and the phone) and weekday checks open; no two spellings are read as one party's, a phone's own line written another way is held the same way, and a row that may name one line twice, in two spellings, never decides (#323). A call's stated length or 'answered' fails when every call between the two sides in the window has another recorded length (policy P1); a call that may fit with a number tied to no one keeps it open (time check 1.5.0, #304); a message or call that such a number may put between the two sides holds an "exactly" count open, and an "at most" count it could take past its number (count 1.6.14, #423), also where that side is the phone's own number or may be written another way (count 1.6.16, #425, #428). Words that leave room for a time (before, after, shortly after, midnight, the night of) never contradict a record they can mean (#419); a time called approximate and a round call length leave a near record open instead of contradicting the claim (#413). A claim that names no app is checked against calls on every app; an account two people use decides nothing between them; an account shown by name only is one account per chat (#411). A call not shown answered holds a claim of no contact open instead of contradicting it (absence 1.4.0); a call logged at 0 seconds never contradicts a claim that gives only a longest length (time 1.6.6); a call whose direction does not bear out its sides does not say who placed it (absence 1.3.4, count 1.6.3); a source's "Mms" may be RCS, and only LEAPP output tells a phone's services apart (#394). A record that holds two different texts is never settled by one of them (#398). When a claim states one minute with "about" and a call between the two sides began in it, the caller check passes on that call if no other call between them may have (caller 1.2.0, #391). When a core assumption's own checks all stay open, `nearest_record` may name one near record (a message a word or two off, the exact words at another time or on another app, a call off by an hour, 12 hours, a day or the zone's offset, a call placed the other way in the stated minute), and `claim_weekday` checks a weekday the claim writes beside a full date; neither decides, and an expert's confirmation makes the claim Contradicted under rule 1c (#391). A pass or fail read in a zone only the file states is judged again in one zone per UTC offset that day (and, for a window over an hour, with its two ends in two zones); when another zone gives another result it is stored inconclusive and waits for the examiner's answer about the phone (`core/audit/zone_hold.py` 1.1.1, signed 2026-12-25; #403, #405). A LEAPP phone's own zone records cover a claim's window only when one stands within a day of each end and no more than 25 hours of the window in a row lack one (#412) | `core/audit/checks/` | No |
| 7. Retrieval | Structured filters plus keyword ranking, with surrounding messages and the other phone's copy | `core/audit/retrieval.py` | No |
| 8. Stance | Labels one record against one assumption: supports, contradicts, complicates or irrelevant. Code stores a label on a record that is not the quoted message of a one-message assumption as complicates (a near miss) or irrelevant, never supports or contradicts (#220) | `core/audit/stance.py` | Case's model: local 14B, or on a cloud case Opus 5.6 or 5.5 (#68, #254, #422); `PROBE_PASSED` lists both at medium effort with the cloud prompt, stance v1.2 (Opus 5.5 signed 2026-10-20, #101; Opus 5.6 signed 2026-12-31, #422) |
| 9. Quote check | The label's quote must appear verbatim in the record, or the label is dropped. With #76 (version 1.2.0) the quote must also take in a letter or digit of the record's own fields: Mabillon's words in a rendered line ("call from") or a placeholder ("(no name)", "unknown") cannot verify it alone. A quote may cut no number, amount or word of the record short (1.2.3, #417). An irrelevant answer that quotes no words is valid and counted as irrelevant; a quote in a script without spaces may start and end inside a run of letters; the claim names each record with no usable answer (1.2.4, #408) | `core/audit/quotes.py` | No |
| 10. AI review | Optional second pass on supporting items; off by default | `core/audit/review.py` | Case's model (#254) |
| 11. Verdict | `decide_verdict` applies rules 0.11.0 (0.5.0 #228, 0.6.0 #275, 0.7.0 #288, 0.8.0 #316, 0.8.1 #335, 0.9.0 to 0.11.0 #391) | `core/audit/rules.py` | No |
| 12. Invariants | Re-checks each decision against stored records; a violation rolls back the claim and fails the run | `core/audit/invariants.py` | No |
| 13. Review | Expert accepts, dismisses or reopens evidence and confirms verdicts; hash-chained audit log. Each page the examiner opens is logged as a page view; the Examiner activity page counts one person's visits, time and decisions from them (#397), with a CSV and `mabillon activity` (`core/review/activity.py`, #111). The expert acknowledges each withheld model rationale before confirming or overriding the claim's verdict (`rationale.acknowledge` in the audit log, #138). A confirmed override stays an override, with its note. A form that is out of date is refused. A record decided for other words of its claim is asked about again (#416) | `core/review/` | No |
| 14. Report | HTML report with findings, limitations, source hashes, model runs and rule version. Each decided claim traces its verdict per core assumption: what the rules relied on, who proposed it (model, code or expert) and the expert's step; a "What can be checked again" section says verdicts re-derive from recorded labels and decisions, and that a hosted model's labels cannot be regenerated exactly (#131). A stance rationale that uses a forbidden word is withheld from its row and listed under Withheld model rationales; Mabillon's own text is still checked whole (#138). A name that holds a word Mabillon never prints is listed under the claim as a record's value and never stands in one of Mabillon's sentences; if one of Mabillon's own lines ever held such a word, that claim is named as not shown and the rest is written (report 0.48.0, #380). Same inputs, versions and expert decisions give the same report hash, time fields masked; it agrees with the review screen on each claim's status, verdict and evidence ids (`tests/test_report_consistency.py`, synthetic case01) | `core/report/` | No |

Each claim is committed when it finishes, so the expert can review early claims while the audit
runs, and a stopped run resumes from stored model outputs (`core/pipeline.py`,
`core/audit/_local_model.py`). Claims whose core check already failed are not sent to the stance
model, because their verdict cannot change, except a claim whose only failed core check is its
count: its records are labelled so the expert can review them (rules 0.11.0, #391; up to 20 more
model calls for each assumption of such a claim).

`docs/ARCHITECTURE.md` was corrected to match in the same change as this refresh. Retrieval uses no
embeddings, and the translator (`core/audit/translation.py`) is not called by the pipeline, the CLI
or the UI. Non-Latin quotes are flagged for a human reader instead. The shipped UI is the local
browser screen in `ui/`.

## 3. Models and their exact jobs

| Model | Where it runs | Jobs | Status |
|---|---|---|---|
| Qwen3-14B Q4_K_M (GGUF, Apache-2.0, sha256 `500a8806…81f0`, n_ctx 8192) | Expert's computer, llama-cpp-python, `flash` runtime | Every model job (claim proposal, assumption filling, stance labels, optional AI review, testability step) of every case not opted in to cloud | main |
| Claude Opus 5.6 (default) or Opus 5.5, medium effort, chosen per case | Anthropic API, with a key set up on the expert's computer (Mabillon-supplied or the firm's own) | Every model job (claim proposal, assumption filling, stance labels with the cloud prompt v1.2, AI review, testability step) for cases the expert opted in; stance gated by `PROBE_PASSED` (Opus 5.5 signed 2026-10-20; Opus 5.6 signed 2026-12-31), which gates the whole case's cloud use | main (#68; entry #101; every job #254; Opus 5.6 #422) |
| mDeBERTa-v3-base classifier | Training on cloud CPU | Candidate small stance model | branch only (#50, closed unmerged); runs 5 to 7 (2026-10-15 and 16) trained on data from #79's generators and #87's (both merged), and none is a candidate on dev; run 8's data, a fresh draw of run 7's generator, is delivered; runs 1 to 4 did not pass the go bar |
| Claude Sonnet 5.5, Haiku 5.5, Opus 5.5 | Anthropic API | Benchmarks only, in `eval/bench/` | main (eval only) |
| DeepSeek V4.1 Flash, Kimi K3.1 Pro and nine other open-weight models | OpenRouter (hosted) | Benchmarks only, in `eval/bench/open_bench.py`; stance on the signed probe set, and case01 for the two that passed (section 7) | main (eval only, #225). Plan C would have hosted DeepSeek V4.1 Flash for every job (section 5); not built, and superseded by #250 |

The local model file is pinned by SHA-256 and checked before loading (`core/audit/_local_model.py`,
`packaging/windows/pins.json`). Every model call is stored with model hash, prompt hash,
parameters and seed, and identical calls reuse stored output. Each claim's audit-log entry
binds its stored model calls by SHA-256 (#104). A repeat check (2026-10-24, MacBook Air M4,
macOS 15.6.1, llama-cpp-python 0.3.36; reported) found the 14B's stance answers with prompt v1.1
byte-identical on the GPU when asked again, after a fresh load and across two case01 audits
(105/105, 105/105, 85/85); CPU only kept every stance and quote but reworded 7 of 20 rationales.
Other machines and runtime versions are not measured (#136).

## 4. The "judge": how Opus is used

There is no model judge of verdicts in Mabillon. The word "judge" does not name any component.

- **Verdicts come from code or the expert.** `core/audit/rules.py` (`decide_verdict`, rules
  0.11.0) is the only automated verdict path. The expert can also override a verdict (screen or
  `mabillon verdict --set`), which `core/review/actions.py` `override_verdict` writes directly,
  without the rules, under the expert's name in the audit log. An override to Supported needs at
  least one supporting item the expert accepted on an observed record of a core assumption, and
  cites those items; the bundle verifier replays them (#205). One exception: when the rules
  had supported the claim by code checks alone (rule 3c'), an override back to Supported keeps
  the checked basis and its cited checks, with no evidence (#228). No model, local or cloud, writes a
  verdict, an identity link or a confirmation.
- **What Opus does (#68, on main; opted-in cases since #101).** It runs every model job of an
  opted-in case (#254): claim proposal, assumption filling, stance labels, the AI reviewer when
  it is on, and the testability step; each job keeps its signed prompt and sends only the text
  that prompt names. Claim proposal sends one paragraph at a time and, since #396, beside it at
  most one earlier place of the same document that the paragraph cites (table rows or a cited
  paragraph's sentences, picked by code; section 7); no request holds the whole document. As the stance labeler, for one (assumption, record) pair it returns a
  label, a quote and a rationale. It is a remote HTTPS call to
  `api.anthropic.com` (`core/llm/cloud.py`), pinned so a stray `ANTHROPIC_BASE_URL` cannot
  redirect it, using the key the expert saved (one Mabillon supplies,
  or the firm's own with zero data retention), from `$MABILLON_ANTHROPIC_API_KEY` (`$BAKER_ANTHROPIC_API_KEY` still read); in an encrypted
  case, the key saved in the case, encrypted under the case key (`case.cloud-key`); else
  `~/.mabillon/cloud.json` (owner-only file); a key pasted in an encrypted case goes in that file for every case
  unless the expert picks this case only (#302). For stance, only the filled-in stance prompt is sent: assumption,
  record, nearby messages, claim text and a group chat's member list. That is up to 20
  messages either side of the record with device-local times, senders' handles, numbers, saved
  names and confirmed people, and the record's full text (an attachment's file name, never the
  file); never a locator, file hash or the case name (`docs/SECURITY_PRIVACY.md` section 5,
  #133). Input files and the case database are never sent.
- **When Opus is used (#68, #254).** Chosen per case at setup: Fast (Opus, recommended, per
  CLAUDE.md signed 2026-11-09) or on this computer; nothing is pre-chosen and the app proposes
  claims and audits only once the expert chooses (the command line, `mabillon claims` and `mabillon
  audit`, still runs a case with no choice on the local model). Only when all hold: the expert
  attested for this case that the protective order allows cloud AI; the case is not marked as
  concerning sexual material or conduct involving a minor, or someone presented as one (CSAM,
  enticement, sextortion or trafficking; #256); a key is set up; and the model passed the signed
  stance test at its configured effort with the cloud stance prompt
  (`core/audit/prompts/stance_cloud.md`, v1.2, which only a cloud model reads) (`PROBE_PASSED` in
  `core/llm/cloud.py`). That list holds two entries, both at medium effort with the cloud prompt:
  Opus 5.6 (signed by Arsh 2026-12-31, #422) and Opus 5.5 (2026-10-20, #101). The case keeps the
  model it chose in its audit log, so a later default never moves it; a case from before the choice
  stays on the model that answered it last (#422). An account Anthropic has not approved for Opus
  5.6 with zero data retention gets an error for every request: the audit pauses at its first
  question and says to choose Opus 5.5 or this computer; tested against a stand-in API only (#422).
  With v1.2, Opus 5.5 met the bars on the signed set and on new held-out items (section 7). A case
  that chose Fast whose cloud model cannot run (no key, or a model not in `PROBE_PASSED`) waits in
  the app with the reason instead of running on the local model (#254). The choice is stored in the
  case's hash-chained audit log. A case on this computer runs every job on the local 14B.
- **Failure handling (#68, every job since #254).** If the cloud fails mid-case, in any job, the audit pauses
  (`CloudPaused`, `core/audit/_local_model.py`); the expert retries the cloud or re-runs the
  whole case locally, so one case never mixes models. A cloud case needs no local model: the
  app skips the local model check before a cloud audit. Every request body, of every job, is written to the
  case's hash-chained audit log (`cloud.sent`) before it is sent, and nothing is logged as sent if
  the client cannot be built. Timeout 120 s, 2 retries. A cloud answer that failed its quote or
  format check is asked again on a re-run rather than reused. Each answer is logged as
  `cloud.received` (API-reported model, message and request ids, raw-output SHA-256, #104). The decrypted key is dropped from
  memory when a cloud audit ends.
- **Opus's influence on verdicts.** Indirect, through its labels, and bounded by the rules:
  - A "supports" label never makes a claim SUPPORTED by itself. An expert (or counsel, a tier
    nothing in the app writes yet) must accept it, or code checks alone carry a communication,
    timing or count claim with no label used (rule 3c', rules 0.5.0, #228), except a claim
    naming a person a confirmed phone-owner stipulation covers, which waits for the expert (rule
    3c'', rules 0.8.0, #316).
  - A "complicates" label blocks SUPPORTED except one nobody reviewed on a core time assumption
    whose checks all passed and named records, with every non-dismissed "complicates" on that
    time unreviewed, on a code-checked claim with a core identity assumption (rule 3d', rules
    0.6.0, #275), or whose core assumptions have no person_ids (rule 3d'', rules 0.7.0, #288; filler 21 adds a core identity row, which needs the expert, to
    a checked claim with a time row when a person it names is tied to the records only through an
    account, so 3d'' never reads such a claim as naming no person, #311), and with no accepted support on an observed record of a core assumption; that one is
    listed for the expert.
  - A "contradicts" label never makes a claim CONTRADICTED by itself (rules 0.3.0, #98). On a core
    assumption, until an expert accepts it (and unless a failed check or another accepted
    contradiction already decided the claim CONTRADICTED), the claim stays UNPROVEN and the screen and report
    say "Contradiction found, confirm to finalize". On a non-core assumption it never
    contradicts, even accepted; until dismissed it blocks SUPPORTED. The per-claim-type allow-set `_AUTO_CONTRADICT`
    (`core/audit/rules.py`) is empty. An expert can dismiss any label, and a dismissed label
    stops counting.
  - In the Opus case01 run, all 5 CONTRADICTED verdicts came from failed code checks; none came
    from a model label alone.
  - **Known risk:** on the signed probe set (P001-P105), Opus calls same-day "X told the owner..."
    denials and undated denials "contradicts" (4 of 15 contradicts wrong in each arm). That was with
    stance v1.1. Since rules 0.3.0 (#98) such a label no longer makes a claim CONTRADICTED on
    its own; the expert sees "Contradiction found, confirm to finalize", and an expert who
    accepts one still makes the verdict wrong. The cloud prompt, v1.2 (#93), removed every such
    answer in the Opus tests (section 7).
- **Claim proposal and assumption filling on Opus, the October benchmarks.** Opus missed both pre-set bars (claim
  recall 80% vs 90%; sheet-free audit 60% accuracy vs 80%), recorded in
  `/mnt/project-files/baker/cloud-first/steps-check/RESULTS.md`. The same-test comparison Arsh
  chose (2026-10-15, `eval/bench/fair_steps.py`) ran in two halves: Opus (2026-10-16, medium,
  $5.23) claim splitting 95%, audit without the sheet 70%, lenient fills 75%, sheet values 3 of
  20; the 14B (2026-10-19, Mac, eee8d15) 90%, 55%, 60%, 4 of 20; 0 false supported in both.
  Both steps then stayed local under the written rule
  (`/mnt/project-files/baker/cloud-bench/2026-10-16/fair-14b-vs-opus/DECISION.md`); one run per
  arm. CLAUDE.md signed 2026-11-09 (#250) lets every job of an opted-in case run on the cloud
  model, and #254 moved them; the later Opus measurements are the gate 9 timing (2026-12-06)
  and the claim extraction check (2026-12-15) in section 7.

**Merge state:** #68 merged to main 2026-10-15 (`ed0a3a8`), with the CLAUDE.md wording Arsh approved
(07:29Z). `PROBE_PASSED` lists Opus 5.6 (#422) and Opus 5.5 (#101) at medium; a case the expert opts
in uses the one it chose.

## 5. External services

- **main:** `core/` makes no network calls except for a case the expert opted in to cloud AI (below). No telemetry. The UI serves only 127.0.0.1. Each launch makes a random screen key held in an
  HttpOnly cookie; requests without it are refused, so other accounts on the computer cannot read
  an open case (`ui/screen_key.py`, #215). On a Mac or Linux, case folders, their inputs and backups
  are owner-only (0700, inputs 0400, case.key 0600); a key file asking for costlier key derivation
  than Mabillon writes is refused unread; the screen drops a connection idle for 30 seconds (#326,
  `tests/test_local_hardening.py`). The
  installers download the pinned model file once at install time (`packaging/`).
- **#68 (on main; used for opted-in cases since #101; every job since #254):** one network integration in `core/`: one HTTPS request (up to three with retries) to the Anthropic API per
  model call of an opted-in case: per (assumption, record) stance pair (493 requests in the
  2026-10 Opus case01 runs, stance only), and per claim proposal, assumption-filling, reviewer
  and testability call (259 calls for the whole 2026-12-06 case01 timing, section 11; reported).
  The cloud client trusts only the computer's own certificate store, never SSL_CERT_FILE or
  SSL_CERT_DIR, and uses a proxy set in HTTPS_PROXY; the SDK's debug logging and its
  OpenTelemetry tracing are held off, so no request body reaches the app's log or a trace (#296,
  `tests/test_privacy_leaks.py`).
- **eval only:** `eval/bench/claude_bench.py` and `eval/bench/cloud_steps.py` (#68) call
  the Anthropic API on synthetic data, as benchmarks. `eval/bench/open_bench.py` (#225) calls
  hosted open-weight models through OpenRouter on synthetic data, as a benchmark.
- **Sign-in, built and off (#243, merged 2026-11-08).** `account/`, outside `core/`, checks an
  Ed25519-signed license; `account/client.py` is the only file that would connect, to
  https://account.getmabillon.com only, with nothing from a case, each request logged to
  ~/.mabillon/account/account.log first. It is off on main (`account.SIGNIN_ON = False`, no
  signing keys): the Settings page (`/account`) says this version has no accounts, `/signin/done` answers 404, every audit starts as before and
  nothing connects. The license server (`workers/license/`) is not deployed.
- **Plan C, a Mabillon-hosted model (decided, not built, superseded).** Arsh decided on 2026-11-07 that the
  app, input files and case database stay on the expert's machine and only filled-in prompts go
  to a Mabillon GPU server, as the default for ordinary cases, still opted in per case; local
  mode stays for cases marked as concerning sexual material or conduct involving a minor, and for
  strict protective orders. On
  2026-11-08 he chose to move every model job there (stance, claim proposal, assumption filling,
  the AI reviewer and the agents), with DeepSeek V4.1 Flash as the model (project records). On
  2026-11-09 Arsh signed CLAUDE.md wording that replaced it (#250; the plan C wording, #245, was
  closed unmerged): the only cloud model in `core/` is Claude through the Anthropic API, with a
  key from an organization that has zero data retention in writing, Mabillon runs no server, and
  cloud AI is the default choice for an ordinary case. None of plan C is on main: the server
  pieces are open draft PR #244 (`deploy/model_server`, not used by the app); there is no client
  for it in `core/llm/`. No zero-retention agreement is signed yet (#250, "Open"). DeepSeek V4.1
  Flash has been measured as a stance labeler only (section 7).

## 6. Rules and models together

| Outcome | What it needs (rules 0.11.0) |
|---|---|
| SUPPORTED | Every core assumption covered (a passing check, or support an expert or counsel accepted); at least one expert- or counsel-accepted support on an observed record; no open complicating or contradicting item; the claim type's key assumption present. Or, for communication, timing and count claims, every core assumption passed all its checks and one cites records (basis checked, no label, no reviewer; rule 3c', #228; not for an "exactly N" count; and no core assumption names a person a confirmed phone-owner stipulation covers, rule 3c'', rules 0.8.0, such a claim waits for the expert); a model's "complicates" nobody reviewed, on a core time assumption whose checks all passed and named records, with every non-dismissed "complicates" on that time unreviewed, in a claim with a core identity assumption, or whose core assumptions have no person_ids (rule 3d'', #288; since filler 21, #311, a checked claim with a time row whose named person is tied only through an account gets a core identity row that needs the expert, so 3d'' does not read it as naming no person; a filler handed in as given, used only by eval paths, is not covered), and no accepted support on an observed record of a core assumption, is listed and does not block (rule 3d', #275); any other open label blocks. On a communication claim with no core sender row, a core count that needs at least one message each way stands in for the sender (rule 3e', rules 0.10.0); a count between two sides names a person, so such a claim waits for an expert or counsel to accept its support, and the page and report say when the each-way count is still open. A claim that states a number is carried by accepted records only when they make the number, and accepted records never cover "at most N" (rule 2d). When an expert dismisses a supporting item on a record the count check counted, and accepted no other supporting item on that record, the count is read again on the records left: a passed "exactly N" no longer stands, a passed "at least N" still stands while N or more are left, and a passed "at most N" still stands; where a message from each side is needed (each_way), one from each side must be left too. Dismissing a record the check did not count changes nothing, and neither does the AI reviewer's dismissal (rules 2d and 3g, rules 0.11.0, #391). A claim whose date is not the weekday it writes is never SUPPORTED while that is unconfirmed (rule 1c) |
| CONTRADICTED | A failed deterministic check on a core assumption, or a "contradicts" an expert accepted on a core assumption; an unaccepted one on a core assumption shows "Contradiction found, confirm to finalize" (unless a failed check or another accepted contradiction already decided the claim). A failed check or "contradicts" on a non-core assumption never contradicts. A failed non-core check always blocks SUPPORTED; a non-core "contradicts" label blocks it until the expert dismisses it. A failed check on an assumption the testability agent proposed counts once the expert confirms it (rules 0.4.0, #166). A near miss that `nearest_record` or `claim_weekday` named on a core assumption contradicts once an expert confirms it (rule 1c, rules 0.9.0, #391). A count that failed on too many records no longer contradicts once an expert dismisses the extra ones; the claim is then Unproven (rule 3g, rules 0.11.0) |
| UNPROVEN | Anything else, with the uncovered assumptions named |

AI review alone covers nothing in the alpha (`_AI_MAY_COVER` is empty), so a SUPPORTED verdict
is expert-confirmed, supported by the records (code checks), or reviewed by counsel; the last two
never display as confirmed. Nothing in the app or CLI writes a counsel review yet (#228, "Open"),
so on main a SUPPORTED is expert-confirmed or checked. Display tiers: observed, derived, inferred,
ai_reviewed, counsel_reviewed, confirmed.

## 7. Benchmarks and hardware

All on synthetic data. The probe is the signed stance set (`eval/gold/probe/`: 105 items on main since #64); case01 is the 20-claim synthetic case with signed gold.

**Stance labelers, old 88-item probe (v0.3 labels before the follow-up, prompt v1.1, product layout)**
Source: `/mnt/project-files/baker/cloud-bench/2026-10-14c/RESULTS.md`, preregistered.

| Model | Supports recall | Contradicts precision | Traps shown as support | Passes all bars |
|---|---|---|---|---|
| Opus 5.5 medium | 27/27 | 6/6 | 0 | yes |
| Opus 5.5 high | 27/27 | 4/4 | 0 | yes |
| Sonnet 5.5 high | 27/27 | 8/16 | 1 | no |
| Haiku 5.5 medium | 18/27 | 8/10 | 0 | no |
| Qwen3-14B (re-scored from 2026-10-07 answers, prompt v1.0) | 100% | 7/8 | 5 moved traps | no (moved-trap bar) |

The table above used the old 88-item set with only 8 gold contradicts. **Superseded** by the
signed follow-up (P049, P066-P069 relabeled complicates; P089-P105 added; 95 gated items, 11 real
contradicts), signed by Arsh 2026-10-15 and merged in #64.
Opus on that set (`/mnt/project-files/baker/cloud-bench/2026-10-15/RESULTS.md`, preregistered,
$5.21):

| Bar (95 gated items) | Opus high | Opus medium |
|---|---|---|
| Supports recall (>= 90%) | 33/33 | 33/33 |
| Contradicts precision (>= 90%) | **11/15, 73%, fails** | **11/15, 73%, fails** |
| Contradicting shown as supports (0) | 0 | 0 |
| Contradicts recall | 11/11 | 11/11 |

So **with stance v1.1, Opus no longer passes the full cloud rule** (v1.2 below meets it). Every wrong answer is a told-frame or undated
denial (P049, P066-P069, P092, P093). Blind readers sided with the signed labels 12 of 12. The
fix is stance v1.2 (#93), signed by Arsh 2026-10-15: with it Opus scored contradicts precision
10/10, supports recall 33/33, 0 contradicting shown as supports and contradicts recall 10/11
(misses P065), at high and at medium, and its wrong contradicts on new items went from 2 to 0
(24 items) and 1 to 0 (26 items) (`/mnt/project-files/baker/cloud-bench/2026-10-15/told-frame-line/`).
It is the cloud model's prompt only (Arsh, "Opus only", 2026-10-19). The local 14B's stance labels also miss the signed bars: on the signed set with v1.1, the
prompt on main (Arsh's Mac, macOS 15.6.1 arm64, commit `eee8d15` on #76's branch, 2026-10-19; llama-cpp-python 0.3.36, Qwen3-14B Q4_K_M SHA-256 `500a8806…b81f0`), its
contradicts precision is 58% (11 of 19, bar 90%; the count is derived from 100% recall of the
11 gold contradicts) and it shows 6 moved traps as supports (contradicts recall 100%, supports recall 100%, 0 contradicting shown as supports). With v1.2 (same run) the 14B's contradicts precision fell
to 50% (11 of 22) with the same 6 moved traps, which is why the local model keeps v1.1. Source:
`/mnt/project-files/baker/cloud-bench/2026-10-16/fair-14b-vs-opus/local-arm/RESULTS.md`.
Newer local models were screened on the same signed set (Arsh's Mac, macOS 15.6.1 arm64, 24 GB,
commit f9461b9, 2026-10-22, both signed prompts, one run each; reported, #123): Gemma 4 26B-A4B,
Gemma 4 12B and Qwen3.8-27B all failed the contradicts precision bar (41% to 52%, bar 90%) and
showed 1 or 2 moved traps as supports. None passed, so Qwen3-14B stays the local model. Source:
`/mnt/project-files/baker/local-model/2026-10-22-mac-screen-RESULTS.md`.
Hosted open-weight models were screened on the same signed set through OpenRouter (cloud
container, 2026-11-07, both signed prompts, one run each; eval only, #225; hosted answers are
not reproducible): of eleven models, only DeepSeek V4.1 Flash (contradicts precision 92% of 12)
and Kimi K3.1 Pro (100% of 10) passed stage 1, both with prompt v1.2; both scored 95% with 0
false supported on synthetic case01. Neither has been self-hosted or repeat-checked. Source:
`eval/probe/results/2026-11-07-hosted-open-bench.md`.

Opus 5.6 at medium with prompt v1.2 (reported, #422; Arsh's Mac through the Anthropic API, 2026-12-31, 915
requests, $12.79): on the signed set supports 33 of 33, contradicts 11 of 11, 0 contradicting shown as
supports; as the AI reviewer 0 of 37 signed traps accepted. On 56 new items it labeled 2 of 20 open ones
supports, and as the reviewer it accepted 4 of 38 new items it should not have. Opus 5.5 was not run on the
new items. Source: `eval/probe/results/2026-12-31-opus-5-6-medium-stance-v1-2.jsonl`.

**case01, real pipeline, simulated expert**

| Labeler | Accuracy (bar 80%) | False supported (bar 0) | Wall time | Cost | Hardware | Date |
|---|---|---|---|---|---|---|
| Opus 5.5 medium (prompt v1.1) | 85% (95% with the #69 fix, replayed offline) | 0 | 26 min (493 calls, 3.2 s each) | $7.83 | Anthropic API | 2026-10-15 |
| Opus 5.5 medium, cloud prompt v1.2 | 95% | 0 | 29 min (493 calls, 3.5 s each) | $8.16 | Anthropic API | 2026-10-20 |
| Opus 5.5 medium, no sheet (model fills the assumptions) | 70% (reported) | 0 (reported) | 14.3 min audit only (242 calls; claim proposal of 67 s not included) | $4.21 audit only | Anthropic API, from a cloud container | 2026-12-06 |
| Opus 5.6 medium, cloud prompt v1.2 | 95% | 0 | not kept as wall time (493 calls, 2.1 s each, five at a time; reported) | $7.66 | Anthropic API | 2026-12-31 |
| Sonnet 5.5 medium (prompt v1.0) | 80% | 0 | 16 min | $2.84 | Anthropic API | 2026-10-14 |
| Qwen3-14B Q4_K_M, no sheet (model fills the assumptions) | not scored (2 contradicted, 3 supported, 15 unproven; reported) | not scored | 3 h 31 min audit only (claim proposal of 9 min 26 s not included; reported) | $0 | MacBook Air M4, 24 GB | 2026-12-07 |

Opus case01 detail: key evidence surfaced for 35% of claims that need it; 6 of 14 such claims
were ready for the expert. In the 2026-10-20 Opus v1.2 case01 run, 374 labels were dropped: 373
irrelevant answers and 1 quote failure. Of 71 gold key records, 44 surfaced, 18 were on claims a
failed core check settles (retrieval skipped by design), 8 were labelled irrelevant and 1 was
dropped at the quote check; retrieval missed none where it ran (`eval/loss_report.py` 1.0.0,
#148).

**Claim proposal.** Claim extraction check, 2026-12-15 (reported, #298; claude-opus-5-5 medium,
claims.md v1.0, main 5d9e6bf, synthetic, two passes, fresh graders): coverage 96.3% by the code
matcher, 0 gold claims missing by graders; 0 made-up quotes, numbers or names; but 24-27% of
proposals name no record, 13-14% have a type that lets code checks alone support a meaning,
identity or event-relative claim, precision 88-90%. Bars B1 and B3-B6 fail
(baker/validation/claim-extraction/2026-12-15/RESULTS.md). "Accept all" leaves proposals that do
not say which record they mean, or that drop a limit of their paragraph, for one-by-one decisions
(`core/claims/guard.py` 1.2.0, `core/claims/limits.py`; #301, #396), and the Claims table shows each proposed
claim's paragraph in a fold, open for those claims. Since #305 (claims.md v1.1, unmeasured: the
check above was on v1.0), a proposed claim is dropped when a double-quoted span in it, or a single-quoted span of three
or more words, is not in its paragraph as whole words ("quote not verbatim in paragraph"), and the length limit is
1,500 characters (`core/claims/extract.py`). Since #379, a claim with a name, or a number, date or time whose
digits all appear in its paragraph but not as the claim writes them, is marked and left out of Accept
all; a claim with digits found nowhere in its paragraph is still dropped ("numbers not in
paragraph"), and handles, accounts, files, labels and quotes that do not match still drop it. Set up lists each paragraph where a proposal was left
out and each sentence with no proposed claim (#379). Since #396 (in place of #383, #384 and #385):
"Not covered" also lists paragraphs whose claims point back to something said earlier without
naming it (code only); Set up shows where the document gives a proposed claim's missing date, table
row or cited paragraph (code only; it never picks a date, `core/claims/pointers.py`); before each
paragraph's call, code (`core/claims/places.py`, place rules 2.2.0) picks at most one earlier place
of the same document that the paragraph cites: the cited rows of a table, with its line of column
names, or the sentences of a cited paragraph that the citing words name, and none when two could
be meant. That place goes to the case's model beside the paragraph, through the `{place}` slot of
the signed claims prompt v1.2, and a claim may quote only from the paragraph or that place
(`core/claims/extract.py`). This is on in the app, with no setting, because v1.2 has the slot; no
dated sentence is sent for a paragraph's day (the days job is off) and the link rules are eval
only. A proposal that sent a place lists it, with place rules 2.2.0, in its audit-log entry
(`core/claims/propose.py`). A wrong place can lead to a wrong "Contradicted" (`core/claims/places.py`),
which is why none is picked when two could be meant; how often a place is wrong on new documents
is unmeasured. Set up marks a
word the document breaks across a line, and a date, time, length, count or number that the
paragraph gives for another record or only inside a quoted message, and "Accept all" leaves such a
claim; a full stop or comma the model put inside a closing quote mark is moved out, and that claim
always waits for the examiner; a stopped proposal goes on without paying again. The day an earlier
paragraph gives (claim days prompt v1.0, `core/claims/days.py`) is built and switched off in the
app since 2026-12-29 (`ON = False`), so no request is sent; it has no result on the product's
model. Claim prompt v1.2 and claim type rules 1.4.0 are unmeasured on new documents. The claim
extraction check (`eval/probe/claim_extraction.py`) is 1.1.1 since #418: a run that lacks a
document passes no fresh bar. A claim extraction re-test on 2026-12-24
failed six of eight bars (reported in the description of #379; not re-run here, and the bars have not been
re-measured on new documents since #379).

**Local 14B speed (one timed case01 run on 2026-12-07; the other figures are per call or projected)**
- Measured 2026-10-09: 43.0 s per stance call (plain runtime), MacBook Air M4 24 GB.
- Measured 2026-10-12: `flash` runtime, 22.5 s vs 28.3 s per probe call, same output on all 88
  probe items (`core/llm/runtime.py`).
- The often-quoted 6 to 8 hours per case01 is a projection from those per-call numbers and an
  older call count (about 613 calls). Since then the pipeline skips claims already settled by a
  failed check, prompts changed (v1.1, names, members line), and the Opus run made 493 calls.
  A full local case01 run was timed on 2026-12-07 (main 39e3fa8, one run, gate 9): claim
  proposal 9 min 26 s, audit 3 h 31 min, key evidence retrieved 6% (reported).
- Estimated 2026-10-29 (reported, case04 go/no-go Mac run at 67dabdb, MacBook Air M4 24 GB,
  flash): about 4.9 h of model time for a 48-claim synthetic case, 74% of it stance labelling
  (283 calls, mean 46 s); 59% of stance answers were irrelevant. From `python -m
  eval.run_profile`, which estimates call times from call timestamps (#182).
- Windows and NVIDIA speed: not measured.
- Phone-zone hold (#403, reported, model-free, 2026-12-25, Intel Xeon 2.1 GHz, 4 cores, Linux): with
  the hold on, its own work on a 200,000-message phone is about 0.05 s a claim on the demo's
  claims, 1.1 s on a month-long absence and 2.2 s on a month-long count. Measured before #405 and
  #412 changed the hold; not re-run.

**Local 14B repeat check (2026-10-24, reported, #136).** On a MacBook Air M4, macOS 15.6.1,
llama-cpp-python 0.3.36, Qwen3-14B Q4_K_M with stance v1.1: byte-identical stance answers on the
GPU when asked again, after a fresh load and across two case01 audits (105/105, 105/105, 85/85);
CPU only kept every stance and quote but reworded 7 of 20 rationales. Windows and NVIDIA not
measured. Source: `eval/probe/results/2026-10-24-qwen3-14b-repeat-mac.md`.

**Merge gate (model-free, `make eval`)**
The gate swaps the model for a stand-in that labels every retrieved record and a simulated
expert that accepts only signed key evidence. It tests retrieval, checks, assumption sheet,
rules and invariants, not model quality. Last recorded: case01 accuracy 1.00, 0 false
supported; unreviewed run 0.55 (report only; 0.70 before rules 0.8.0, reported by #316's `make eval` on 2026-12-15; 0.55 before rules 0.5.0, 0.60 before #98); hostile red-team PASS; case02 (hidden, aggregate,
report only) 0.90 accuracy, 0 false supported. case03 to case06 also run on their signed sheets, model-free
with no expert, report only (not gated); reported 0 false supported in each (cloud container,
2026-12-20, #312's `make eval-signed-cases`; accuracy case03 0.71, case04 0.54, case05 0.52, case06 0.50).
See section 10 for the latest run.
The eval has a rubber-stamp simulated expert (`--expert rubber-stamp`); on case01 model-free it
lets 6 of 20 claims through as false supported, with or without the challenge step; and a
fallible simulated expert (`--expert fallible --error-rate RATE`), wrong at a set rate, whose
rate is not set yet (#154).
Validation card (`python -m eval.validation.card`, `make validation-card`, #121): every rate with
a Wilson 95% interval. On case01 0 false supported of 12 non-supported claims allows up to 24%;
73 such claims with zero errors are needed for an upper bound of 5%, 189 for 2%. See
`docs/validation/README.md`.

**Real-export validation (public Hickman iOS 15.3.1 phone).** No accuracy figure exists yet.
- Plan (main): `eval/validation/PREREGISTERED.md`, signed by Arsh 2026-10-24, 106 claims with a
  signed answer key kept outside the repo (#124); scorer `eval/validation/score_hickman.py` (#134).
- Run 1 (reported in `eval/validation/PREREGISTERED_v2.md` on main): a **null result**. It ran
  on AWS (A10G) with the local 14B at commit `30fcf4d`; 0 of 106 claims were tested, because the
  assumption filler refused every proposal; 0 stance calls. Its zero error rates are vacuous and
  are never quoted as an error rate. #139 (merged 2026-10-26) fixed the phone-name, time-zone and
  SUBJECT-2 causes; run 1's 43 model-side refusals are not fixed; the date-first time wording,
  written time zones and export app names behind many of them are read by code since #150
  (unmeasured until a run under a new signed plan).
- Run 2 plan (main): `eval/validation/PREREGISTERED_v2.md` (#140, #141), approved by Arsh
  2026-10-26 23:03 UTC as the file records. Minimum **30** tested claims of 106: below it, run 2
  is reported as "insufficient coverage, no accuracy claim" and no customer material quotes a
  number from it. Verdict measures count only tested claims, as k of n with Wilson intervals.
- Scorer 1.2.0 (main, #142 and #143): reports k tested, each refusal kind and its count, and
  measures over tested claims; a claim counts as tested only when it has a first-pass verdict
  and is not marked "Not tested"; coverage must account for all 106 gold claims or the scorer
  stops. Rescoring run 1's results gives 0 of 106 tested (reported).
- Scorer 1.3.0 (#165): run 3's tiers (code-checked, check unsettled or expert only; minimum 30
  code-checked) and measure 7 (contradicted by a failed check, gold not contradicted), beside the
  1.2.0 measures.
- Run 2 ran at the tag `validation-v1-run2` (`d478705`, on GitHub): insufficient coverage, 9 of
  106 tested, so no accuracy claim (reported in `eval/validation/PREREGISTERED_v3.md`).
- Run 3 plan (`eval/validation/PREREGISTERED_v3.md`, #165, filled in #176): a coverage check on
  the same 106 claims, now development data, at tag `validation-v1-run3` on e5ce04b (on GitHub);
  the replay there predicts 34 code-checked of 106 against a minimum of 30; no accuracy claim
  from it. Approved by Arsh 2026-10-30, binding. No run 3 result is recorded on main; this
  refresh adds none.
- Later plans and tooling (main): `eval/validation/PREREGISTERED_v4.md` and
  `PREREGISTERED_v5.md`, the v6 pre-registration hashes (`PREREGISTERED_v6_HASHES.md`, #317),
  the run driver for two phones and LEAPP packages (#267, #269, #272) and scorer 1.10.0 (header).
  Their run results are recorded in changelog entries and project records and were not
  re-checked by this refresh; none is an accuracy claim.
- Citation tracer (`eval/fidelity`, 2026-12-15, reported, #299): v5 LEAPP, A13 and iOS 15 UFDR
  free replays, 0 wrong times or values; 175/175 planted display faults caught. Version 0.2.0
  also reads the screen's Timeline rows and call rows (#320).

## 8. Implemented features (main unless marked)

1. **Import:** Cellebrite Excel and PDF (Physical Analyzer per-category SMS export read on one
   real-format sample; rows the tool lists twice are flagged, not merged, and the count check is
   inconclusive on them, #129); Cellebrite UFDR (unverified on real samples; importer 0.3.0 counts
   Reader 7.48 RelatedModels copies and lists any that match no record, #117; 0.3.1 also matches
   copies held by calls, contacts and accounts, #130); Magnet AXIOM XML and Excel (unverified;
   forwarded and quoted marks on assumed field names, #116); iLEAPP and ALEAPP LAVA output
   (unverified; checked against a UFDR on the public Android 13 and iOS 15 test phones, #264,
   reported); government PDF with local OCR (Tesseract). An incoming call the export marks
   missed, declined or never connected imports as missed (Cellebrite importers, as LEAPP). A
   phone text a UFDR holds twice (Google Messages' copy, the same message id in two chats) is
   imported once, every copy listed; one that may be a copy but differs is flagged and holds a
   count open (#297; measured on the three public Reader 7.48 packages, reported). A call kind
   written in Type (Voice, Video) does not change a call's direction, and direction columns that
   disagree leave a call with no direction (#318). Every evidence source shows a format notice on the case screen, each claim page
   that rests on it and in the report (`core/ingest/tested.py`, #145): UFDR stating
   reportVersion 7.48 gets "Imported without errors from three public test-phone packages (UFDR
   report version 7.48). Counts not yet compared with Cellebrite Reader. Not tested on your case
   data."; every other format or version gets "Untested export
   format: ... has not been tested with Mabillon." with its version as written. AXIOM
   also keeps its "not yet verified" item. `mabillon ufdr-check` (0.6.5) compares a
   UFDR import with its own report.xml, offline, including message, call, contact and account
   copies (#130), the side and direction table (#325), and message services and call kinds (#364,
   #394). A file removed and imported again with as many messages of the same lengths is read
   again: the kept search index is told apart by each file's SHA-256, id and import time (#407). Gate 5a in `docs/PILOT_GATES.md` records what has been run on public packages.
2. **Audit:** claims, assumptions, checks, retrieval, stance, quote check, rules, invariants, with
   background runs, progress, per-claim commits and resume.
   - **Challenge step (on by default):** `mabillon audit --no-challenge`, or "Skip the challenge
     step" on the screen, turns it off for one run. Code's counter-searches on claims close to
     supported, storing only contradicts and complicates labels, each search logged and re-run by
     verify-bundle; its finds are marked "found by the challenge step" on screen and in the
     report; its effect with a real labeler is unmeasured (#154, #162).
   - **Testability step (eval and scripted demo only, off by default):** `eval/run_pipeline.py
     --testability CAP` asks the local model to retry a claim the assumption filler left
     untested; code checks each try with the filler's checks and against the signed sheet, or,
     with no signed sheet, against the claim's own words (every person, phone and account one the
     claim's text names). The claim page shows the try as "Proposed by agent" for the examiner to
     accept or reject; only an acceptance is used, from the next audit on. Each try is logged and
     re-run by verify-bundle, and the report marks it "Proposed by agent, accepted by examiner".
     A failed check on an assumption the agent proposed waits for the expert's confirm (rules
     0.4.0). Its prompt is signed (v1.2). The demo's D02 and D03 are its demo claims, with
     scripted answers (#159, #163, #166).
   - Its go/no-go before pilots (plans/agentic.md) is read by code from one eval run with the
     rubber-stamp expert and a repeat, against Arsh's values (a cap of 2 tries per claim, at least
     40% of at least 15 sheet-testable refusals converted, and at most 2 calls and 120 s per
     claim on the M4 Air) (#168). Two have been run with the local model on the M4 Air, both
     NO-GO, so the step stays off: case04 (2026-10-30; conversion 2 of 34, and 4 tries named
     another person, phone or window) and case05 (2026-11-03; conversion 5 of 33, 15%, every
     other bar passed) (#208). case04 and case05 are spent and give no go/no-go again; case06 is
     the signed held-out set for the next one (#211). The eval's case setup enters the
     affidavits' phone and number names, and `--no-stance` runs a dev check of the filler and the
     step without the stance model (#210).
3. **Expert review screen** (`ui/`, local only, no scripts): claims, evidence accept or dismiss,
   "Support found: do you agree?" before confirmation, verdict confirm or override, notes.
   Optional expert flags on the claim page (wrong label, missed record, verdict disagreement),
   stored as audit-log entries, never changing a verdict; a redacted summary download (on Help
   since #397) and `mabillon flag-log` for a per-pilot error log (`docs/flags.md`,
   #81). Nothing is sent. Stipulations are edited on Set up and run; Case overview shows them and
   counts the flags (#397).
   The claims queue (`/claims`, #108, laid out by #350) opens with how many claims need the
   expert, then a verdict bar with one segment per claim and a count per verdict under it (#206,
   #350); Find a claim (`?q=`) narrows the list to claims whose name, id, place or wording holds
   every typed word (#344); then the claims that need the expert as cards and the rest as rows
   under Contradicted, Unproven, Supported (folded while claims wait) and Not audited when there
   are any; each claim is listed once, and each unproven claim shows its gap topics beside its
   verdict (#206, #222; the claim page and the report print the full gap line for each kind of core assumption
   not covered, `ClaimState.explain_lines()`, `core/review/status.py`); the lines are read from the
   stored verdict and decide nothing. The report (0.10.0) prints the same gap lines. The claim
   page (#109, laid out as two columns by #350) puts the claim, its verdict and a "What has to be
   true" checklist, one row per assumption, beside an evidence viewer that shows one open item at
   a time among its neighbouring messages as a conversation, with the decision form under it;
   decided items are rows under "Already decided", and the rules' assumption and check tables
   fold under "Rules' working". The page no longer lists every claim at its side: a top row steps
   to the previous, next and next-needing-you claim (#344, #350). Set up and run (#397) has five
   steps (files, where the AI runs, claims, who used each phone, run) and shows one at a time until
   the case is audited; the choice of where the case's AI runs stands on its own step with its
   statement and the box about sexual material involving a minor, whole and never folded. A top bar (#346, replacing the sidebar of #167) holds Claims,
   Report and Set up and run; every page of the case is under its More menu (a `<details>`
   element, no script) in the same groups (review; tools to look closer; set-up and record; All
   cases), and Help ends the bar, and Case overview leads with the next step, the
   results so far and the nine steps from files to report (#397), with the source files' SHA-256 hashes folded under
   "Files and their SHA-256 hashes (chain of custody)". Examiner activity counts one person's visits, time and
   decisions from the logged page views (#397), and the report has an Examiner activity section whose table is opt-in per case, off by
   default (#111).
   Enter in a text box never records a decision; the examiner clicks the button (since 2026-12-25,
   #386). Cases reviewed before that can hold an accepted evidence item, a confirmed identity link
   or an accepted agent proposal that was entered by Enter.
   `/report` is a page in front of the report, which is at `/report/read` (#397). Every page that
   names the next step reads it from `ui/standing.py`.
   Where a name could mean somebody already named in the case, Set up asks who it is; another person is
   always somebody new, and one person can be named for two phones (#416).
4. **Analysis pages (code only, never change verdicts):** Identities (proposed account-to-person
   links, expert confirms), Timeline check and Gaps, Selection audit (what the document left out;
   messages of two senders, on two apps or sent to other people are never copies of one, and an app
   that another tool names otherwise is not called left out, #416), Context Restore (find pasted
   exhibit quotes, draft the full-extraction request), Other explanations per claim. A name in the
   claims can be set aside as nobody to place (audit log only), an exhibit's text can be corrected,
   the request letter can be saved as a Word document, and Gaps gives words that ask about each gap
   (#397). Timeline and Gaps: the timeline's chips say where a record is (At the stated time, Not at
   the stated time, Order or distance stated), and negations and time words it does not read are
   named (#394); a phone the examiner said was in another zone is not compared (#412); a date before
   1990 or more than two days after the file's import is no usable time (`core/usable_time.py`): the
   record is listed with the time as written and is in no pace, span or coverage, and Set up and the
   report's Limitations say how many a file has (#407). Context Restore (matcher 1.3.0): a name and
   time printed beside a message are set aside and not counted (#389); a quote that cuts a number of
   the message short, or a line that some message holds whole but for a number, is not found, and
   the messages that hold the same words with other symbols or numbers are shown under it (#401); a
   quote may cut no number or word short, quoted lines that are one message are said to be, and an
   exhibit asks to be searched again once a phone file is added or replaced (#417). Several days in
   one phrase ("March 17 and 18") are read on the Timeline as one range, or listed as not read
   (#417); it reads a time in the zone the document states for all its times (#419). The request
   letter (1.2.0) says only what the case shows (#389).
5. **Case safety and delivery:** encryption at rest by passphrase (SQLCipher plus AES-256-GCM; new
   cases from the browser form encrypted by default, the box can be unticked; `mabillon init` on the
   CLI makes a plain case), hash-chained audit log, HTML report, `mabillon demo` (the scripted demo
   has a demo-only inconclusive absence claim, which a saved `--from-case` snapshot lacks, and
   `--paired` runs the paired selection audit, #96), `mabillon model-check`. The expert can record
   the document's names for each phone (TARGET PHONE, Item 1); the audit matches claims that use
   them, and every report lists them as the expert's statement (#139). The expert can also record
   the document's names for a number or account id ("the BURNER"), with `mabillon name-account`; the
   audit reads a claim's use of the name as that number, never as a person, and every report lists
   the names as the expert's statement. A name matches with or without a leading "the", and a name
   in capitals (a person's alias, a phone's, a number's or an event's) only where it is written in
   capitals (#209). The expert can also record the document's other names for a person (SUBJECT-1,
   HAL) on the Identities page; each is matched whole, an alias that could match two people is
   refused, and every report lists them as the expert's statement (schema 0.6.0, #181); the
   testability step's lookups and the assumption filler (#186) use them. The expert can also enter
   the events the document defines (the SEARCH) with their days and defining words, checked verbatim
   against the paragraph, on the Set up page; every report lists them as the expert's statement
   (schema 0.7.0, #201). An encrypted case is locked at its next page or button once its folder or
   its key file is gone. Locking drops from memory what `docs/encryption.md` lists, not everything:
   a recovery key not yet written down when the folder went away, and the last prompt the local
   model library read, can stay there until Mabillon closes, and Python cannot promise to wipe
   memory (#397, #402). A case left by opening another one stays unlocked until it is locked or
   Mabillon closes (#402). The examiner can give a phone's time zone when its extraction records
   none (an IANA place name; `mabillon set-device-zone` or the devices table; listed in Limitations
   as the examiner's statement; #253). Not for a phone the LEAPP import found to have changed zone:
   none can be given, and its timed claims stay untested; a zone given before is listed as set aside
   (#336). A file that states two zones for a phone sets none and lists both, and a zone in words
   Mabillon does not read can be given by the examiner (#412). The examiner answers, once per phone
   whose zone only its file states (UTC included), whether it was in that zone on every date its
   claims name (Yes / No / I don't know; audit-log action `device.zone_answer`); only Yes lets
   results that wait stand; each answer is listed in Limitations (#403). An answer stands only for
   the file it was given for (its SHA-256); removing a file clears a zone given to its phone (#405).
   A LEAPP phone's own zone records cover a claim's window only when one stands within a day of each
   end and no more than 25 hours of the window in a row lack one (#412). Case backup: `mabillon
   backup` and "Back up this case" make a verified copy of a case folder (`core/casework/backup.py`,
   #230), logged as case.backup; claim moves are logged as claim.move (#230). From the first-run
   walkthrough (#223): re-run verdicts keeps an expert's confirmation or override when the verdict
   is unchanged (logged as verdict.carry, shown with the time it was made), and since #416 is
   refused after a change to something the audit reads (a phone's user, a person, a name, an
   account, a time zone, an event, an added report), which needs a full audit; a wrong file can be
   removed before the first audit, logged with its SHA-256 and reason, and its rows are wiped
   (logged as `case.wipe_removed`; the case page and Set up say so while that could not be finished,
   #407); a new recovery key can be made (screen and `mabillon recovery-key`); forms are bound to
   their case. After a verdict re-run the next page marks the claims whose status changed and the
   notice names them; the item an action or link lands on is briefly highlighted, folds slide open,
   and Audit progress shows a bar while an audit runs; all motion stops under reduced motion (#329).
   Installers (#132): the Mac installer is "Install Mabillon.command", installing to ~/Mabillon/app
   and ~/Mabillon/models with Desktop launchers "Mabillon" and "Mabillon demo"; the Windows
   installer is Mabillon-Setup-<version>.exe (signed by builds of main, Artifact Signing),
   installing to %LOCALAPPDATA%\Programs\Mabillon with the "Mabillon command prompt" Start-menu
   shortcut; an install made under the name Baker is updated in place and keeps its model and model
   setting.
6. **Reproducibility bundle (#104):** `mabillon export-bundle` (examiner's choice after counsel
   review, logged with its SHA-256, encrypted for an encrypted case; opt-in parts include
   "activity") and `mabillon verify-bundle` (offline; re-derives every verdict of the exported run
   from recorded labels and expert decisions; for a bundle from another report or bundle version it
   names the commit to verify with; `docs/bundle.md`); CLI only. Bundle format 1.7.0 (1.3.0 #299,
   1.4.0 #388; 1.7.0 #416: a verdict.confirm names the override it confirmed and a
   stipulation.confirm its person): verify-bundle binds each import's rows (import.rows), claim
   progress rows, time format, verdict JSON and exhibit matches, and lists what it does not bind
   (`docs/bundle.md`, "What no check binds"). A scoped bundle lists the message services and call
   kinds it leaves out by hash too (#370); before that, the default export refused most LEAPP cases.
   The list before the confirmation gives the names and quotes of left-out records the report has to
   list (#388).
7. **Pilot support (#92):** Help on every page with or without a case (#397): the next step, answers to
   common questions, what every word means, Find, the support contact, and a bug report shown in full before it is saved (`/help/bug-report.json`,
   `mabillon bug-report`), built from an allowlist with no case names, paths, text or hashes
   (`core/support/`). Recent unexpected errors are kept in memory only, without messages. With
   no console, what Mabillon prints goes to a Mabillon.log (on Windows Mabillon writes it, in
   %LOCALAPPDATA%\Mabillon; the Mac app's launcher writes ~/Library/Logs/Mabillon.log): request
   paths and error types, no case text (`tests/test_privacy_leaks.py`, #296). The support address is support@getmabillon.com (`core/support/contact.py`).

Merged 2026-10-15: stricter stated time windows, "after <date>" starts the next day (#66; rules
0.2.2 with PR #75, which also refuses a rules-only re-run of an older audit), go-bar scorer fixes and the signed probe
follow-up (#64), red-main test fix (#65), flaky encryption test fix (#67).
Merged 2026-10-15 to 2026-10-19: source-of-truth docs (#71), screen and report agree (#72), UFDR
reader checked on public files (#73), audit log checked on open (#74), rules 0.2.2 (#75), quote
check 1.2.0 (#76), writer from the claim fails closed (#77), curated report against a larger
source of the same phone (#78, synthetic data only, see section 9), small-model training data
(#79, #87), expert flags (#81), pilot documents (#82), count check wording (#83), one changelog
file per PR (#84), merge rulebook (#85), expert reason in the audit log (#86), changed upload
stores nothing (#88), forwarded messages on the record (#89), versions stamped on every result
(#91), forwarded-marks row in the report (#95), demo additions (#96); opt-in cloud Opus stance
labels (#68), gated off until #101; first status refresh (#97).
Merged 2026-10-20: expert confirms every model contradiction, rules 0.3.0 and report 0.8.0 (#98);
stance v1.2 for a cloud model only (#93); the Opus 5.5 entry in `PROBE_PASSED` (#101); status
refreshes (#99, #102); newer local model screen and thinking-template guard (#105); UFDR imports
embedded forwarded or quoted originals (#103); signed Windows installer (#106); copy recipients
are not thread participants (#107).
Merged 2026-10-21: UI redesign: claims overview with gap lines (#108), claim page checklist and
conversation view (#109), tab groups and case page (#110); Help tab and bug report (#92); public
website (#113); validation card (#121); Mac model-screen download retries (#114).
Merged 2026-10-22: progress write throttle and CI step timings (#122); Book a demo form (#118);
reproducibility bundle (#104); CLAUDE.md names Mabillon (#115); examiner activity trail (#111).
Merged 2026-10-24: stance v1.3 local re-probe, both wordings fail, reusable test (#120); the app,
report and docs say Mabillon (#127); UFDR Reader 7.48 RelatedModels copies (#117); local repeat
check tool (#126); Physical Analyzer SMS Excel times (#129); AXIOM forwarded marks (#116);
`mabillon` command and folders (#128); verdict trace in the report (#131); local model screen
entry (#123); status refresh after #110 (#112); installers say Mabillon (#132); cloud request
contents docs (#133); site format wording (#119); validation plan and AWS run script (#124);
validation scorer (#134); ufdr-check record copies (#130); pilot download links tool (#125).
Merged 2026-10-25 to 2026-10-27: local 14B repeat result in the report (#136); "record state"
wording (#137); withheld rationales (#138); device names and designations, phone time zones
(#139); validation run 2 plan (#140, #141); validation scorer coverage and 1.2.0 (#142, #143).
Merged 2026-10-27 to 2026-10-28: gate 5 split and status refresh (#144); "Not tested" notice
(#145); website (#146, #156, #157, #158); pilot link check (#147); key-evidence loss report
(#148); site look in the app and report (#149); filler reads affidavit times, accounts, call
lengths (#150, #152, #153); synthetic case03 (#151); challenge step behind a flag and the
rubber-stamp expert (#154); Native Messages note (#155); filler guards and code fills (#160,
#164).
Merged 2026-10-29 to 2026-10-31: testability agent, eval only (#159, #163); challenge step on by
default (#162); quote folding, run 3 plan and scorer 1.3.0 (#165, #176); rules 0.4.0 (#166);
quiet dashboard look (#167); testability go/no-go reader (#168, #183); more claims checkable
(#169, #172); synthetic case04 and case05 held-out sets (#170, #188); design skill (#171); site
landing (#173, #175); design-critique fixes (#174, #177, #178, #179, #180, #184); speed work
(#182, #185, #187); person aliases (#181, #186).
Merged 2026-11-01 to 2026-11-04: case05 signed (#189); filler exchange and durations (#190);
go/no-go provenance (#192); app look and declutter (#193 to #198); stance training data and
held-out told frames (#199, #202); case events (#201); page positions (#204); simpler app
(#206); structure cleanup (#207); case05 go/no-go result (#208); number names, filler 5 (#209);
eval case setup (#210); busy port (#212); plain "why" lines (#213); site walkthrough (#214);
per-launch screen key (#215); quoted words in the report (#217, #218).
Merged 2026-11-05 to 2026-11-08: Set up CSS (#200); demo-page fixes (#216); near-miss supports
(#220); site homepage and dark mode (#221, #229); app look (#222, #226); first-run fixes (#223);
repeat check on an AWS GPU (#224); hosted open-weight screen, eval only (#225); case03 signed
(#161); Greptile as the merge gate (#227, #232); rules 0.5.0 (#228); backups and dependency scan
(#230); Windows pilot checks (#231); Safari check (#234); Supported override needs accepted
support (#205); Mabillon window app (#219); refusal quotes cited (#235); sign-in, built and off
(#243); status refresh (#247).
Merged 2026-11-10 to 2026-11-11: testability go/no-go on both passes and bar 1 (#246, #258);
waiver of gates 4 and 5a (#248); site About us and team address (#249, #251); CLAUDE.md, every
job on Opus through a zero-retention account (#250); gate 11 met (#252); part of a day, the
examiner's phone time zone (#253); every model job on the case's model and Fast recommended at
setup (#254); filler reads six more claim shapes and the caller check (#255); stay local for a
minor and sexual conduct (#256); sender check and part-quote guard (#257); validation v4
tooling (#259).
Merged 2026-11-16 to 2026-11-26: fillers 10 to 14 (#261, #263, #265, #273, #279); scorer
1.4.1 to 1.6.0 (#262, #263, #271); LEAPP importer (#264, #268, #274); app design system on one
token block (#266); app color tokens: navy accent, green only for earned support (#276);
validation driver for two phones, its call-log guard and coverage probe (#267, #269, #272); rule
packs and traps, eval only (#260, #270); rules 0.6.0 (#275); review screen rows (#277); site
wording (#278, #281).
Merged 2026-12-05 to 2026-12-17: fillers 15 to 18 (#282, #283, #285, #287); gate 9 re-scoped and met
(#284, #286); rules 0.7.0 (#288); claim page and screen wording (#280, #290, #291, #292, #293,
#306, #309, #310); scorer 1.7.0 and the closed-case protocol (#294); first-case walk in CI (#295,
#315); CI test parts and job limit (#313, #314); cloud client leak fixes (#296); Cellebrite and
LEAPP import fixes (#297, #318); claim extraction check (#298); citation tracer and bundle 1.3.0
(#299, #320); affidavit reader (#300); "Accept all" guard (#301); v6 pre-registration hashes
(#317); import check, eval only (#319, #321, #324); receivers never the sender (#322); sides
table (#325); Dependabot actions update (#236).
Merged 2026-12-17 to 2026-12-19: status refreshes (#327, #333, #338, #339); local hardening (#326); cloud
key once for every case (#302); web interface guidelines review skill (#328); screen motion that
explains a change (#329); sides doc (#330); citation tracer 0.3.0 (#331); LEAPP Samsung zone log
(#337); rules 0.8.0 (#316); count 1.4.1 (#334).
Merged 2026-12-20: rules 0.8.1, no untrue Rule 3c' sentence where rule 3c'' holds a claim (#335);
status refresh (#342); claim prompt v1.1 with quote and name checks (#305); web interface
guidelines skill follow-ups (#340); status refresh (#343); contracts and schema 0.10.0, message
services and call kinds (#289); status refresh (#347); find a claim, previous and next claim
(#344); claim extraction check pins the sealed re-measure PDFs, eval only (#345); LEAPP 0.4.1,
one database read under two paths stores each record once (#341); status refresh (#348); app look
Case file, part 1: tokens v2, top bar, shared controls (#346); status refresh (#349); app look
Case file, part 2: claim page, Claims list, Set up and run (#350); time check 1.4.0 and LEAPP
0.4.2, a received LEAPP phone message with no receiver is to the phone's owner (#307); status
refresh (#351); absence 1.2.1, count 1.5.1 and caller 1.0.1, a call that names neither side
holds the check open (#308); status refresh (#352); assumption filler 21, a person tied only
through an account gets a core identity row on a checked claim (#311); status refresh (#353);
assumption filler 22, every quoted span read whole, so a claim quoting more than a row reads
keeps a core event (#354); status refresh (#355); assumption filler 23, words that say which
way a call went keep a core event beside a call row with no caller row, and every quote is read
whole, a glued quote included (#312); status refresh (#356); assumption filler 24, a weekday,
time zone or call-row app word outside the kept window that no row reads keeps a core event (#332); status refresh (#357).
Merged 2026-12-21: assumption filler 25, an 'after/before X verbed'
clause is a second act, so a row with no quote keeps no clock time (#303); status refresh (#360); verdict picker as a
segmented bar and dropdowns drawn like the app, no status change (#358); time check 1.5.0 and
assumption filler 26, a call's stated length or "answered" can fail the time check (policy P1),
and a call with a number tied to no one keeps it open (#304); status refresh (#361); a shared
part is said once under Already decided and nine smaller screen text cuts, no status change (#359); status refresh (#362).
Merged 2026-12-22: the v6 validation driver prints no claim across two pages and records claims
read in part, eval only, no status change (#363); status refresh (#366); a party's number in another spelling
holds a check open and is never read as one, absence 1.3.0, caller 1.1.0, count 1.6.0, sender 1.4.0, time 1.6.0,
weekday 1.2.0, alternatives 1.2.0 (#323); affidavit reader govdoc-pdf/5, a one-word last line in capitals after an
abbreviation can stay in its paragraph (#365); status refresh (#368).
Merged 2026-12-24: the v6 validation driver takes a number abroad and prints claims in more scripts, eval only,
no status change (#371); validation scorer 1.8.0, v6's verdicts after an examiner review under plan
amendment 2, eval only (#367); status refresh (#374); explanation lines on a held claim say only what
their rows show, wording only, absence 1.3.1, caller 1.1.1, count 1.6.1, sender 1.4.1, time 1.6.1,
weekday 1.2.1, alternatives 1.2.1, report 0.45.1 (#372); the default bundle of a LEAPP case exports
again, and what two phones each hold of one exchange is counted by text and time, report 0.45.2 (#370); status refresh (#375);
app look: one font, one pill, flat cards, one column, no status change (#373); status refresh (#378).
Merged 2026-12-25: the dependency audit ignores one Pillow advisory with no fixed version, CI only (#382);
LEAPP import 0.4.3, raw times and texts as written and a repeated message id refused, import check 1.3.2,
report 0.47.0 (#369); claim pages and the report open faster on a large phone, no status change (#381);
one merge train (#388) that merged citation tracer 0.5.0, eval only (#376), a record's own words never
block the report or a page (#380), claim checks keep true claims and Set up names what a proposal left
out (#379), LEAPP import 0.4.4 reads every zone source (#336) and Enter never records a decision (#386),
with report 0.48.0, bundle format 1.4.0 and citation tracer 0.5.1; the CodeRabbit review steps in
CLAUDE.md, no status change (#387); status refresh (#395).
Merged 2026-12-29: rules 0.9.0 to 0.11.0 (rules 1c, 3e', 2d and 3g) with the `nearest_record` and
`claim_weekday` checks and caller 1.2.0, as Arsh signed them (#391); the second merge group (#394),
which merged five page lines that could be untrue, with request letter 1.2.0 and Context Restore
matcher 1.1.0 (#389), message services and call kinds on Cellebrite and AXIOM imports and app
notices with no direction (#364), and citation tracer 0.6.0, eval only (#392), with fillers 28 to
39, the checks' Skype, RCS, "on or about", no-contact and call-side fixes, LEAPP import 0.4.5 and
report 0.53.0; a large phone's audit reads its records once, no status change (#393); a field a
record writes twice is never settled by the first value, quote check 1.2.1, report 0.54.0 (#398);
claim reading in one PR, in place of #383, #384 and #385: claim type rules, limits, quote ends,
pointers, claim prompt v1.2, the claim days job built and switched off, affidavit reader
govdoc-pdf/6, report 0.54.1 (#396); "told" claims beside a call, filler 40, testability step 0.4.0,
true words for untested claims and four follow-ups from #391, report 0.54.2 (#399).
Merged 2026-12-30: the phone-zone question, hold 1.0.0, report 0.55.0 (#403); twenty screens
redrawn with one next step on each page (#397); locking a case clears its text from memory even
when its key file is damaged (#402); an answer to the phone-zone question stands only for the file
it was given for, hold 1.0.1 (#405); the writer of a quoted message is read from the claim, filler
41, testability step 0.5.0, and a case audited twice can be exported (#404); citation tracer
0.10.0, eval only (#400); tests for eleven unguarded checks and Windows tests in six parts (#406); a
quoted message that cuts a number short is not found, matcher 1.2.0, report 0.56.0 (#401).
Merged 2026-12-31: impossible dates, a corrected file read again and a removed file's rows wiped,
filler 42, report 0.58.0 (#407); three sentences on the site corrected (#415); a draft is never read
as sent, and import faults in UFDR and LEAPP, report 0.59.0 (#410); which time zone a phone's times
are read in, hold 1.1.0, `leapp` 0.4.7, report 0.60.0 (#412); the import check compares all an
import stores but a named list, and two scorers refuse an incomplete run, eval only (#418); status
refresh (#421); a LEAPP run on one file is no full extraction, `leapp` 0.4.8 (#420); one merge
(#408) that held what the AI answered, where it ran and what came after the audit, report 0.65.0
(#408), checks that read people, accounts and calls as the records hold them, report 0.61.0 (#411),
every word of a claim read by a check, report 0.62.0 (#413), a recorded decision that stays with
what it was decided on, report 0.63.0 (#416), quotes cut nothing short, exhibits and the Timeline,
report 0.64.0 (#417), and how a claim writes its time, report 0.60.1 (#419).
Merged 2027-01-01: Linux tests in three parts, CI only (#424); one merge (#422) that held Claude
Opus 5.6 by default, chosen per case (#422), "at most" and "exactly" counts that wait for a number
nobody is tied to, report 0.65.1 (#423).
Merged 2027-01-01: a count about the phone's own number waits too, count 1.6.16 (#425,
#428), a steadier timing test (#426), citation tracer 0.22.2, eval only (#427), and corrected
documents (#428), in one merge.
Closed without merging: #383, #384 and #385 (replaced by #396), #238 and #239 (the counsel review actor and counsel guidance; the
counsel-as-examiner direction was dropped 2026-11-07), #245 (the plan C CLAUDE.md wording,
replaced by #250), #50 (small stance model, parked), and #191, #233, #237.
Open on 2027-01-01: #377 (claim search in the app, off, the parts of a claim a person decides, and a
fuller page for untested claims); drafts #203 (site), #240 (per-claim guidance), #241 (hosted agent
bench, eval only), #244 (plan C model server pieces), #390 (validation scorer, v6 readiness marks,
eval only), #409 (the government's document: turned pages, form fields, line numbers), #414 (claim
suggestions from the whole document); Dependabot #242. None of them is described above as on main.
PRs #70, #80, #90 and #100 are empty Grok Product review PRs, never merged.

## 9. Known limitations

1. **A label whose quote fails the check is lost, whatever its stance (issue #69).** The check
   runs before a label's stance is used, so a dropped "contradicts" or "complicates" could let a
   claim with other accepted support go SUPPORTED. The systematic cause is fixed by #76: contacts
   and calls now read the same for the labeler and the check (`record_text` in `core/audit/invariants.py`,
   through `core.enrich.records`), and a test checks every case01 record. A label still drops
   when its quote is not verbatim, has no letter or digit, or takes in only Mabillon's words or a
   placeholder such as "(no name)", and the report shows only a count.
   Replayed offline through the new check (2026-10-15, no model call): every supports,
   contradicts and complicates label of Opus's stored no-sheet case01 run passes (108); Sonnet
   and Haiku (2026-10-14) each lose 2, all on a message whose whole body is "?". The 14B's
   stored runs were not replayed. Opus replay: case01 85% to 95% (sheet), 60% to 70% (no sheet).
   The small model's generated call rows still print the report's time (guide rule 28), unlike
   the product; #50 is not merged, and aligning them is the "Custom model for Baker" thread's.
2. **Opus's wrong "contradicts" on told-frame and undated denials** (section 7). These are
   probe labels, not measured verdicts. With stance v1.1, under rules 0.2.x, such a label on a
   core assumption could have made a wrong CONTRADICTED; since rules 0.3.0 (#98) it cannot on
   its own, though an expert who accepts one still could. The cloud prompt, v1.2 (#93), removed
   every such answer in the Opus tests; with it Opus misses one real contradiction (P065), a
   label that, absent a failed check or other evidence, could leave a claim UNPROVEN.
3. **Real-data formats unverified.** UFDR and AXIOM readers were built from documentation and
   synthetic samples. No real case extraction has been imported. #73 checked the reader on two
   non-Cellebrite test files (27 of 27 records). `mabillon ufdr-check` found 0 differences on three
   public Cellebrite Reader 7.48 packages of Josh Hickman's test phones (#117 and #130, reported;
   pilot gate 5a), but the counts have not been compared with Cellebrite Reader's own, so the
   UFDR reader stays unverified. Cellebrite Excel was run on one real-format Physical Analyzer SMS
   export (#129, reported); no real AXIOM export, and no LEAPP output of a real case, has been
   imported. LEAPP import (#264, #268, #269): a LEAPP manifest in which two entries Mabillon reads
   name one table (in any ASCII case) is refused. An entry that names no table is listed as not
   imported and, unless its count is 0, makes its app (or the call log) not read in full. A call
   duration Mabillon cannot read is stored as unknown and flagged in the coverage. Forwarded messages, and messages carrying a forwarded or quoted original, fail
   closed (#73, merged 2026-10-16): they can neither support nor contradict a claim, checks resting on
   them are inconclusive, and the claim page and report warn. With the schema change Arsh signed
   on 2026-10-16 (PR #89, merged 2026-10-19) the record itself says
   forwarded, with the original author when the extraction names one; the sender field still
   shows the forwarder. The UFDR importer imports each embedded forwarded or quoted
   original (one level) as its own record at `<locator>/Embedded[n]`, marked forwarded with its
   own sender as written, so it fails closed too (#103). The AXIOM importer does the same for one level of quoted original (#116, merged 2026-10-24; field names unverified on a real export). Cases made before then keep only the
   coverage list (same fail-closed behaviour, no author); the report's Versions table says which
   mode a case is in ("Forwarded marks", #95). Native Messages holds iMessage and SMS
   together; imports store each message's service where the export states it (`leapp` since 0.4.0,
   #289; UFDR, Cellebrite and AXIOM since #364, merged in #394, AXIOM's field names unverified on a
   real export), and a source's "Mms" may be RCS: only LEAPP output tells a phone's services apart
   (#394); the report and claim page say so on each claim resting on them (#155, report 0.53.0). Each source's format notice says whether its format and version were tested
   (#145, section 8 item 1).
4. **Local runtime per case rests on one timed run** (section 7): one synthetic case01 run on
   2026-12-07 (MacBook Air M4, 24 GB, main `39e3fa8`; reported), not repeated or timed on Windows. **The local 14B's stance
   labels miss the signed bars:** on the signed set with v1.1, the prompt on main (Arsh's Mac,
   macOS 15.6.1 arm64, `eee8d15`, 2026-10-19), its contradicts precision is 58% (11 of 19, bar 90%) and
   it shows 6 moved traps as supports. Since rules 0.3.0 (#98) a model's "contradicts" never makes
   a claim CONTRADICTED without an expert's acceptance, so a wrong one cannot
   cause a wrong verdict on its own; it costs a review, and still risks one if the expert accepts it. Source:
   `/mnt/project-files/baker/cloud-bench/2026-10-16/fair-14b-vs-opus/local-arm/RESULTS.md`.
5. **Evidence recall is modest.** Opus case01 surfaced key evidence for 35% of claims needing it;
   14 of 20 claims depend on the expert finding or accepting key evidence. Where it ran, the
   fixed retrieval found every key record on case01; the loss is at the stance step (#148).
6. **Writer read from the claim's words (fixed in #77).** When the 14B leaves a sender assumption
   without a person, code reads the writer from the claim (`stated_sender`,
   `core/audit/assumption_filler.py`, from #53). Before #77 it named the wrong person when the
   quote was handed on after the verb ("PETROV texted REYES, who responded 'ok'" gave PETROV), so
   the sender check tested the wrong person (inferred, not measured). #77 fails closed on these
   phrasings: the claim stays without a writer and is refused (UNPROVEN). It is a phrasing guard
   with an allowlist, not a parser. The eval did not move (case01 has no such phrasing).
7. **Curated report against a larger source (on main since #78, merged 2026-10-18).** Lists what a UFDR of the
   same phone holds near each claim that a curated report does not. Tested only on synthetic
   pairs; not checked on any real export. Pairing rests on a shared phone-owner account and the
   same stated device model; no serial number or IMEI is compared. The
   fail-closed rules are strict: a few report records not found hold back most nearby records as
   "may be in the report", and under 95% found lists nothing (`docs/selection-audit.md`).
8. **Other gaps:** no translation in the pipeline; no embeddings; with
   cloud (#68) a key saved for every case (the default in an encrypted case too), or before a case is open, is an
   owner-only plain file; a key is sealed under the case key only when the expert picks Only this case
   (#302); a case on Fast needs no local
   model, but a case on this computer does (#254). The affidavit reader keeps a paragraph whole
   across page breaks, footnote marks, footnote blocks and pleading line numbers (govdoc-pdf/6, #300;
   #384, merged in #396, reads marks written as superscript characters, and keeps a sentence it
   finds cut from the claim model, with a note on the claim page and the sentence in the "Not
   covered" list; a page break between two sentences of one paragraph is joined only where
   paragraphs open with an indent; else it is not, and only after a numbered paragraph is that
   noted; and a paragraph that no number, indent, space or short line sets apart is read into the
   one above; #365 changes how a sentence's last line in capitals is read after an
   abbreviation on the reader's own lists, as its changelog entry sets out: a one-word heading
   that is not on the reader's list of heading words can join the paragraph above, and a last
   line of two or more words, such as "EASTERN TIME." after "p.m.", can still be cut); on OCR pages it cannot tell footnotes from body text; a scanned affidavit is refused
   unless Tesseract is installed by hand, and no installer ships it (#298). Assumption filler limits: a call length with a half, two parts or
   a bound ("more than a minute and a half") is read by code as a range of seconds (#153); an
   account the claim writes by a number in another format, a person's name or one account's
   display name is found by code, and a number or display name several accounts carry is refused,
   never merged (#152); a time zone written beside a claim's time must match the phone's zone at
   that time, or the claim's range is refused; "between approximately X and Y" is read by code as 8
   minutes wider at each approximate end, and whole stated months are read; 24-hour times and
   zones other than US and UTC are left to the model; a count or an absence never takes the
   model's open edge (#255). A case encrypted after import keeps
   those input files' names (#230). The report's # column of a spreadsheet export is not stored;
   cards cite the spreadsheet row (#223).
9. **Count check said "deleted" (fixed in #83, merged 2026-10-15).** Before #83 the count
   check's detail read "N of them are flagged deleted" when counted messages carried the source's
   deletion flag, which breaks the rule that Mabillon never says "deleted". It now reads "N of them
   carry the source's deletion flag" (count check 1.0.1; 1.0.2 since #107; 1.0.3 since #129). Since 1.1.0 (#169) it also counts calls, and since 1.2.0 (#172) one side's messages ("X sent Y three messages") and "exchanged" messages (at least one each way, never failed on one side's silence). Since 1.3.0, rows repeating another row's words within 2 seconds, on any app and from any sender, make the count inconclusive when merging them could change the answer; since 1.3.1 they are read over both sides before a count of one side's messages, and beside timed rows just outside the window, which are never counted (#265). Count 1.4.0 (#287) counts call-only claims with no app named on the phone's own call log.
10. **Cloud caveats (opted-in case).** Retention at Anthropic depends on the organization of the key the expert saved (Mabillon's or the firm's)
   and is not verified by Mabillon; the per-case attestation is self-certified (Mabillon records
   who, when and the exact words, but cannot check the order or consents); hosted labels cannot
   be regenerated, only the recorded labels and rules re-checked (#133).
11. **Code-checked Supported on curated reports (rules 0.5.0, #228).** The same-account check can
   still pass on a curated report that leaves out a second account with the same name, so a
   checked SUPPORTED resting on it could miss that account. "Exactly N" counts are kept with the
   expert for the same reason. Checked SUPPORTED holds 0 false supported only on synthetic data
   with signed assumption sheets; it is unmeasured on filler-made assumptions and on real exports.
12. **A quoted message can still take another act's clock time (filler 25, #303).** In some
   wordings a quote's time comes from another clause or act (for example a time placed after
   another act's verb, a verb outside the timed-act list, a relative clause, or another act
   after the quote), which can give a wrong CONTRADICTED on the time check. In one form, 'PETROV
   told REYES about the text "..."', no row holds the other act, so when the quoted message's
   own sender and time happen to match the claim's time the claim comes out checked SUPPORTED,
   resting on the send and not on the act the claim states (reproduced on synthetic case01,
   2026-12-21, review of #360). The known shapes are
   listed in the Open line of `docs/changelog/2026-12-15-act-clause-borrowed-time.md`; main did
   the same before #303. Shayan chose on 2026-12-21 to merge #303 and fix these after
   validation v6.
13. **Near misses and counts (rules 0.9.0 to 0.11.0, #391).** The near-miss shapes were chosen on
   the development phones, so how often one is shown wrongly on a new phone is unverified. Kept on
   Arsh's decision (2026-12-25): if a true claim's own message is missing from the phone data, a
   message with near words (at most two words off) or with the same words at another time or on
   another app, even on a record whose sender or other side no confirmed link settles, named as a
   near miss and confirmed by an expert, can make the claim Contradicted (a message that a record
   or a confirmed fact shows to be someone else's is never named, nor the same words on the
   claim's own app and in its time range, `core/audit/checks/nearest.py`). Kept as signed (CodeRabbit on #391): in one corner rules
   0.11.0 turns an Unproven into a Supported (an accepted record the count does not name, every
   check passed, and an open model "complicates" on the time; 30 of 28,800 review choices tried);
   the next rules version is to correct it (`docs/changelog/2026-12-25-a-count-and-its-records.md`).
   Results that wait for the phone-zone answer stay unused while a phone is answered "No" or "I
   don't know" (#403).

## 10. Tests and results (main `9c4e8b3`)

Run 2026-11-08 in a Linux x86_64 cloud container (Python 3.12.3), on main's code (the working
copy differed from `9c4e8b3` only in that refresh's docs). Not re-run for the 2026-12-17
refresh; later entries report `make eval` unchanged (case01 model-free 1.00, unreviewed 0.70 until rules
0.8.0 and 0.55 since, hostile PASS, case02 aggregate 0.90; for example #287 on 2026-12-10, #299's
CI and #316 on 2026-12-15, reported):

| Check | Result |
|---|---|
| Lint and format (`ruff`) | clean, 768 files |
| Tests (`pytest`) | 4020 passed, 9 skipped |
| case01 model-free gate | PASS: accuracy 1.00, 0 false supported |
| case01 unreviewed (report only) | accuracy 0.55 under rules 0.8.0 (#316, `make eval` 2026-12-15, reported, not re-run here); 0.70 in this run, before rules 0.8.0; 0 false supported (code-checked supported since rules 0.5.0) |
| Hostile red team | PASS: none of the 7 structural claims went supported |
| case02 hidden case (aggregate, report only) | accuracy 0.90, 0 false supported |

Since #403 every eval run answers the phone-zone question "Yes, it kept this zone" at setup, and
`make eval` also prints what is decided with it unanswered (not part of the run above).

CI (GitHub Actions `checks`, Ubuntu and Windows, local clock set to Pacific) runs the same `make
check` on every push, with the tests split by test file into parts that run at once (6 on Windows, 3
on Ubuntu, #424) and a last job that checks the parts together ran every collected test exactly once
(#314). A first-case workflow (`first-case`, Ubuntu and Windows) walks an examiner's first case in
headless Chromium against the real screen with scripted model answers, from a new encrypted case to
the saved report and unlocking with the recovery key, from a source checkout and from the installed
copy on Windows and Mac (#295). CI also runs pip-audit (`dependency-audit` workflow), which ignores
one Pillow advisory (CVE-2026-137940) that Mabillon's code never reaches and that has no fixed
version yet (#382), and Dependabot opens monthly update PRs (#230). Since 2026-12-17 the merge gate
is a Claude duet review of the latest commit that says "Nothing blocking", with green CI;
`docs/MERGING.md` lines 4 and 8 still name Greptile until Arsh approves their new wording.

## 11. Pilot readiness

**Not pilot-ready for real case data yet.** The pass/fail gates are in
[`docs/PILOT_GATES.md`](PILOT_GATES.md): 16 of 19 met (gate 9 by the timed cloud and Mac local case01 runs of 2026-12-06 and 2026-12-07; gate 11, an outside Windows install of the signed main build `9c4e8b3` that Arsh accepted on 2026-11-10; gate 17 by #92, merged 2026-10-21; gate 1, CI green on 7 consecutive pushes to main through #110, 2026-10-21; gate 10, the signed Windows installer, by the signed main build of 2026-10-20; gate 19, no model-only Contradicted, by #98; gate 2 by #76, gate 3 by #91, gate 14 by the case02 key signed 2026-10-12, gate 6 by #72, gate 7 by #74,
gate 8 by merging #68, gate 12, the buyer documents, by #82; gate 13, the known integrity bugs, by #86 and #88; gate 15, stopped runs never look
complete, was already in place; 18 by the feedback form #82 publishes as
`docs/PILOT_FEEDBACK_FORM.md`). Gates 13 to 18 fold in Grok's
pilot-ready list. Gates 4 and 5a are waived for the first pilot (Arsh, 2026-11-08); they stay
not met, and the gate still open for the first pilot is 16. Gate 9 was re-scoped for Opus on
2026-12-06 and is met (#284, #286; reported): its cloud half timed synthetic case01 on Opus 5.5
(claim proposal 67 s, audit on the gold claims 859 s, $4.39 for the whole command, main
dfee448, one run from a cloud container; it measures time, not accuracy: recall 75% and
no-sheet accuracy 70% are below the 2026-10-15 bars); its local half was timed on 2026-12-07 on
the MacBook Air M4 24 GB (main 39e3fa8, Qwen3-14B Q4_K_M: claim proposal 9 min 26 s, recall
85%; audit on the gold claims with the model filling the assumptions 3 h 31 min, key evidence
retrieved 6%, accuracy not scored). Ready: the demo case, the review screen, encryption,
the Mac and Windows installers, and a pilot kit (data handling, limitations, agreement outline,
feedback form, demo script, go/kill scorecard) in `/mnt/project-files/baker/pilot/`.

Documents for pilots and buyers (#82, merged): onboarding kit
(`docs/PILOT_ONBOARDING.md`), methods note an examiner can cite (`docs/METHODS.md`, no accuracy
figures), and security and privacy pack with a data-flow diagram (`docs/SECURITY_PRIVACY.md`).
A closed-case comparison protocol (`docs/validation/PILOT_CLOSED_CASE.md`, #294) is a draft, not
yet run with an examiner.
One person outside the project installed the signed Windows build and opened the demo (gate 11,
accepted by Arsh 2026-11-10); nobody outside has opened a case or followed the onboarding kit
alone.

Gate 5 is split into 5a, UFDR from Cellebrite Reader 7.48, the first pilot's scope, and 5b, the
other formats, after the first pilot (#144). Neither is met.
The first pilot accepts only UFDR Reader 7.48, and every other format or version must show "not
tested" on screen and in the report; that notice exists on main (#145, section 8 item 1)
(`docs/PILOT_GATES.md`, "Pilot rule for gate 5").

Plan C, the Mabillon-hosted model, was replaced on 2026-11-09 by Opus through a
zero-retention Anthropic account (CLAUDE.md, #250; section 5). No zero-retention agreement is
signed yet.

Before a first real case (the full list is the gates file):
1. Gate 5a is waived for the first pilot; comparing the import's counts with Cellebrite
   Reader's own on the three public Reader 7.48 packages stays open for later pilots. The "not
   tested" notice for every other format and version exists (#145).
2. Opt-in cloud (#68) is available for a case whose protective order allows it: `PROBE_PASSED` lists
   Opus 5.6 (#422, signed 2026-12-31) and Opus 5.5 (#101, signed 2026-10-20) at medium. Opus 5.6
   also needs Anthropic's approval of the key's organization to use it with zero data retention.
   Conditions before a first real case uses it: the Anthropic organization of the key the expert
   saved (Mabillon's or the firm's) has zero data retention in writing, the key is saved in the
   encrypted case with Use it for: Only this case, and with `$MABILLON_ANTHROPIC_API_KEY` and
   `~/.mabillon/cloud.json` unset, and counsel has confirmed the protective order and the client's
   consent behind the attestation. Mabillon's own company, Anthropic organization and written zero
   data retention, which the supplied key needs, are not in place yet (#302 entry, Open). Where the
   tool's reliability may be challenged in court, run the case locally.

Measuring errors in a pilot: experts can flag wrong labels, missed records and verdicts they
disagree with; a redacted summary they choose to share feeds a per-pilot error log. Rates from it
are lower bounds, since flagging is optional. Unused so far.

No pilot has started and no expert has used Mabillon on a real case (per project records; this
cannot be checked from code).

## 12. Customer-facing claims

Rows 1, 2, 6 and 8 re-checked 2026-12-19 on main `ab3978e` (rules 0.8.0), rows 1, 2 and 8 again
2026-12-20 on main `3cae9a2` (rules 0.8.1), row 1's report lines again on `1c3e59c` (#289), rows 1,
2 and 8's rule version again 2027-01-01 on the code this refresh merges into (rules 0.11.0); rows 2
and 6 carry the site wording of 2026-11-25 (#278, #281). Otherwise checked 2026-10-15 against main
`7a14437` (line numbers unchanged on `ae8f24e`; `core/audit/rules.py`, `core/audit/invariants.py`
and `core/report/html.py` lines re-checked 2026-10-16 on #76 with main `79ad922` merged in, since
#76 shifts the last two) and branch #68 (`3c6c1ec`), for the proposed line: "Mabillon tests the
government's specific claims; versioned rules decide verdicts; nothing is supported until your
expert accepts it; runs locally with no network calls." Since #101 the last clause needs the opt-in
qualifier for cloud cases; use row 6's safe wording.

| # | Claim | Status | Evidence | Safe wording |
|---|---|---|---|---|
| 1 | Verdicts come from versioned rules | **True** | `decide_verdict` is the only automated verdict path (`core/audit/rules.py:1`); an expert override is written directly by `override_verdict` (`core/review/actions.py`), as the expert's decision; an override to Supported needs expert-accepted support and cites it (#205), except that one the code checks had supported keeps the checked basis (#228); `RULE_VERSION = "0.11.0"` (`core/audit/rules.py`) is stored on every decision and printed in the report beside each verdict and in its versions table (`core/report/html.py`, `_versions`). Models only label evidence. | "Versioned rules decide verdicts; your expert can override" |
| 2 | Nothing is Supported until the expert accepts it | **No longer true** (rules 0.5.0, #228) | Code checks alone can support communication, timing and count claims, except a claim naming a stipulated phone owner (rule 3c'', rules 0.8.0; rule 3c', `_CODE_MAY_SUPPORT` in `core/audit/rules.py`; since rules 0.6.0 and 0.7.0 an unreviewed model "complicates" on a checked core time does not block it, rules 3d' and 3d''), shown as "Supported by the records (code checks)", with no model label and no reviewer; counsel review would give "Supported (reviewed by counsel)", but nothing in the app writes one yet. A model label still never makes a claim SUPPORTED: AI acceptance covers nothing (`_AI_MAY_COVER` in `core/audit/rules.py` is empty), and the invariants re-check every SUPPORTED on its basis and fail the run otherwise (`core/audit/invariants.py`). A model "contradicts" needs the expert's acceptance before a claim is CONTRADICTED (rules 0.3.0, #98). | Site (2026-11-25, Arsh's wording): "A claim is marked supported only when you accept the evidence, or when the phone records pass every code check. An AI label alone never makes it supported." Scope in the code: code checks alone cover only communication, timing and count claims (rule 3c'), and an acceptance needs no failed core check |
| 3 | "Not found" says what was searched | **True for absence and count findings** | The absence check states what it searched and why the sources can or cannot show an absence (`core/audit/checks/absence.py`); a curated report can never pass an absence (`_coverage_gaps` there); the report has a "Searches and coverage" section (`core/report/html.py`, `searches_section`). An UNPROVEN claim with no evidence names the uncovered assumptions, not a search log. | "When Mabillon finds no contact or counts records, it says what it searched and what the source could show" |
| 4 | The selection audit shows what was left out around each quote | **Partly true** | Shows each quoted, exhibit or examiner-tagged message in its exchange, with the messages not picked (`core/selection/audit.py`). Limits: a quote is placed only when its words fit one message, otherwise it is listed as found N times and nothing around it is counted as left out (`core/selection/picks.py`); names and quotes under two words are not looked up (the same file); messages an examiner left out of a curated report are not in the case to show (`core/selection/audit.py`), unless the case also holds a larger source of the same phone: then the paired selection audit (#78, `core/selection/paired.py`, `docs/selection-audit.md`; tested on synthetic pairs only) lists that source's records the report does not hold near each claim, failing closed when matching is uncertain (section 9). | "...around each quote it can place in the extraction" |
| 5 | Every report has an audit packet: source hashes, model, prompt and rule versions, tamper-evident log | **True, with one nuance** | Page views (time, examiner, page, items) are in the same hash-chained log; time on page is not proof of reading (#111). A reproducibility bundle carries what the verdicts rest on (the whole case on request), and `mabillon verify-bundle` re-derives the verdicts offline (#104). Sources with SHA-256 (`core/report/html.py`, `sources`), versions and model runs with model SHA-256, prompt version, parameters and seed (`_versions`, `regeneration`), Mabillon build (release and git commit), pipeline, rule and quote-check versions in the report's top line and its Run section (`build_label`, `quote_check_label`; PR #91 for the build, the top line and the seed in the versions table), audit-log summary with hash-chain result, last hash and expert actions (`audit_log_summary`; `core/review/audit_log.py`). Nuance: the report shows a summary and the expert entries, not every log entry. The chain detects edits to entries; anchors (`case.db.anchors.jsonl`, the newest entry's number and hash, written when a case opens and when a report is built) detect entries cut from the end back to the newest anchor. Evidence decisions log the expert's typed reason, and a stored reason or status that no longer matches its log entry, or an expert review added or removed without one, blocks the case (PR #86, merged; decisions logged before it carry no reason and are not compared). Neither catches a change to the database and the anchor file together, or entries added and cut between two anchors; there is no signature or external anchor beyond a saved report's last hash. The log is checked when a case opens, on every page while it is open (report and download included), and before encrypting or changing the passphrase; a failed check blocks review and reporting in the screen and the CLI (fail closed; `core/review/audit_log.py` `require_intact`, `ui/app.py` `open_case` and `/report`, `cli/main.py` `_open`; #74). | "A hash-chained audit log; the report prints its last hash" |
| 6 | Runs locally with no network calls | **True for every case not opted in to cloud** | main: true for every case not opted in; `PROBE_PASSED` lists Opus 5.6 (#422) and Opus 5.5 (#101) at medium. `core/` makes no network calls, the screen binds only 127.0.0.1 (`ui/server.py:29`); the installers download the pinned model once at install. #68 (merged 2026-10-15) adds the opt-in Opus integration, one HTTPS request per model call (up to three with retries) to api.anthropic.com (`core/llm/cloud.py`), stance only until #254 and every model job since, used only for a case the expert opts in. "No network calls" would not be true for opted-in cases. Since #254 cloud AI is the recommended choice at setup, so "local by default" is no longer true. | "Nothing goes out the door unlogged": your files stay on your computer; with cloud AI, questions go out one at a time, each logged before it is sent (site, 2026-11-25; the site no longer names the provider) |
| 7 | UFDR tested on real-format exports | **Not yet claimable** (true after #117 and gate 5a sign-off; 5a is not met) | #117, #130, Baker Eval re-run (reported) | "Tested on real-format Cellebrite UFDR exports from public test phones (Reader 7.48); other versions not yet tested" |
| 8 | The rule that sets each status is published | **True** | The verdict rules are one file in the public repository (`core/audit/rules.py`, `RULE_VERSION = "0.11.0"`); each decided claim in the report traces its verdict per core assumption to what the rules relied on (#131), and `mabillon verify-bundle` re-derives verdicts offline (#104). Used for the positioning line against Longeye (project records, 2026-11-07). | "Longeye shows its sources; we also show the rule" |

The public website (`site/`, getmabillon.com) uses only the safe wording above and the one-pager;
update it when these claims change. The site says that Mabillon was tested on synthetic cases and on
public test phones, never on a real case (approved 2026-12-30, #415). The scored validation runs on
public test phones are runs 1 and 2 (iOS 15.3.1), v4 (Android 13) and v5 (iOS 17.3 and Android 14);
other runs there include the Android 12 shakedown and the scored import checks. The site and
customer pages quote no figure from any of them. The site's Book a demo form (`workers/demo-form`) emails
requests to the team and stores nothing.

Claims Mabillon should not make yet: "nothing is supported until your expert accepts it" (row 2,
since rules 0.5.0); any Mabillon-hosted-model wording, because plan C is not built (section 5)
and its customer wording still needs Arsh's sign-off; any claim that Mabillon holds a signed
zero-retention agreement (none is signed yet); "validated",
"accurate" or "court-ready"; any speed figure for local runs (one timed synthetic case01 run,
section 7, is not a figure for real cases), any accuracy figure on real data (all numbers are
synthetic; validation run 1 was a null result and run 2 had insufficient coverage), any error rate from synthetic case01 (0 of 12 false supported
bounds the rate only to 0-24%), that UFDR imports are verified beyond Cellebrite Reader 7.48
exports of public test phones, or that Cellebrite Excel or AXIOM imports are tested on real
exports. Local labels may be described as regenerating exactly only for the 14B with stance
prompt v1.1 on the tested Mac setup; not across machines, and never for a cloud model.
