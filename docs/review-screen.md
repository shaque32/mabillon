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
"Case file": a warm canvas holding white cards with a hairline edge, titles and text in IBM Plex
Sans (only the name in the bar is in Instrument Serif), and status words that stay ink beside
their mark. Three hues each mean one thing: indigo for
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
- where the model runs: "On this computer" for a case that sent no question to the cloud, "Fast:
  Opus" for a case on cloud AI, "Cloud AI used" for a case that sent questions and would not send
  the next one (no key, or moved back to this computer); nothing when no case is open; then the
  reviewer's name (or "Enter your name"), Account when there is one, and **Help**.

In a window narrower than 1100px the three page links fold into the same menu, and under 820px
the right-hand items move to a second row, so nothing runs off a phone's edge
(`tests/test_top_bar.py`).

Every page but Claims, the claim page and Timeline is built from one set of parts (`ui/parts.py`,
`ui/css/parts.py`): the title and one line saying what stands, at most one solid button for what
to do next, plain rows, and the exact values, versions and rules in folds at the end. A limit (an
untested export format, a report that cannot show absence) stays in view, never in a fold. Which
step and which claim come next is read in one place (`ui/standing.py`), so Cases, Case overview,
Set up and run, Audit progress, Report and Help never name two different next steps; the next
claim is the first one under "Needs you" on Claims. A page that cannot be shown says what
happened, what is kept and the way on (`ui/error_pages.py`), and shows what was typed in a form
that was not saved, never a passphrase or a key.

## Starting a case

**Cases** lists the cases in the folder, last used first, each with what it needs next and one
button, and makes a new one. After installing it is one form: your name, the case's name and its
passphrase. **Settings** (from Cases and Case overview) holds your name, the AI key for every case
on this computer, the cases folder and the version. Each case is a folder:

```
<cases folder>/<case>/case.db      the case database
                      case.json    its name, when it was made, the expert's claim order
                      inputs/      read-only copies of every imported file
```

**Set up and run** has five steps. Until the audit has run it shows one step at a time: all five
at the left, each with the one fact it holds and the limits its files keep in view ("Untested
export format", "Curated reports: they cannot show that something is absent"), and the open step
at the right. The step the case needs next opens by itself, and any other opens from the list
(`/setup?open=files`, `model`, `claims`, `owners` or `run`). An audited case shows the five as rows
to change, and says what to run again after which change. Under the steps, "Case file" holds
encryption, the keys and the backup; the lost-passphrase and unencrypted-backup warnings stay in
view on its closed rows.

1. **Files.** Upload the government document (PDF) and a report from each phone (Cellebrite Excel,
   PDF or UFDR, Magnet AXIOM XML or Excel). The upload is written into `inputs/` and SHA-256
   hashed as it arrives, then made read-only; the importer opens that copy read-only and hashes
   exactly the bytes it parses, and the two hashes must match or nothing is stored. The expert's
   original is never touched. Each file shows its record count and what it cannot show; its
   SHA-256, who made it and the way to remove a wrongly imported one are in the fold under it.
   The same file twice is refused, and a file that fails to import leaves nothing behind.
2. **Where the AI runs.** The step asks first whether the case has to stay on this computer (it
   concerns sexual material or conduct involving a minor, or someone presented as one), then
   shows the two places side by side: what each sends, needs and roughly takes. The cloud needs
   the examiner's statement, shown whole, and an AI key. On this computer, "Check the model now"
   (and every audit, first) checks that the configured model file is there, that its SHA-256
   matches the config, that this computer has enough memory (the file's size plus 4 GB), and that
   the local runtime is installed, each with a plain message. A passed hash is remembered for the
   unchanged file in `~/.mabillon/model-check.json`. `mabillon model-check` does the same from the
   command line. Nothing is picked or ticked that was not saved before.
3. **Claims.** "Propose claims" runs `claims propose` in the background, one paragraph at a time
   (a stop keeps what is done; proposing again skips paragraphs that have claims). The step then
   shows one paragraph as printed, with its claims under it. One button accepts them and opens the
   next paragraph that waits; reword or remove a claim that is wrong first, or add one. A claim
   with something to check is accepted on its own, with a line under it that says what (a short
   list when there are several things):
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
   under a type that the records alone can never support, and a fold under the claim names the AI's
   type and the words behind the change. A time counted from an event the document names as a label
   (`the "SEARCH"`) keeps the claim's type: the audit leaves that event to a person. "List it as
   timing again" in that fold sets the AI's type back in one step, logged under the expert's name
   (`claim.type`); it is refused while an audit runs, and after an audit the page asks for a new
   one. The claim's own words are never changed. A claim with no date says so, and where the
   document gives one.

   Under the paragraph, folded: the paragraphs no claim came from; "Not covered", which names each
   paragraph where the checks left a proposal out, each one that was not read, each half sentence
   the AI was not sent, each claim that points back without a name, each sentence no proposed claim
   came from, and each sentence whose claims leave part of it out, with that part; every claim in
   one list, to move (the audit runs them in that order), accept together or put back; and the
   events the document defines. The audit cannot start while a proposal is undecided.
4. **Who used each phone.** Stipulate each phone's user before the audit, so the sender checks
   decide instead of coming back inconclusive. The document's own paragraph about the phones and
   the way the claims write each name stand beside the fields. A phone may be left without a user,
   once you tick at step 5 that its sender checks may come back inconclusive. Here too: what the
   document calls each phone. When a name could mean somebody already named in the case, such as
   the user of another phone or an earlier user of this one, the page asks who it is, and nothing
   is recorded until you say. When a phone already has a user, it asks whether only the name
   changes or somebody else used it: the accounts, other names and decisions you confirmed for a
   person stay with that person. "Another person" is always somebody new to the case, whatever
   their name, so nothing confirmed or decided for anybody else counts for them
   (`core/identity/phone_users.py`; `mabillon stipulate` asks the same with `--same-as` and
   `--another-person`).
5. **Run the audit.** The step says what will be checked, on which phones, by which AI and for how
   long (a rough estimate: about 25 model calls per claim, from synthetic case01, at 3.2 s per
   call in the cloud, or on this computer at the seconds per call measured there, else 43 s from a
   24 GB Mac), and what is worth settling first. The audit runs in the background, in the
   expert's claim order, and the computer is kept awake while it runs (Windows:
   SetThreadExecutionState; macOS: caffeinate; Linux: systemd-inhibit; Audit progress says if it
   could not). Options, all off: the AI reviewer (a sorting aid), labeling claims a failed check
   already decides, and skipping the challenge step.

**Audit progress** says how far the audit is, about how long is left (from the calls measured in
this run), which claim it is on, and which finished claims already need you. Its last folds hold
every claim with its counts (questions asked, new model calls, answers that failed a check) and
the times, versions and run number. It refreshes itself every 10 seconds (a page refresh, not a
script), and holds still while a fold is open. "Stop" stops after the claim being labeled; the run
is stored as stopped. If the app closes or the computer loses power mid-run, the next start marks
that run stopped. "Resume the audit" starts a new run on the same order: claims finished before
reuse their stored model outputs and take seconds. After the audit the page groups the claims by
where they stand.

**While the audit runs.** A claim appears for review as soon as all its candidates are labeled.
Each claim's model work runs before anything is written, and its rows are then written in one
short transaction, so the expert's decisions save at once while the model works on the next
claim. Every claim the run has not finished says **Labeling incomplete**, on the screen and in
the exported report, with a banner naming the run shown (an earlier completed run is not mixed
in). Until the run ends the screen refuses anything that would change its inputs: new files,
claim changes, stipulations and re-running the verdicts. Only a completed run is scored by the
eval or re-decided.

## What the expert does

1. **Case overview.** What to do next with its one button, what the audit says so far, the nine
   steps from the files to the saved report, what the other checks found (Timeline, Quoted
   messages, Gaps, Exhibits), and folds with the runs, the versions and each file's SHA-256. Your
   name is recorded with every decision; who used each phone is a stipulation, not a finding, and
   every report lists it as a limitation.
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
   the record's own page: one question ("Does this message support these 2 parts of C05?"), a
   choice for each part, one reason and one button, beside the conversation around the record in
   the phone's local time. A record reads as one row: sender, time (written "Mar 10, 2026,
   11:16:44 AM EDT"; hover for the full value with its UTC offset) and its place in the file. The
   values as exported (UTC, the time as printed, the record id) are in the fold beside it, as the
   report prints them. An item the expert has
   decided is one row (stance, tier, quote, record; a dismissed item says "dismissed by an
   expert"); its "Details" fold holds the messages around it, the form to change the decision,
   the exported values, the link to the item's own page and "Flag this label". A decision
   belongs to the claim as it read when it was made. Once a claim is reworded, or its type set
   back, the next full audit asks again about every record decided before that, whoever decided
   it, and the page shows the earlier decision with the words it was made for
   (`core/review/reworded.py`).
4. **Re-run verdicts.** Decisions do not change a verdict by themselves. "Re-run verdicts" runs
   `core/audit/rules.py` and the invariants again on the stored evidence with the current review
   statuses (`core/review/redecide.py`, also `mabillon redecide`). No model is called, so it takes
   seconds. Claims edited or added since the audit need a full audit (Set up and run). So does
   every claim once something else the audit read has changed: who used a phone, a person or
   another name, an account's link, a phone's or an account's name, a phone's time zone, an event
   the document defines, or a phone report added. The checks read all of these, so a re-run would
   decide on checks that no longer hold: it is refused, and every page offers the audit instead.
5. **Confirm or override** each verdict. An override needs a note and prints as an expert
   override. Confirming an override keeps it one, with its note and the name of the expert who
   set it; the claim page and the report add who confirmed it since. If a model rationale on the
   claim's evidence is withheld (below), acknowledge each one first: the confirm and the override
   are refused until you do.

   A decision counts only for what its page showed. When the claim, its verdict or a decision on
   the record changed after the page opened, in another tab or by a re-run, the press records
   nothing and the page asks you to read it as it stands now (`core/review/as_shown.py`).
6. **People and accounts** (Identities in the menu). One question at a time: "Did this person use
   this account?", with the records for and against beside the answer, and "Who is this?" for a
   name in the claims that nobody here has. Code proposes a link only from names in the records;
   it stays a proposal until you answer, and no answer is filled in. Your answer counts from the
   next full audit.
7. **Quoted messages** (Selection in the menu). Each paragraph that quotes messages, with how many
   messages sent around the quotes are not quoted in the document
   ([selection-audit.md](selection-audit.md)). A quote opens its conversation. A claim page whose
   paragraph quotes messages links here. **Exhibits** does the same for the messages a government
   exhibit shows, once you type them in ([context-restore.md](context-restore.md)). Neither ever
   changes a verdict.
8. **Timeline and Gaps.** The Timeline puts every date and time the government document
   states beside the phone records' own timestamps and lists the differences first; Gaps
   lists stretches with no messages or calls on each phone, app and thread, those on dates the
   document names first. Both are derived by code, change no verdict, and appear in the report.
   Their two case settings (time tolerance, shortest quiet stretch) are logged with your name. On
   the Timeline each record reads in the phone's local time with its file and Excel row; that time
   as the report prints it, the UTC value Mabillon stores, the time as the source printed it and
   the record id are in the row's "Exported values" fold. A gap opens to the record on either side,
   what else the phone holds in that time, the claims about those dates, words the defense can use
   to ask about it, and, in its last fold, the exact values, its usual pace and what was searched.
   See [timeline.md](timeline.md).
9. **Report.** `/report` is the page in front of the report: what still waits before it goes out,
   what it says now and what each verdict rests on, and the main limits it prints. "Read the
   report" opens the report itself (`/report/read`); "Save the report" saves it as one file
   (`/report?download=1`), to print or make a PDF from in a browser; the print layout is built in.
   The page says when the last copy was made and whether the case changed after it. **Request
   letter** drafts the request for the full extractions, saved as a Word document or as text; only
   counsel sends it.
10. **Audit log.** Who did what, when and why, newest first; opening the page verifies the hash
    chain. Steps taken together share a row ("Dismissed 6 records on C20, in 8 decisions"). The row
    opens to each entry as it is stored, which the hash chain covers: its action id, its time in
    full, its data and its hashes. An action the screen has no sentence for shows its action id.
    Find takes a claim, an entry's number, a hash or any word.
11. **Examiner activity.** Every case page you open is written to the audit log as a page view: the
    time (UTC), your name, the page, the claim or evidence item it was opened on, the evidence items
    it listed, and for an evidence item its record and where that record sits in its source (source
    and locator), never the record's text. The page says how many claims you opened, how many
    decisions you made and in how much time, a row for each day; its folds hold each claim (first
    opened, time, decisions), and a claim opens to its decisions one by one. One person is shown at
    a time. `/activity.csv` and `mabillon activity --db case.db [--csv out.csv]` export every step
    with its entry's hash. Time on page runs from opening a page to the next page you open in the
    same screen session. The screen runs no scripts, so it cannot tell what was on screen or read; a
    stretch over 30 minutes may include time away and is counted apart, and a reload of the same
    page within a minute of the last load, with nothing done between, is one view. Only the address
    fields a page reads are kept (the item id, and switches such as `views=1` or a claim filter);
    any other field, such as the flag summary's pilot name, is counted, not stored. The report
    leaves the activity table out unless you include it for the case (off by default): the switch is
    on the Activity page, or `mabillon activity --db case.db --in-report on|off --by expert:<name>`,
    and each change is in the audit log with your name. Views change no verdict. The Audit log page
    leaves them out unless you ask ("With pages opened", `/log?views=1`). Code:
    `core/review/activity.py`; the page counts one person's visits in `ui/visits.py`.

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
  checks ("Supported by the records (code checks)"). An item the AI reviewer accepted shows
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
  a new acknowledgment. Case overview and the report list the same withheld items with the same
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

**Help**, at the end of the top bar, opens on every page, with or without a case open: what to do
next, answers to the questions a reviewer asks, the nine steps, and what every word on the pages
and in the report means, with a Find box. Under "Report a problem" it shows the support contact and
the bug report in full, then saves the same text as a JSON file, and offers the flag summary
([flags.md](flags.md)). The bug report holds no case data (`docs/SUPPORT.md`). An unexpected error
on the screen answers with a plain message pointing to Help, and the error's type and Mabillon
file and line (not its message) go into the next bug report.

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
