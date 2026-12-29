# Expert review screen

`mabillon serve` starts a local web server on `127.0.0.1` (port 8765 by default) and the expert
works in their own browser, from a new case to the exported report, without a terminal.
Nothing leaves the computer unless the expert opts a case in to cloud AI (then that case's
stance questions go to Anthropic, docs/ARCHITECTURE.md "Local by default, cloud by opt-in"; what
each one carries and the open limits are in docs/SECURITY_PRIVACY.md, section 5): the
server binds the loopback address only, pages contain no scripts and load nothing from outside,
and `core/`, `core/casework/`, `core/review/`, `core/report/` and `ui/` import no network client
except `core/llm/cloud.py` (tests enforce it).

- `mabillon serve` works on a cases folder (`--cases`, else `$MABILLON_CASES`, else `~/Mabillon/cases`):
  the expert makes and opens cases there.
- `mabillon serve --db case.db` works on one existing case database, as before.
- `mabillon serve --window` (and `mabillon demo --window`) shows the same screen in Mabillon's own
  window instead of a browser (`ui/window.py`, pywebview on the system's web view: WebKit on a
  Mac, Edge WebView2 on Windows). The Mac apps and the Windows shortcuts run it. Closing the
  window stops Mabillon, asking first while an audit runs; downloads are saved into the
  Downloads folder by the screen (`ui/downloads.py`); with no web view it opens the browser.

## Look and navigation

Every page carries one stylesheet, built from one token block (`ui/theme.py`, with each page's
own rules in `ui/css/`); `tests/test_design_system.py` fails on a color, size, space, radius or
shadow that is not a token, and on any text and fill pair under WCAG AA. The look is called
"Case file": a warm canvas holding white cards with a hairline edge, page titles in Instrument
Serif (digits in IBM Plex Sans, since the serif's 1 reads as a lowercase L), text in IBM Plex
Sans, and status words in pills whose words stay ink. Three hues each mean one thing: indigo for
what the expert can act on and where they are, green for the claim as stated, red against it.
Green is only for support an expert, counsel or the code checks stand behind, never a model's
label or the AI reviewer's acceptance. Icons (`ui/icons.py`) and the mark are inline SVG, so
the pages still load no image and run no script. The exported report keeps its own stylesheet
(`core/report/`).

One top bar stays at the top of every page (`Page.wrap` and `_nav` in `ui/pages.py`):

- the mark and name, then the open case's name;
- the three pages used most, **Claims**, **Report** and **Set up and run**;
- **More**, a menu of every page of the case in its groups (review and what it hands over; tools
  to look closer; set-up and record; All cases). It is a `<details>` element, so it opens with
  no script and from the keyboard, and a click outside it closes it. When the open page is one
  of the menu's, the button shows that page's name instead of "More";
- where the model runs ("On this computer", or "Fast: Opus" for a case on cloud AI), the
  reviewer's name (or "Enter your name"), Account when there is one, and **Help**.

In a window narrower than 1100px the three page links fold into the same menu, and under 820px
the right-hand items move to a second row, so nothing runs off a phone's edge
(`tests/test_top_bar.py`).

## Starting a case

**Cases** lists the cases in the folder and makes a new one. Each case is a folder:

```
<cases folder>/<case>/case.db      the case database
                      case.json    its name, when it was made, the expert's claim order
                      inputs/      read-only copies of every imported file
```

**Set up and run** walks through five steps, drawn as a rail. The page's headline says what
waits ("1 step needs you", "The audit is running", "Every step is done"). A done step is one
row: its name, one fact, and the limits it keeps in view as chips ("Limit: untested export
format", "Cannot show absence", "Import needs review", "Stipulated, not a finding"); the row
opens in place. The step that needs the examiner is the one raised card, open. A step still to
do after it is a quiet row, and Run is a dashed panel until its turn. The model step is never a
closed row: it holds the choice of where the case's AI runs, and its cloud consent box and the
box about sexual material involving a minor stay in view in every state, also after the choice
is saved (outside its turn the step is a quiet open card). A form inside a row brings
the page back with that row open (`/setup?open=<step>`), and while a job runs (the page reloads
itself) every row is drawn open. Beside the rail: the case's file and claim counts, its
encryption state, and the last audit as one mark per claim by verdict, linking to Claims. Under
it, "Case file": your name, encryption and backup; the lost-passphrase warning and the
unencrypted-backup warning stay on the closed rows.


1. **Files.** Upload the government document (PDF) and each Cellebrite report (Excel or PDF).
   The upload is written into `inputs/` and SHA-256 hashed as it arrives, then made read-only;
   the importer opens that copy read-only and hashes exactly the bytes it parses, and the two
   hashes must match or nothing is stored. The expert's original is never touched. The table
   shows each source's SHA-256, its coverage (curated report or full extraction) and its record
   count. The same file twice is refused, and a file that fails to import leaves nothing behind.
2. **Claims.** "Propose claims" (the button names the case's model, and waits for the choice
   of where the AI runs) runs `claims propose` in the background, one
   paragraph at a time (a stop keeps what is done; proposing again skips paragraphs that have
   claims). The expert accepts, edits or removes each proposal, adds their own, and moves claims
   up or down: the audit runs them in that order. "Accept all" leaves these proposals
   to be decided one by one, each with its paragraph open and a line saying why (a short list
   when there are several reasons):
   - it does not say on its own which message, call or other record it means: it points to
     something it does not hold ("the message described in paragraph 4", "later that night"), or
     it gives no quote, file name, or date with a time, number or account;
   - it leaves out a limit its paragraph gives ("about", "at least", "only", "not", "none of",
     "during the review period"), or says "not", "only", "at least", "exactly" or "at most" where
     its paragraph does not;
   - it writes a name, number, date or time its paragraph does not, or one the paragraph gives for
     another record or only inside a quoted message;
   - it puts a quoted message in its own words, or quotes only part of one whose rest says "not",
     "only" or "if";
   - it takes a date, a row or a name from an earlier paragraph or a table (shown with the words);
   - code took a full stop or comma out of its quote;
   - it uses a word the document breaks across a line ("lena-" / "ost").

   These marks are reading aids, not findings: the claim may be right, and a claim with no mark can
   still be wrong. When a claim typed as a communication, timing or count rests on something the
   phone's records cannot settle ("before the raid", "at the shop", who a person is), code lists it
   under a type that the records alone can never support, and the row names the model's type and the
   words behind the change. A time counted from an event the document names as a label (`the
   "SEARCH"`) keeps the claim's type: the audit leaves that event to a person. "List it as timing
   again" on the row sets the model's type back in one step, logged under the expert's name
   (`claim.type`); it is refused while an audit runs, and after an audit the page asks for a new
   one. The claim's own words are never changed. "Not covered", folded under the claims, names each
   paragraph where the checks left a proposal out, each paragraph that was not read, each sentence
   no proposed claim came from, and each sentence whose claims leave part of it out, with that part.
   The audit cannot start while a proposal is undecided. After a finished audit with nothing left to
   decide, the claims table folds under one line ("23 claims: reword, reorder or remove one"); a
   change made inside it brings the page back with the table open (`/setup?claims=1`).
3. **Who used each phone.** Stipulate each device's user before the audit, so the sender checks
   decide instead of coming back inconclusive. The expert may go on without one, after ticking
   that they accept inconclusive sender checks.
4. **The model.** "Check the model" (and every audit, first) checks that the configured model
   file is on this computer, that its SHA-256 matches the config, that this computer has enough
   memory (the file's size plus 4 GB), and that the local runtime is installed, each with a plain
   message. A passed hash is remembered for the unchanged file in `~/.mabillon/model-check.json`.
   `mabillon model-check` does the same from the command line.
5. **Run the audit.** It runs in the background, in the expert's claim order, with a rough
   upfront estimate (about 25 model calls per claim, from synthetic case01, at the seconds per
   call measured on this computer, else 43 s from a 24 GB Mac). The computer is kept awake while
   it runs (Windows: SetThreadExecutionState; macOS: caffeinate; Linux: systemd-inhibit; the page
   says if it could not). Options: the AI reviewer (a sorting aid, off by default) and labeling
   claims a failed check already decides.

**Audit progress** shows each claim's state (waiting, labeling, finished), how many of its
candidates are labeled, the new model calls it made, and its finding once finished, with time
left re-estimated from the calls measured in this run. It refreshes itself every 10 seconds
(a page refresh, not a script). "Stop" stops after the claim being labeled; the run is stored as
stopped. If the app closes or the computer loses power mid-run, the next start marks that run
stopped. "Resume" starts a new run on the same order: claims finished before reuse their stored
model outputs and take seconds.

**While the audit runs.** A claim appears for review as soon as all its candidates are labeled.
Each claim's model work runs before anything is written, and its rows are then written in one
short transaction, so the expert's decisions save at once while the model works on the next
claim. Every claim the run has not finished says **Labeling incomplete**, on the screen and in
the exported report, with a banner naming the run shown (an earlier completed run is not mixed
in). Until the run ends the screen refuses anything that would change its inputs: new files,
claim changes, stipulations and re-running the verdicts. Only a completed run is scored by the
eval or re-decided.

## What the expert does

1. **Case page.** Enter your name once; it is recorded with every decision. Check the sources
   and their SHA-256 hashes, and stipulate who used each phone (a stipulation, not a finding;
   every report lists it as a limitation).
2. **Claims queue.** Claims sorted by what needs you: AI-accepted supporting evidence first, then
   supporting evidence nobody reviewed, then contradicting or complicating items, then verdicts to
   confirm. A claim whose supporting evidence no expert has decided shows as
   **Support found: do you agree?**, never as supported. A claim with a model "contradicts" on
   a core assumption that no expert has decided shows as **Contradiction found, confirm to
   finalize** (rules 0.3.0), near the top of the queue: on the claim page, type a one-sentence
   reason and click **Confirm contradiction** (or **Dismiss**). Mabillon records the decision and
   its reason in the audit log and re-runs the verdicts at once, so the claim turns
   contradicted. A claim Mabillon could not set up
   any check for (the assumption filler refused every proposal, for example a name that is no
   person in the case) shows as **Unproven, not tested**, with the refusals, at the top of the
   queue: no check settles it, so the expert checks it by hand. So does a claim that somebody
   "told" another some words, when the typed words found do not fit it and a call may hold them. Its claim page and
   the report list what the case holds (each imported extraction file, the devices in it, its
   kind, coverage and SHA-256), so a claim about the case's own material, such as "based on
   extraction reports for two phones", can be compared at a glance.
3. **Claim page.** The claim, its paragraph as printed, the verdict with its reasons in plain
   words under it (a reason that only says a part is backed, and by what, folds under "How each
   part is shown"; the rules' own text under "Technical details"), then "What has to be true":
   one line per assumption, written once, with that assumption's evidence under it, grouped by
   review state, and the records a failed check cites under the line it failed on. Evidence
   that names no assumption on the list, and an untested claim's search, stay under Evidence.
   Accept, dismiss or reopen each item with a one-sentence reason. "Messages around it" opens
   the item's own page, with the conversation around the record in the phone's local time. A
   record reads as
   one row: sender, time (written "Mar 10, 2026, 11:16:44 AM EDT"; hover for the full value with
   its UTC offset) and its place in the file. The values as exported (UTC, the time as printed,
   the record id) are in the fold beside it, as the report prints them. An item the expert has
   decided is one row (stance, tier, quote, record; a dismissed item says "dismissed by an
   expert"); its "Details" fold holds the messages around it, the form to change the decision,
   the exported values, the link to the item's own page and "Flag this label".
4. **Re-run verdicts.** Decisions do not change a verdict by themselves. "Re-run verdicts" runs
   `core/audit/rules.py` and the invariants again on the stored evidence with the current review
   statuses (`core/review/redecide.py`, also `mabillon redecide`). No model is called, so it takes
   seconds. Claims edited or added since the audit need a full audit (Set up and run).
5. **Confirm or override** each verdict. An override needs a note and prints as an expert
   override. If a model rationale on the claim's evidence is withheld (below), acknowledge each
   one first: the confirm and the override are refused until you do.
6. **Selection.** Every message the government's document quotes, an exhibit quotes or the
   examiner tagged, in its own exchange with the messages around it that were not picked, and the
   quiet stretches the Gaps tab lists in the pauses around it
   ([selection-audit.md](selection-audit.md)). A claim page whose paragraph quotes messages links
   to its passages. It never changes a verdict.
7. **Timeline and Gaps.** The Timeline tab puts every date and time the government document
   states beside the phone records' own timestamps and lists the differences first; the Gaps tab
   lists stretches with no messages or calls on each phone, app and thread. Both are derived by
   code, change no verdict, and appear in the report. Their two case settings (time tolerance,
   shortest quiet stretch) are logged with your name. On the Timeline each record reads in the
   phone's local time with its file and Excel row; that time as the report prints it, the UTC
   value Mabillon stores, the time as the source printed it and the record id are in the row's
   "Exported values" fold. A Gaps card shows the stretch, its times and what was searched; the
   records on either side, with their file and Excel rows and the same exported values, are in
   the card's "Read more". A card inside "Quiet stretches inside single threads" shows every
   row once that fold is open, with its exported values in an "Exported values" fold.
   See [timeline.md](timeline.md).
8. **Report.** View it, save it (`Report` page, or `/report?download=1`), or print it to PDF from
   the browser; the print layout is built in. **Audit log** verifies the hash chain. Each
   entry reads as one sentence ("Accepted an evidence item on claim C05: ..."); the stored
   entry, which the hash chain covers, is in the row's "Full entry" fold with its action id
   and its time in full. An action the screen has no sentence for shows its action id.
9. **Activity.** Every case page you open is written to the audit log as a page view: the time
   (UTC), your name, the page, the claim or evidence item it was opened on, the evidence items
   it listed, and for an evidence item its record and where that record sits in its source
   (source and locator), never the record's text. The Activity tab shows the trail per claim
   (times opened, first and last, time on its pages, evidence opened, your actions) and step by
   step, beside your decisions; `/activity.csv` and `mabillon activity --db case.db [--csv
   out.csv]` export it with each entry's hash. Time on page runs from opening a page to the
   next page you open in the same screen session. The screen runs no scripts, so it cannot tell
   what was on screen or read; a stretch over 30 minutes may include time away and is counted
   apart, and a reload of the same page within a minute of the last load, with nothing done
   between, is one view. Only the address fields a page reads are kept (the item id, and switches
   such as `views=1` or a claim filter); any other field, such as the flag summary's pilot
   name, is counted, not stored. The
   report leaves the activity table out unless you include it for the case (off by default): the
   switch is on the Activity tab, or `mabillon activity --db case.db --in-report on|off --by
   expert:<name>`, and each change is in the audit log with your name. Views change no verdict.
   The Audit log page hides them unless you ask (`/log?views=1`). Code:
   `core/review/activity.py`.

## Rules the screen keeps

- Every change goes through `core/review/actions.py`, so the hash-chained audit log records it.
  The screen never sets a verdict; only `rules.py` does, through a full audit or a re-run.
- Opening a case, every page, form and file upload while it is open (the report and its
  download included), and encrypting it or changing its passphrase first check the audit log
  (below). A failed
  check fails closed: the case does not open, or an open one closes (a background audit or
  claim proposal on it is told to stop after the claim or paragraph in hand, and an encrypted
  case locks), no report is built, and nothing is written. The CLI refuses every command but
  `verify-log` the same way, `report` and `encrypt` included (an encrypted case's log is inside
  its database, so `passphrase` checks it after the current passphrase opens it).
- Under rules 0.5.0 a claim is supported when an expert accepts its key evidence
  ("Supported (expert-confirmed)"), when counsel accepts it ("Supported (reviewed by counsel)"),
  or, for communication, timing and count claims, when every core assumption passed its code
  checks ("Supported by the records (code checks)"). An item the local AI reviewer accepted shows
  its tier as `ai_reviewed` ("AI-reviewed, not confirmed"), and one counsel accepted shows
  `counsel_reviewed`. Only an expert's acceptance shows as `confirmed`.
- The screen and the report use the same labels (`core/review/status.py`).
- Every page passes the same forbidden-word check as the report. Cited text and the
  expert's own reasons and notes are exempt; Mabillon's wording and a model's are not.
- A stance rationale that uses a forbidden word is withheld on its own, so it no longer
  withholds the whole page or report (report 0.16.0, `core/review/withheld.py`). Its item shows
  a **needs expert review** badge and a "Rationale withheld" notice naming the word; the stance,
  the quote and its check stay as stored, and no verdict rule reads a rationale. Read the
  record yourself, then click **Acknowledge the withheld rationale** (or `mabillon acknowledge
  --db case.db --id <evidence id> --by expert:<name>`). Each acknowledgment is an audit-log entry
  (`rationale.acknowledge`) with the item, the word and the SHA-256 of the stored rationale,
  never its text, and it covers only that rationale: a later run that stores another one needs
  a new acknowledgment. The case page and the report list the same withheld items with the same
  count. A forbidden word in Mabillon's own text still withholds the page.

## The audit log check

Three checks, all in `core/review/audit_log.py` (`require_intact`):

1. **The hash chain.** Each entry's hash covers the one before it, so changing or removing an
   entry in the middle breaks the chain from that entry on. The Cases page says "Review blocked"
   and names the first entry that does not match.
2. **The anchors.** The chain alone cannot tell that entries were cut from its end: what is left
   still verifies. So when a case opens, and when a report is built, Mabillon writes the newest
   entry's number and hash to `case.db.anchors.jsonl` beside `case.db` (one line each time it
   changed; entry numbers and hashes only: no case content, no times, no reasons, since the file
   stays unencrypted beside an encrypted case). Every later check requires each
   anchored entry to still be there with the same hash. A log cut back past an anchor, or
   rewritten from there on, is blocked ("the audit log has no entry N ... so entries were removed
   from the end of the log").

3. **The expert's reasons.** Each evidence decision's log entry carries the reason the expert
   typed. A reason changed in the case database after it was logged no longer matches, and the
   case is blocked ("the expert's decision or reason for evidence decision N ... was changed
   after it was logged"). The status the expert chose is compared the same way, and an expert review added
   to or removed from the database with no matching log entry is blocked too. Decisions logged
   before this check carry no reason in the log, so their reasons are not compared; their status
   and presence still are.

A case folder Mabillon cannot write to (read-only media, a locked-down backup) does not open or
report, since no anchor could be recorded: copy the folder somewhere writable and open the copy.

What the anchors do not catch: entries added after the newest anchor and then cut again before
the next open or report, and anyone who changes the database and the anchor file together. The
report prints the last hash; keeping a saved copy of each report gives an anchor outside the
case folder that no one can change. A case made before anchors is checked from its next open on.

### When a case is blocked

Nothing in Mabillon repairs a blocked case, because the record that would say what changed is the
one that no longer verifies. The expert:

1. Leaves the case folder as it is (it is evidence of what happened) and runs
   `mabillon verify-log --db <case folder>/case.db` to record the reason.
2. Restores the case folder from a backup made before the change, if there is one, and opens it.
   "Back up this case" on Set up and run (or `mabillon backup`) makes such a backup: a verified
   copy of the whole folder, under `~/Mabillon/backups` unless another folder is given.
   The restored log must still hold every anchored entry: restore the folder whole, its
   `case.db.anchors.jsonl` with its `case.db`. A restored log older than the anchor file beside it
   is blocked.
3. Otherwise makes a new case from the original files (the government document and the
   extraction reports), settles the claims and runs the audit again. The SHA-256 of each
   original matches the hashes in the old case's reports.
4. Keeps the blocked folder, and notes for counsel why the case was rebuilt.

## Help and bug reports

**Help**, at the end of the top bar, opens on every page, with or without a case open. It shows
the support contact, a short "what Mabillon does and doesn't do" and the bug report in full,
then saves the same text as a JSON file. The report holds no case data (`docs/SUPPORT.md`). An unexpected error on the screen
answers with a plain message pointing to Help, and the error's type and Mabillon file and line (not
its message) go into the next bug report.

## Local-server protections

`127.0.0.1` answers every program and every account on the computer, so each launch makes a
random screen key (`ui/screen_key.py`). `mabillon serve --open` opens the browser at
`/open?key=<key>` (and prints that link); that request sets the key as an HttpOnly,
SameSite=Strict cookie named for the port, and every other request without it gets 403 before
the app sees it. Another account on a shared computer cannot read an open case or the form token
on its pages. The key changes on every launch and is kept, while the screen runs, in
`~/.mabillon/screen/<port>.key` (this account only) for this account's tools, such as the
install smoke tests. Known limit in a browser: cookies are not kept apart by port, so if the
expert opens a page that another account's program serves on another 127.0.0.1 port, in the same
browser, that page receives the key; Mabillon's own window never visits another port. A request
with no Host header naming this server, or with more than one, is refused at the same gate. Typing `http://127.0.0.1:8765` into a browser that has not been through
the launch link shows "This Mabillon screen opens only in the browser Mabillon started".

Another web page open in the same browser can send requests to `127.0.0.1`, so the server
checks the Host header (blocks DNS rebinding), requires a per-session random token on every
form (in an upload, before a byte of the file is written), refuses cross-site requests, and
sends a Content-Security-Policy that forbids scripts, framing and outside loads. The
Referrer-Policy is same-origin: under no-referrer, browsers send "Origin: null" with the
screen's own forms and the Origin check refused every one of them.

## Known gaps

The expert can accept only evidence the audit retrieved. Since retrieval 0.2.0 (#26), on
synthetic case01 every key record of the 15 claims that go to labeling is retrieved, including
C01's contact row and C09's call rows (`make eval`: "key evidence never retrieved: {}"). The other
5 claims (C04, C08, C10, C11, C14) are decided contradicted by a failed core check and are not
labeled; their failed checks cite 15 of their 18 key records. "Also label claims a failed check
already decides" labels them anyway. A real case can still miss a record retrieval did not
find; then the claim cannot reach supported on the screen, and the expert can override the
verdict with a note, which prints as an expert override.

The screen runs one background job at a time, and the audit runs inside the `mabillon serve`
process: closing it stops the audit (finished claims are kept; resume later). Running
`mabillon audit` on the same case at the same time as the screen's audit is not supported.
