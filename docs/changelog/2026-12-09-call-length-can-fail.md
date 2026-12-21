## 2026-12-09: A call's stated length, or "answered", can fail the time check (policy P1) (#304)
- Changed: Arsh approved policy P1 on 2026-12-09: "When a claim states a call's length or that
  it was answered, and every call between the two sides in the claim's window has a recorded
  length outside that range (answered means at least 1 second), the time check fails. A
  matching call with no recorded length, no usable time, or a side that cannot be placed keeps
  it open. A call the log does not hold is not seen, and the report says so." Time check 1.4.0
  to 1.5.0 (`core/audit/checks/timing.py`; 1.4.0 came with #307): a call picked by its parties with
  a stated length fails when the window holds a call between the two sides (two parties, or
  one party and the one phone searched) and every such call has a recorded length outside the
  range. It stays open when a call between them has no length, or has no usable time and a
  length that is unknown or fits; when a call with a party on it names no other side; or when
  a call on the phone names no side at all (`calls_with_no_side`: an Android voicemail row in a
  LEAPP export names no number) and its length is unknown or fits. The detail lists each call
  and its length, says "A call the log does not hold is not seen", and names a curated report.
  A call the phone logged as neither incoming nor outgoing (missed, or direction unknown, as
  an Android voicemail row imports, with a length of 2 to 76 s on the public phones that may be
  the recording's) never passes a stated length or "answered": a fitting row of that kind
  holds the check open and is cited (`_not_connected`; overseer, 2026-12-15, until call kinds
  mark voicemail). On main such a row could pass a stated length (v5 V164 did). Such a row
  (missed, direction unknown or no direction) that may be the claim's call (between the two
  sides with no usable time, naming one side only, or naming no side) also keeps a length fail
  from standing whatever its length, since its length may be a voicemail's; a row logged as
  incoming or outgoing of another length still does not. Decided: a sideless direction-unknown
  row of 0 s holds "answered" open too (Grok round 1 on #304). A call row with a number no confirmed
  link or stipulation ties to anyone (an untied number), on the searched sources and apps and
  not already between the two sides, keeps it open: that number is "a side that cannot be
  placed" and may be a party's (Arsh, 2026-12-21, "Keep it open (Unproven)", on the Claude
  duet's review of 5e89159). After the class came back in four row shapes (5e89159, a18c83b,
  overseer probe M12, a shared phone on f88ec49), it is one rule (`_untied_calls`, overseer
  ruling 2026-12-21): such a row holds unless one of a closed list of reasons dismisses it:
  (a) dated outside the window; (b) logged as incoming or outgoing with a stored length that
  does not fit; (c) a named side, other than a party's own account (or, with one party, a line
  of the phone searched), is tied to a person who is not a party; (d) no party the number could
  be is a person (a party given as a number or handle is that account only; with one party the
  row must be on the one phone searched). A blank side (iOS, UFDR and some LEAPP rows leave the
  phone's own side blank) may be any line on the row's phone. A row no reason dismisses is
  named in the detail and the check is inconclusive. A blank-side row whose named side is a
  party's own account was already a call between them (`owners_calls`) and is unchanged.
  Assumption filler 25 to 26 (`answered_call`, `ANSWERED_S`): a claim that its one call was
  answered ("answered a call from X", "picked up the incoming call", "a call that was
  answered"), with no length, negation, missed, video or voicemail word and one call word,
  gives the call's time row a length of 1 second to a day. "Answered" alone also says who
  took the call, so it is read only beside a caller row; without one the claim keeps its core
  event row (Claude review 2 on #304: with the event row dropped, a call the phone placed passed
  and rule 3c' could carry the claim). No verdict rule, prompt, contract
  or schema changed.
- Where: PR #304 (branch claude/project-thread-pwc30c).
- Verified: new tests in tests/checks/test_unit.py (a length or "answered" fails when every
  call in the window has another length; one party fails only with one phone searched; no call
  in the window never fails; five kinds of row keep it open, three never do; a missed or direction-unknown row that fits never passes a length or
  "answered" and holds it open; Claude review on #304: with one party, a withheld call to the
  phone's own line that may fit holds it open, a source that did not read a named app in full
  never fails (with no app named, the detail lists the apps read only in part), a row logged as neither way never grounds a fail, a row with no side on app "unknown"
  holds a named app's length open, and a missed row outside the window holds nothing; Claude
  review 2 on #304: with no app named, a source that did not read the phone's call log in full
  never fails, and a party who owns the one phone searched is that phone's side, so
  with it alone no length fails; Arsh 2026-12-21: a call with a number tied to no one that may
  fit holds it open on either side, with or without a stored length, logged either way or as
  neither, while one of another known length, one outside the window, one with a number a
  confirmed link ties to a third person, and one beside a party given as a number do not; a
  proposed link places nothing; the same with one person and the phone's own line; a grid of row storage (own line named, blank from, blank to) x
  parties ([A,B], [B,A], [B], [B] plus the own number as an account, [A]) x phone (plain,
  shared with a line of Bee's, no owner stipulation with the own line linked, both, a second
  own line) x row (fits, missed, direction unknown, no length, no time): all 90 judged cells hold
  and each blank-side cell gives what a named twin gives, and every cell with the number tied
  to a third person, connected at 66 s, or a day later fails) and
  tests/test_fill_calls.py (fifteen wordings; an answered call passes on a 100 s call and stays
  open on a missed call with no length; with no caller row, "answered" keeps its event row and a
  call the phone placed never carries the claim). The overseer's probe
  (baker/validation/overseer-checks/pr304-untied-length-2026-12-21/) met on a18c83b (34 hold, 19
  fail controls) and, extended to blank-side rows and party forms, on 18177a5 (run 4, finding M12), on f88ec49 (run 6 grid, the shared phone) and on this head
  before push (63 hold, 35 controls; grid 360 hold cells, 0 twin pairs unequal, 216 controls
  failing; 0 not as required). Case01 C09's "about ten minutes" row now fails (was
  inconclusive). Free replay of stored filler answers (no model call): v5 unchanged at 63 of 150
  (V037 went Contradicted on an earlier head; since Claude review 2 it stays open, because its
  claim names no app and a14's call log is not read in full: 2,154 voicemail rows imported with
  no sides), Android 13 development phone D119 Contradicted (gold Contradicted); iOS 15 C25
  went Contradicted on an earlier head but, since Grok round 1, stays open on an undated Teams
  row with no sides and unknown direction (0 s) that may be its call (replay on main d3acf22,
  after #297 and #318); 0 false Supported and 0 false Contradicted on all three. The 663-claim
  replay was re-run on heads 07c7b16, a18c83b and 18177a5 (PR #304 comments 7903267532,
  7903400151, 7904416328): 0
  false, a13 D119 Contradicted (gold), V164 tier only.
  V043 and V164 stay open on a voicemail row with no number in the window; V164's time row,
  which passed on main on a direction-unknown row, is now held open (verdict unproven both ways). `make eval`: gated
  numbers unchanged (case01 model-free 1.00, hostile PASS, case02 aggregate 0.90; signed-sheet
  cases 03 to 06 report-only accuracy 0.71, 0.54, 0.52, 0.50, the same as main 244b7f8 on
  2026-12-21); case02's
  aggregate key evidence retrieved falls from 62% to 54% (surfaced 59% to 51%, claims ready for
  the expert 16/20 to 15/20; not investigated, since case02 stays hidden).
- Re-signed: case02's gold was re-signed under P1 with the wording Arsh approved on
  2026-12-09 (labeled_by kept), in the signed sheet and its draft generator (aggregate only);
  the code still gives that row under the 2026-12-21 reading. Dropped: the case04 to case06 C45
  re-sign Arsh approved on 2026-12-09 (unproven/inconclusive to contradicted/fail). In each, a
  call in the window that may fit is with a number no confirmed fact ties to anyone, so under
  his 2026-12-21 pick the time row stays inconclusive, which is main's signed gold; this PR no
  longer changes those keys, drafts or tests.
- Open: a curated report may omit the call the claim describes; the policy fails it anyway and
  the detail says so. Unverified: a call answered somewhere other than this handset (a paired
  device, carrier voicemail pickup, forwarding) may be logged on the phone as missed or with no
  length; an "answered" claim about it then comes out contradicted when the log holds a length
  under 1 s (a row with no length stays open). v6 bar 3 and the pilot closed-case tally measure
  this. The policy also needs every importer to store a duration the source does not give as
  NULL, never 0. A call with a number tied to no one holds a length open, so on a phone with many
  unlinked numbers a length rarely fails until the examiner links them.
  Gains were found on v5's key, so they overstate a fresh set; v6 measures them.
- Affects: capabilities (call length and "answered" claims can be contradicted); no privacy or
  performance change; no customer-facing claim change.
- Status doc: pending: in "Other versions (main)", set the time check to 1.5.0 and the
  assumption filler to 26 (`FILLER_VERSION`); in the "6. Checks" row of section 2 (Pipeline),
  add "a call's stated length or 'answered' fails when every call between the two sides in the
  window has another recorded length (policy P1); a call that may fit with a number tied to no
  one keeps it open".
