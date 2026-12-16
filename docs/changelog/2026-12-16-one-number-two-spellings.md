## 2026-12-16: One phone number written two ways is one party's; own number is no receiver
- Changed: two fixes to how the checks read who is on a record, in core/audit/checks/_common.py.
  - **Number spellings fold.** One North American number, written two ways on a phone app, now
    counts as one party's (`number_of`, `_fold_numbers`, applied in `parties`).
    - The forms that fold: "+19198887386", "19198887386" and "9198887386", with spaces or
      brackets or not.
    - The apps they fold on: SMS and call apps (the tel namespace), a phone's "Native Messages"
      and its call log ("unknown").
    - Why: parties were matched by app and identifier as written. A person tied by a confirmed
      link to "+1 X", or the owner by stipulation, missed every row written "X" or written on
      the other phone app. An absence could then pass, and an "at most" count could pass on an
      undercount. A count between two linked parties has no rule 3c'' hold, so that was a
      possible false Supported. It is real on LEAPP output:
      - v5 a14 Native Messages: one number has 9 rows bare beside 173 with "+1"; a linked
        person's number has 1 beside 19.
      - Call log numbers: 1 on a14 and 2 on ios17.
      - The a14 owner's own number is split between the call log and Native Messages.
    - What never folds: another country's number with the same last ten digits, seven-digit
      and short-code numbers, eleven bare digits not starting with 1, and digits on any chat
      app.
    - Nothing in the case changes: no account, person or link is written or merged. Each
      check's line names every spelling it read as the party's number ("... writes the same
      phone number as an account of X, so the checks read it as X's too (one number in another
      spelling; no account or link is changed)").
    - The sender check still judges "someone else" on the party's own accounts. A folded
      spelling never stops a message the phone recorded as received from failing.
  - **Forms not folded hold open.** Absence and "at most"/"exactly" counts do not pass over
    rows that may hold a party's number in a form not folded, and say so (`other_forms`,
    `other_form_rows`). Those forms are its last seven digits, its ten digits inside another
    number, or on a chat app.
  - **Own number is no receiver** (import check 2026-12-16, F1). A recipient that writes the
    sender's own number is no receiver (`_receivers`). A UFDR import stored an incoming SMS
    with its sender, written without "+1", as the recipient (a12 11 messages, a13 1), so the
    phone's own side was missing. The row is now `incomplete`: absence and count hold it open,
    and the time check cannot fail on it. A note to self (one account on both sides) is left as
    written. Finding F2 changes no check outcome and is not guarded.
  - Check versions: absence 1.2.0, caller 1.1.0, count 1.5.0, sender 1.3.0, time 1.3.0,
    weekday 1.1.0. They are renumbered against whatever lands first.
- Where: PR #323 (branch claude/project-thread-x8ap0v; last in the accuracy chain, after #311;
  on the v6 freeze list)
- Verified: new check tests, a 663-claim replay and make eval, as follows.
  - tests/checks/test_number_forms.py (21 tests). 11 fail without the change: each folding
    spelling, each held form and the one-way count hold. The sender test fails with the fold
    but without the sender's own-accounts rule. The rest check that nothing is written,
    nothing else folds, and a short code still passes.
  - tests/checks/test_own_number_receiver.py (6 tests). 4 fail without the guard, including
    the one false pass found (a person tied to "+1 X" claimed to text "X" stays Unproven).
  - Replay on main 2d77f71 (stored a13, ios15 and v5 runs plus the X6 claim-extraction runs,
    663 claims, no model): 10 claims change, all v5, 0 false Supported and 0 false
    Contradicted:
    - V015 goes Supported (gold supported). It names the stipulated owner, so rules 0.8.0
      (#316) hold it at Unproven.
    - V161 goes Contradicted (gold contradicted).
    - V017, V046, V047, V049, V057, V060, V160 and V162 settle checks (time or sender passes)
      with no verdict change. V049's call is real; its direction is the event row's, untested.
    - X6: nothing moves.
  - make eval identical to main: case01 model-free 1.00, unreviewed 0.70 report only, case02
    0.90 aggregate, false supported 0.
- Open: three limits remain.
  - WhatsApp ids ("1919...@s.whatsapp.net") and "+" numbers on chat apps do not fold. They
    hold an absence or "at most" open instead.
  - A UFDR "unknown" app may also label a chat app with no Source. Its ten-digit identifiers
    are read as numbers, as the filler already reads them.
  - The importer-side cure is to store one account per number (ingestion thread).
- Affects: verdict paths (more code-checked answers on LEAPP; absences and "at most" counts
  hold open where a number appears in an unfolded form); no capability, privacy or
  customer-claim change
- Status doc: no change
