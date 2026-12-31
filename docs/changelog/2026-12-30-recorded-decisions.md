## 2026-12-30: A decision stays with what it was decided on (#416)
- Changed: a bug hunt on the app found that recorded decisions could outlive, or lose, what they
  rested on. Each point was reproduced on main `6edff364` or `72657b19` first.
  1. "Re-run verdicts" read who used a phone afresh but kept the checks of the last audit, so after
     a phone's user was withdrawn or renamed the demo's C05 became a wrong Supported. Once a phone's
     user, a person, a name, an account's link, a phone's time zone or an event has changed, or a
     phone report was added, a re-run is refused, the claims read "Not current", and every page, the
     report and `mabillon export-bundle` say what changed and ask for a full audit (A1, I34).
  2. An accepted or dismissed record belongs to the words that were read. When a claim's text or
     type changed since, the next audit or re-run puts the record back to open and shows the earlier
     decision beside the words it was made on (W8).
  3. Confirming an expert's override wiped it and its note. It now stays an override, with its note
     and name, and each confirmation is listed under it. Each form that decides a record or a
     verdict, or changes a phone's user, carries what it showed and is refused when that has
     changed. A sign-off that a re-run kept shows the time it was made (P3, P5, P14).
  4. The first user of a phone shared their id with everybody named after them, who took over the
     accounts and names confirmed for the first. Each person now has an id of their own, which
     nobody else ever gets, and keeps what was confirmed for them. Where a name could mean somebody
     already named in the case, an earlier user of the phone too, Set up and `mabillon stipulate`
     (`--same-as`, `--another-person`) ask who it is. Another person, and a name added by hand, is
     always somebody new; code never joins two people. So one person can be named for two phones,
     and two phones named the wrong way round can be put right with one person each (P4, I9, I20).
  5. A chat's list of members, or its own id, is no longer read as a person's name (I36). A saved
     contact names every account on its number, a WhatsApp account too, however either is written
     (I37). A name that one account shows and the contact list saves with another number holds each
     check open whose answer would differ: main gave a wrong Supported and a wrong Contradicted.
  6. A curated report's records that the larger file holds under another app name are no longer
     called left out (I38). Two messages from two senders, on two apps, or sent to other people are
     never copies of one, so a quote found in both is no longer placed on both (I39).
- Where: PR #416, joined with #413's head a6d91f67 (which holds #411, #419 and main a9d43164)
- Verified: Intel Xeon @ 2.10GHz, 4 cores, Linux, Python 3.12.3, no AI call. Each fix has a test
  that failed without it. On the joined code (fc112d2b and 6097007b, 2026-12-31): the whole test
  suite but the held-out case's own files, 29,191 passed, 6 skipped, 1 expected failure. `make
  eval` gives the same numbers as before: case01 1.00 after review, 0 false supported in every
  case. 663 stored practice claims and 181 signed ones: no verdict moved against #413's 96dda925.
  33,968 claims decided on random phone logs, against a second and separate reading of them: none
  wrong. 78,020 random claims about contacts saved with another number: none wrong. The demo's 896
  pages: same verdicts. A case with each kind of decision, exported 64 times: each passes
  `verify-bundle`. Two fixes came in after that, for one fault: "another person", or a name added
  by hand, could get the id of an earlier user of the phone, with what was accepted about them (in
  the demo, C03, C07 and C12 stayed Supported). Tried on 10,400 random histories of who used two
  phones, by command and on the page: whoever is new gets an id the case never had, whoever is
  chosen from the list is that person, and the phone's earlier users of the name are in the list.
  In the demo the three claims are Unproven for another person, and Supported for the earlier user
  chosen again. The 109 test files that name a phone's user or add a person: 17,518 passed, 1
  expected failure. The 663 and the 181 claims again: no verdict moved. A first case walked through
  the app in a browser (59a666fc, 2026-12-30): all 10 steps. On GitHub, 6097007b passed on macOS,
  on Linux and in five of the six Windows parts; that run was stopped before the sixth ended, and
  #408, which carries this change, has the full run.
- Open: after such a change the examiner runs a full audit, which uses the stored AI answers again
  where the records and words are the same. What was accepted about a phone's former user supports
  nothing about the next one, so those records are asked about again (in the demo, C03, C07 and C12
  go to Unproven when the user is put right to another person). A claim reworded and audited by an
  older version keeps its verdict on screen until its next audit or re-run. An override an older
  version wiped stays wiped on the page; the audit log holds it. A form refused as out of date does
  not keep the note typed in it. The forms that reword a claim or link an account are not checked
  for being out of date, as they show no verdict. A number saved as it is dialled at home abroad
  ("07700 900123"), or with no area code, is not matched on People and accounts; the checks hold
  such a claim open. Digits written as words or left out ("919-***-0103") are not read, and a
  contact saved with a short extension ("555-0102 x3") holds a claim open for 555-0103 too. One
  message held on two phones can still be read as two where a phone has a second number its file
  does not name, or where what a conversation's messages list leaves out somebody who never wrote
  there, as a group's own id does. Two groups that share a member are not told apart. A
  `verify-bundle` from before 1.7.0 fails a bundle in which an override was confirmed, or a phone's
  user is not its first. More links are proposed than before, so more records are searched for a
  person; the checks still use only the links an expert confirmed. After a reword, a record that
  the AI reviewer or counsel had decided waits for an expert. On a phone that has no user, a name
  alone brings back the last user it had by that name, with what was decided for them. Somebody
  added by hand, removed and added again is somebody new, whose records are asked about again. A
  claim changed from outside the app while an audit runs is shown as changed, but only the next
  audit asks about its records again.
- Affects: capabilities, customer-facing claims (fewer verdicts stand after a change; none is new)
- Status doc: pending: (1) Header, "Report version": 0.63.0 (this PR), what is decided after an
  audit. (2) Header, "Other versions": identity proposer 1.1.1, absence 1.4.9, caller 1.2.10, count
  1.6.12, sender 1.4.10, time 1.6.13, weekday 1.2.11, same_account 1.0.10, assumption filler 46,
  alternatives 1.2.7, pipeline 0.2.3, bundle format 1.7.0. (3) Section 2, stage 13, add: "A
  confirmed override stays an override, with its note. A form that is out of date is refused. A
  record decided for other words of its claim is asked about again (this PR)." (4) Section 8, item
  3, add: "Where a name could mean somebody already named in the case, Set up asks who it is;
  another person is always somebody new, and one person can be named for two phones (this PR)." (5)
  Section 8, item 4, after "Selection audit (what the document left out)", add: "; messages of two
  senders, on two apps or sent to other people are never copies of one, and an app that another
  tool names otherwise is not called left out (this PR)". (6) Section 8, item 5, replace "re-run
  verdicts keeps an expert's confirmation or override when the verdict is unchanged (logged as
  verdict.carry)" with "re-run verdicts keeps an expert's confirmation or override when the verdict
  is unchanged (logged as verdict.carry, shown with the time it was made), and since this PR is
  refused after a change to something the audit reads (a phone's user, a person, a name, an
  account, a time zone, an event, an added report), which needs a full audit". (7) Section 8, item
  6: bundle format 1.7.0, a verdict.confirm names the override it confirmed and a
  stipulation.confirm its person
