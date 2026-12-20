## 2026-12-15: A call that names neither side holds an absence, an exact call count and a caller open (#308)
- Changed: absence check 1.2.0 to 1.2.1, count check 1.5.0 to 1.5.1, caller check 1.0.0 to
  1.0.1 (`core/audit/checks/`), with a shared reader `calls_with_no_side` in `_common.py`. A call
  row with neither side set may be a call between the claim's two parties. Examples are an
  Android voicemail row, where the Android 13 UFDR has 38 with direction Unknown and the v5
  Android 14 LEAPP has 2,155, or a withheld number with no line of the phone's own. The checks
  read calls only through the parties' accounts, so they never saw such a row.
  - Absence: a fitting row now holds the check open, whether it is a call-only absence or an
    absence of every kind, dated in the window or undated, on a searched source and a matching
    channel. The finding names and cites the first ten rows, then gives a count, and says no
    account is stored on either side of the row, though the source row may state a number (an
    Android voicemail or blocked row keeps its partner's number; Claude duet on acf65b2). It no
    longer says "Found none" beside rows it could not place.
  - Count: a fitting row holds an "exactly" or "at most" count of calls open and is cited (the
    first ten). "At least" is unchanged, and its finding does not mention the rows.
  - Caller: a fitting row holds both a pass and a fail open, since it may be the claimed call or
    one placed the other way. A row fits when all of these hold: it is on a source the check
    searched; its app is one of the claim's apps or the phone's own call log ("unknown", where
    LEAPP stores another app's call placed through telecom; for the caller check, Claude duet
    on 9d1718d), or the claim names none; its length is unknown
    or inside the claim's length range, or the claim gives none; it is dated inside the claim's
    window or has no usable time; and it is on the claim's phone, or the claim names none. When
    such rows are the only calls in the window, the finding keeps "no call between them ... not
    found does not mean it did not happen". A
    pass needs holding because the check reads only rows that name a side, so "every call
    between them was placed by X" could stand beside a row that is the same call placed by Y.
  - All three: a row on a phone whose one confirmed owner is neither party, when both parties
    are people, does not count, unless a confirmed link ties a party to one of that phone's
    own numbers (a shared or borrowed phone); only the first ten rows are cited (Claude
    reviews on #308).
  - Caller, also: a row on the claim's phone that names only that phone's own side holds a
    pass and a fail open under the same fit (first ten cited). Source: the import check's
    scored run 2 (2026-12-16, finding G1), where a UFDR stored an outgoing call with no caller
    and the owner as callee. The caller check skipped the row, because the other side is not on
    it, so "OWNER called X" could read Contradicted beside X's incoming calls in the window while
    the skipped row may be the owner's call to X. The shape is on LEAPP output too: 1 row on the
    v5 Android 14 phone, 1 on the Android 13 UFDR and 6 on iOS 15, all outgoing with the owner
    as caller and no callee. The phone's side here also covers a number a confirmed link ties
    to the phone's owner (Claude review on #308). On a phone no confirmed device_owner
    stipulation gives to one of the sides (no owner, or a third person), a row that sets only
    one side, and names only one party's accounts, holds the same way; a row outside the window
    or with a third party on it changes nothing (Claude duet on 6fe478e).

  Why, found by the validation overseer on 2026-12-15: on a source that writes no list of apps
  read in full (UFDR, Cellebrite Excel, AXIOM), an "exactly N calls" count passed beside such a
  row. No verdict was wrong. Rule 3c' never lets an "exactly" count make a claim supported by
  code, and absence and "at most" counts were already open there, because those imports are
  stored with fidelity unknown or as curated reports. A LEAPP source was already guarded,
  because its importer leaves the phone's call app off the read-in-full list when it holds such
  a row, and that guard is kept. This change closes the gap for any source stored as a full
  extraction, and for the whole-phone counts planned under policy P3.
- Where: PR #308 (branch claude/project-thread-1zc31o)
- Verified: tests/checks/test_sideless_calls.py, plus one call-only absence built by the filler
  in tests/test_fill_absence.py:
  - Every one fails on #287's head and passes now, except the controls: "at least" unchanged, a
    row outside the window or on another app changes nothing.
  - By hand: absence (call-only, every kind, undated), count eq and le, caller pass and fail.
  - Through the UFDR importer, at the fidelity it gives (unknown): the eq count was a pass and is
    now open; absence and le stay open and now name the row; ge passes.
  - A pin that an eq count that passes never makes a count claim supported by code.
  - Through the LEAPP importer: the voicemail row is named and cited.
  - Claude review on #308: a third person's phone, twelve rows (ten cited), a caller with only
    a voicemail row in the window, and an "at least" finding that names no row.
  - Import check G1: "A called B" with an own-side-only row beside B's incoming call is open, and
    the claim is unproven through `decide_verdict`. The controls: without the row the fail and
    the Contradicted verdict stand; outside the window the row changes nothing; a row naming
    both sides is read as before; and with only that row the finding says no call between them
    names both sides. 3 of the 4 tests fail without the change.
  - Claude review on 560740a (2 findings): an own-side row on the owner's linked second
    number holds the caller open, and a voicemail row on a phone a party is linked to holds an
    absence open. Both tests fail without the fix. Replay again: 0 outcomes move.
  - Claude duet on 9d1718d (Blocking 1): a call-log row ("unknown") naming neither side
    now holds a caller result on a named app open; another named app's row still changes
    nothing. One test, failing on 9d1718d.
  - Claude duet on 6fe478e (Blocking 1): on a phone with no confirmed owner, or one a third
    person owns, a row that sets one side only and names only one party's accounts holds a
    caller fail open and is cited; a row outside the window or with a third party on it
    changes nothing. Two of the four tests fail on 6fe478e. Free replay (663 claims): 0 moves.
  - G1 replay (no model call, cloud container, 2026-12-16) on the Android 13 and iOS 15
    development runs, v5 and the X6 claim-extraction runs: 0 outcomes move, and 0 false
    supported or contradicted. Only the detail lines of iOS 15 B06 and B07 name the rows.

  Free replay of stored filler answers (no model call, cloud container, 2026-12-15) on v5 and the
  Android 13 and iOS 15 development runs: no check outcome, tier or verdict changes, and 0 false
  supported or contradicted. `make eval` is identical to main. No caller result changes on v5:
  the Android 14 phone has 2,161 such rows (2,155 call log, 6 in apps), all dated, and none
  inside the two caller claims' windows, which span minutes around 3:32 and 3:36 p.m. on
  July 7, 2024; the nearest is a 2-second call-log row at 4:23 p.m. Both claims were already
  open on #287's head (V037, V038), so no caller pass exists there to hold. The iOS 17 phone
  has no such rows, so its caller results (V030 fail, V032 pass, V033 open) are unchanged.
- Open: the sweep of other readers that select rows by account.
  - The time check fails a call only on its length, and PR D's policy P1 reads these rows for
    that.
  - The sender, weekday and message count checks read messages, where `incomplete_beside` covers
    rows that name no side.
  - The identity check reads contacts and never treats "none found" as a pass.
  - A call that names one side only was already held open by absence and count (`incomplete`),
    and by PR D's length rule; the caller check now holds a row naming only the phone's own side.
  - The ingestion thread plans to store the partner number a voicemail row states, which will
    shrink these rows.
- Affects: capabilities (more call checks stay open on phones with voicemail rows; no new pass
  or fail); no privacy or performance change; no customer-facing claim change.
- Status doc: pending: in "Other versions (main)", set the absence check to 1.2.1, the count
  check to 1.5.1 and the caller check to 1.0.1; in the "6. Checks" row of section 2 (Pipeline),
  add "a call row that names neither side holds an absence, an exact or at-most call count and
  a caller open, and is cited; a call row that names only the phone's own side, or on a phone
  no party owns one that sets only one party's side, holds a caller open".
