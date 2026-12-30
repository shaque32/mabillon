## 2026-12-25: Twenty screens redrawn: one next step on each page (#397)
- Changed: every page of the app but Claims, one claim, Timeline and the top bar, which are as
  they were. Arsh picked the pages from before and after drawings (2026-12-25); he asked for "the
  best possible user experience", with nothing needed left out. Each page now says in one line how
  things stand and shows the next thing to do as its one solid button (two in two states: on the
  report page while the verdicts are out of date, and on Add a claim after one was added), then
  plain rows, with the exact values, versions and rules in folds at the end. What to do next is
  read in one place (`ui/standing.py`), so no two pages name another step or claim. No verdict
  rule, prompt, schema, contract or word of the exported report changes. What works differently:
  (1) `/report` is a page in front of the report: what still waits, what it says, its main limits,
  and when the last copy was made. The report itself is at `/report/read`; the saved file keeps
  its addresses (`/report?download=1`, `/report.html`).
  (2) Set up and run asks where the AI runs before the claims, shows one step at a time, accepts
  the claims of one paragraph in one press (each logged on its own) and records who used each
  phone in one press. A claim with something to check in it is still decided on its own: what to
  check stands beside it (every reason of `core/claims/left_out.py`), then where the document
  says what it leaves open, then its own button. A claim whose type code changed says so in a
  fold with the button that sets it back, and after an audit every page that names the claim
  says that its type changed. Claims proposed after an audit come before the next one on every page:
  no audit can start until they are decided. Where an import's note names more than 12 tables or
  parts Mabillon did not read (a LEAPP report holds hundreds), the names fold under their own words
  and what it means for a claim stays in view. Add a claim gives each type the meaning the signed
  claims prompt (v1.2) gives it, and marks the paragraph's own details that the check on typed
  claims accepts.
  (3) One record (`/evidence`) asks about every part of a claim the record is judged for at once: a
  choice for each part, one reason, one button. All decisions are stored, or none, and only while
  the page still shows what is stored.
  (4) People and accounts asks one question at a time, with the records for and against beside the
  answer. A name in the claims can be set aside as nobody to place, and taken back
  (`core/identity/set_aside.py`: `name.set_aside`, `name.take_back` in the audit log; it ties
  nothing and changes no verdict).
  (5) Exhibits asks about a typed line that is only a name or a time before it saves. An exhibit's
  text can be corrected: the corrected exhibit is added and searched and the old one removed, so
  the audit log shows both.
  (6) The request letter can be saved as a Word document, from the same text as the text file.
  (7) Gaps gives each gap words the defense can use to ask about it, for the lawyer to review.
  (8) The Audit log groups the entries of one step in a row that opens to each stored entry, and
  finds a claim, an entry number, a hash or words. Examiner activity counts one person at a time,
  by the same time rule as before.
  (9) Settings (`/account`) is always there: name, the AI key for every case on this computer, cases
  folder, version. Help answers questions and explains every word, with a Find box, and holds the
  flags summary that was on the Audit log page.
  (10) A page that cannot be shown says what happened, what is kept and the way on, and shows what
  was typed in a form that was not saved, never a passphrase or a key.
  (11) A form that records several things (one record's parts, a paragraph's claims, the phones'
  settings, a new person and the links proposed for them, a corrected exhibit, where the AI runs
  and its key) stores all of them with their log entries, or none (`core/db.py`, `together`).
  Locking an encrypted case also drops from memory what was typed into a form that was refused
  and the counts a page had worked out. A case is locked the same way when its folder or its key
  file goes away, as when a drive is unplugged.
  (12) The question about each phone's time zone (`2026-12-29-phone-zone-question.md`; its words
  are signed and stand as they are) is asked in step 1 of Set up as soon as a phone's file is in,
  and on Case overview, where the claim page links to it. While a result of the last audit waits
  for the answer, every page that names the next step names the answer first: one more audit alone
  would hold the same results again. It never blocks an audit. The step that starts one names the
  phones with no answer, and says that an answer after the audit can need a second audit.
  (13) A claim that no check settles is called that on Help, Audit progress, the Audit log and the
  Report page (`2026-12-26-told-or-typed.md`). A record that holds two texts
  (`2026-12-25-fields-written-twice.md`) says so on One record, People and accounts, Messages
  around a quote, One exhibit and one line of an exhibit, in the report's own sentence where words
  are quoted; under the table of Quoted messages, a line names the quotes that are in such a record.
  A call whose record writes two different lengths is called that on One record, on Messages around
  a quote and in the comparison with a larger file of the same phone. A call that names several
  callers or callees, and a record that writes who is on it or its direction more than once, has the
  report's sentence with everyone read on it on One record, between the record and the form. Where
  the case holds no sender, receiver, caller, callee or direction, these pages say it is not known,
  never that the file does not give it: the file may name two people, of whom neither was stored.
  People and accounts counts such a record for everyone read on it, and draws its conversation. Of
  messages the files do not hold, a page says that none was found, never that none was sent, and
  Gaps speaks of what a phone's file holds, not the phone.
  (14) Every box or table that scrolls sideways or down can be scrolled with the keyboard and has a
  name a screen reader says. An account, a file's name or a link longer than its line breaks where
  the line ends, so no redrawn page is pushed sideways or cut off by one.
  (15) Audit progress and the Report page name what a Contradicted verdict rests on: a check of the
  phone records, a near miss an expert confirmed, records that an expert, or only counsel, accepted,
  or the expert who set it. A record accepted against a part that is not key is not named, as no
  verdict rests on it; beside the verdict on Claims and one claim it still is, as on main. Case
  overview names it for the claim that is next. Of all of them together it says that the phone
  records contradict a key part of the claim, and names the grounds as soon as one rests on a near
  miss or on what only counsel accepted, or an expert set it.
  Fixed on the way: after a phone report was added to an audited case, no page said that no
  verdict rests on it; a report that does not name its tool was listed as made by "None"; while
  Claude read the claims, the time left was worked out at this computer's speed; a claim number
  holding a word Mabillon never prints was taken, and Claims and the report were then withheld; a
  name whose change the audit log could not take was used all the same.
- Where: PR #397
- Verified: on synthetic cases and public phones, with no model, in one Linux container with 4
  cores. Where no other commit or date is named: on 2026-12-30, at 7d863754 against main at
  a80574c8, which is the same code without this change. After it the code changed only in what
  item 15 says of counsel and of a part that is not key (tests).
  120 screens of the 20 pages drawn in Chromium at 1440 and 390 px: none is pushed sideways. 30 of
  them, one or more of each page, held beside their accepted drawings by eye: the same, but for
  words that #396, #398, #399 and #403, or a correction since, brought.
  Claims, 400 claim pages, Timeline and the letter's text file give the same HTML in three saved
  cases, and the top bar is the same on 975 pages but one (`/report`, now a page of its own).
  `packaging/first_case_ui.py`, from no case to a saved report with a stand-in for the AI: 10 steps,
  51 clicks, no page or console error. From that audit on (at edc69bf6, 2026-12-29), pressing only
  the solid button of each page: 50 records decided, the 19 verdicts still open confirmed and the
  report saved, no error.
  Six pages opened in 160 mixes of what can happen after an audit (a phone report added, a record
  decided, a claim reworded, added or proposed, a phone's zone answered): the same next step on each
  in 157; in the other three, one record was decided or nothing waits, and a page leads to the same
  step from another place. 432 pages of three cases made from four public phones opened, none
  failed. Forms and addresses sent as they are and in wrong shapes, 41,545 times (at f3090e97): no
  crash, and nothing saved by a form that was refused. axe-core 4.14.1 on 140 drawn pages at both
  widths: 39 findings, 167 without this change.
  New tests for every page, `ui/standing.py`, `ui/visits.py` and `core/identity/set_aside.py`.
  Speed on a phone of 200,000 messages (`eval/large_phone.py`'s case; at 55b4a410 against the same
  code without this change), first opening and again, in seconds: `/report` 0.1 and 0.1, was 20 and
  18 (the report itself, now at `/report/read`, takes as long as before: 2026-12-25); Quoted
  messages 4.2 and 1.1, was 9.3 and 4.4; Exhibits 2.5 and 0.3, was 0.4 and 0.5; one record 1.1 and
  0.1 after its claim's page, 3.2 and 0.1 as the first page opened, was 0.1; one exhibit 1.5 and
  1.3, was 0.8 and 0.9; Audit progress 0.5, was 0.1; Set up and run 0.1, was 0.6; the other pages as
  before. The names an exhibit may print are read once each (`core/restore/store.py`), with the same
  answers on 44,002 texts.
  The identity links proposed before and after are the same, in the same order, with the same
  records for and against: 6,534 on the four practice phones (their own people and 760 more names
  taken from the phones) and 712 on the five open synthetic cases. Setting a name aside leaves every
  stored row, verdict and check as it was, also in an audit made meanwhile (test).
  Audited again: 663 stored claims on the practice phones and synthetic cases, with the same
  assumptions, checks and verdicts; 181 claims of the open synthetic cases with the simulated
  examiner, with the same verdicts and the same exported report but for its times, run ids and
  hashes.
  The whole suite, lint and eval: CI on the PR.
- Open: looked at in Chromium only; Safari, the Mac and Windows windows and a printed page
  are unverified until the CI jobs and a person have looked. No examiner has used the new pages.
  The citation tracer (`eval/fidelity/`) reads six of these pages word for word; its own entry
  (0.9.0) names them and the ones it does not read. The report still says the full trail is on the
  Activity page: every entry is on the Audit log page and in the CSV; that sentence needs a report
  version of its own.
- Affects: capabilities (a name set aside, an exhibit corrected, the letter as a Word document),
  performance (pages only, numbers above) and privacy, on this computer only. What was typed in a
  form that was not saved is shown again on a page that explains what happened, from a fixed list
  of boxes (`TYPED_IN`, `ui/error_pages.py`), never a passphrase or a key. Locking a case drops
  from memory what was typed there before it, and the counts the pages had worked out;
  `docs/encryption.md` lists what else it drops, and what can stay until Mabillon closes. A case
  whose key file alone went away or was damaged was closed with its key still in memory; now it is
  locked, as when its folder goes away. An AI key given with the choice of where the AI runs is
  saved only when that choice is. Not verdicts, network use, the exported report or
  customer-facing claims.
- Status doc: pending: §5 "Sign-in, built and off": replace "no Account page" with "the Settings
  page (`/account`) says this version has no accounts". §8 item 3: replace "a redacted summary
  download (on the Audit log page since #177)" with "a redacted summary download (on Help since
  #397)"; replace "the case page shows them and the flags summary read-only (#177)" with "Case
  overview shows them and counts the flags (#397)"; replace the sentence that starts "Set up and
  run (#350) is a rail of five steps" with "Set up and run (#397) has five steps (files, where the
  AI runs, claims, who used each phone, run) and shows one at a time until the case is audited;
  the choice of where the case's AI runs stands on its own step with its statement and the box
  about sexual material involving a minor, whole and never folded"; replace "and the case page
  leads with the claims that need the expert and a verdict count" with "and Case overview leads
  with the next step, the results so far and the nine steps from files to report (#397)"; replace
  "An Activity tab lists the examiner's page views" with "Examiner activity counts one person's
  visits, time and decisions from the logged page views (#397)"; add "`/report` is a page in front
  of the report, which is at `/report/read` (#397). Every page that names the next step reads it
  from `ui/standing.py`." §8 item 4: add "a name in the claims can be set aside as nobody to place
  (audit log only), an exhibit's text can be corrected, the request letter can be saved as a Word
  document, and Gaps gives words that ask about each gap (#397)". §8 item 5, after the first
  sentence: add "An encrypted case is locked at its next page or button once its folder or its key
  file is gone. Locking drops from memory what `docs/encryption.md` lists, not everything: some of
  what was read or typed last, and a recovery key not yet written down when the folder went away,
  can stay there until Mabillon closes, and Python cannot promise to wipe memory (#397)." §8 item
  7: replace "a Help tab on every screen page with the support contact, a short
  what-Mabillon-does, and a bug report" with "Help on every page with or without a case: the next
  step, answers to common questions, what every word means, Find, the support contact, and a bug
  report". The paragraph on CI: its edit is in
  2026-12-30-six-windows-test-parts.md, which replaces the one to five parts.
