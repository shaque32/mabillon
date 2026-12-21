## 2026-12-16: One phone number written two ways is one party's; own number is no receiver
- Changed: two fixes to how the checks read who is on a record, in core/audit/checks/_common.py.
  - **Number spellings fold.** One North American number, written two ways on a phone app, now
    counts as one party's (`number_of`, `_fold_numbers`, applied in `parties`).
    - The forms that fold: "+19198887386", "19198887386" and "9198887386", with spaces,
      brackets or Unicode format characters (the direction marks phones wrap numbers in) or
      not.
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
    - Where a bare spelling folds: a spelling with no "+1" folds only when every source that
      holds it records a North American zone (US, Canada, US territories, the Caribbean NANP
      zones). On a phone with another zone, or no zone recorded, the same ten digits may be
      another country's number, so it never folds and `other_forms` holds it open instead. Two
      spellings both written with "+1" fold on any phone (Claude duet review on d7e8fbc).
    - What never folds: another country's number with the same last ten digits, seven-digit
      and short-code numbers, eleven bare digits not starting with 1, and digits on any chat
      app.
    - Nothing in the case changes: no account, person or link is written or merged. Each
      check's line names every spelling it read as the party's number ("... writes the same
      phone number as an account of X, so the checks read it as X's too (one number in another
      spelling; no account or link is changed)").
    - A spelling a confirmed link or stipulation ties to another person never folds. The note
      names the conflict, and the hold below covers it.
    - A phone's own line never joins a party by the fold, nor does another spelling of one
      (Claude duet review on e4cd532). A copy from such a spelling may be the owner's act or a
      received copy the import wrote with the phone's own number; three rounds of direction
      rules (incoming, then missed, then absence by caller and an owner tied by a link alone)
      each left one more check reading it as the owner's, so the rule moved to its source.
      Such a spelling is held like any unfolded form: every check leaves its records open, and
      the sender check reads a copy from it as unknown unless a confirmed fact ties it to
      someone else. A party's own accounts (a stipulated phone's lines, a linked account) are
      read as on main. The cost: the a14 owner's number, a device line on the call log and
      "+1" on Native Messages, no longer folds, so V056 and V161 stay Unproven as on main.
      A plain account that shares its key with another phone's own line is such a spelling
      too (Claude duet review on 43b2388): folding its key brought that phone's line into the
      party through the key. After the fold, every folded key is checked again; one that
      reaches a phone's own line, or a spelling of one, is dropped and held, and if any still
      would, the party folds nothing (fail closed).
    - The sender check still judges "someone else" on the party's own accounts.
  - **Forms not folded hold open.** Absence and "at most"/"exactly" counts do not pass over
    rows that may hold a party's number in a form not folded, and say so (`other_forms`,
    `other_form_rows`). The hold is loose on purpose: once everything but digits is dropped,
    any identifier on any app that holds the number's ten digits as a run, or ends in its last
    seven. Examples: "tel:+1...", "sip:+1...@carrier", "+1...;ext=4", "919/555/0102",
    "+44 ...", the number on a chat app or in a WhatsApp id. Rows the check already reads as
    between the two are not held again. A quote copy on such an account also keeps the time
    check from failing and the weekday check from passing (`form_accounts`). Such rows are
    read on the claim's channels as the parties' own rows are: a message that may be on the
    service named (`channel_maybe`: no stored service on a phone's own messages app, an iOS
    "SMS", an SMS for an MMS) holds too, so a held form never passes where the linked
    account's row would not (overseer grid on ecb575b: "at most 0 SMS with Y" passed over an
    SMS from tel:+1...). The hold reads both ways: a party whose own linked account writes the
    number in such a form still holds rows on the plain spelling, in absence, count, time and
    weekday. The hold reads digit runs both ways, with no list of separators
    (`_party_numbers`): every ten-digit run in a party's account that reads as a number (or,
    with none, every seven-digit local run; and seven digits written as their own group or
    groups beside a ten, "555-0102 or 2125550188") is matched as a run in the other account's
    digits, and the other account's ten-digit runs in the party's. A party account of seven
    digits or more that gave no number would hold every such account instead (runtime guard;
    validation overseer on f26c12b: "9195550102p4", "+19195550102:5060", "... then 4" and 10
    more spellings slipped a separator list).
    The caller check holds too: a call on a form of a party's number keeps both its pass and
    its fail open and is named (Grok review on ff75ce0).
  - **Own number is no receiver** (import check 2026-12-16, F1). A recipient that writes the
    sender's own number is no receiver (`_receivers`). A UFDR import stored an incoming SMS
    with its sender, written without "+1", as the recipient (a12 11 messages, a13 1), so the
    phone's own side was missing. The row is now `incomplete`: absence and count hold it open,
    and the time check cannot fail on it. A note to self (one account on both sides) is left as
    written. Finding F2 changes no check outcome and is not guarded.
  - **One rule for "the same line".** The fold and the receiver guard both ask one function,
    `line_match` (validation overseer and Claude duet review on 96c4722: the guard dropped a
    recipient on digits alone, so a different person's "+15512345678" came off an SMS from
    a Mexico City "5512345678", and a WhatsApp copy of the words then failed a time check or
    passed a weekday check). Two accounts are the same line when they share a key, or both
    write one number, both for sure a +1 number (the zone rule above) and no confirmed fact
    ties them to different people. Tied to different people, the recipient stays. The same
    digits but not sure they are one number: who received the row is not known, so it keeps
    no receiver and is `incomplete` (keeping the recipient would let the F1 row pass an
    absence on a phone with no zone). A source test fails on any other comparison of
    `number_of` values in core/. Lookups are built once per case.
  - **A call's length and counts by direction** (Claude duet review on 26a95cb; overseer
    probe_metamorphic). The call-length fail (policy P1) now asks `other_form_rows` too: a
    call on a spelling of a party's number the checks do not fold, of the claimed length (or
    not connected), may be the claim's call, so the time check names it and stays open, as
    the caller and count checks already did. With one party and the phone, the other side is
    the phone's own lines. (The count-by-direction rule for own-number copies that rounds
    26a95cb and e8dfa66 added is replaced by the own-line rule above.)
  - **Other explanations read the same parties.** "Other explanations" and the challenge step
    (`core/hypotheses/explain.py`) build parties with `parties()` and read rows through
    `messages_for_accounts`, so they read the folded spellings and the own-number receiver
    rule too: a day-boundary search can now find a row written in a bare spelling. Their
    version goes 1.1.0 to 1.2.0, so a bundle exported before this change gets a NOTE on its
    re-run searches, not a FAIL (`core/bundle/verify.py`; Claude duet review on 923d83e).
  - Check versions (re-synced on main after #304, 2026-12-21): absence 1.2.1 to 1.3.0, caller
    1.0.1 to 1.1.0, count 1.5.1 to 1.6.0, sender 1.3.0 to 1.4.0, time 1.5.0 to 1.6.0, weekday
    1.1.1 to 1.2.0. The number-forms hold stands beside #308's sideless-call hold in absence
    and count, and the time check reads the unfolded spellings over the rows before its party
    filter (main moved that filter above it, #307), beside #304's untied-number and
    not-connected holds. A sideless-call test's other party
    (tests/checks/test_sideless_calls.py) now writes a number no call names: the account it
    took before writes the log's own calls' number, so with the fold those calls are contact
    that day and the absence rightly fails.
- Where: PR #323 (branch claude/project-thread-x8ap0v; re-synced on main after #304; on the v6
  freeze list)
- Verified: new check tests, a 663-claim replay and make eval, as follows.
  - tests/checks/test_number_forms.py (84 tests at first, 128 now). 11 fail without the change: each folding
    spelling, each held form and the one-way count hold. Overseer probe (2026-12-16, 22
    shapes): 6 decorated spellings passed an absence and "at most 0" on the first version.
    They are tests now, and fail on it, as does direction-mark folding. Claude review on
    #323 (4 findings) added 6 more tests. 4 of them fail before its fixes: the received own
    number, the time hold, the weekday hold, and a spelling confirmed as another person's.
    Overseer re-probe on 4edaf24 (37 shapes): 36 held or passed as required; the number in
    full-width digits passed. Number reading is now NFKC after dropping format characters
    (account keys stay NFC), so full-width digits fold; digits in another script hold open
    and never fold. 3 tests, 2 fail before the fix. No account in the replay databases reads
    differently under the new reading, so the replay below is unchanged. Controls: an email and a user id with
    other digits, a different number, and a different full-width number still pass. The
    sender test fails with the fold but without the sender's own-accounts rule. The rest check that nothing is written,
    nothing else folds, and a short code still passes.
  - tests/checks/test_number_forms_channels.py (31 tests), the overseer's grid built from
    parts: every stored service, every channel list, 3 folded and 6 held spellings. 10 fail
    before the channel read (60 of 540 cells passed where the linked account held open).
  - tests/checks/test_number_forms_both_ways.py (47 tests at first): a party linked only to an
    unfolded form (tel:, ;ext=, sip:, a pause, slashes, seven digits, "001", an "x"
    extension, Arabic-Indic digits) against a row on "+1..." and on ten bare digits, controls
    with another number, the time check, and the caller check both ways on a form call
    (seven digits, tel:, a WhatsApp id, "+44"). 30 of the 42 outcome tests fail on ff75ce0.
    Overseer probe_linked_forms (16 linked spellings, messages and calls, absence and counts;
    caller both ways): on ff75ce0 1,022 of 1,484 and 556 of 668 cells wrong, now 0 and 0.
    Then built from parts (7 prefixes x 6 separators x 15 suffixes, against "+1...", ten
    bare digits and seven digits; controls with another number) plus the guard: 166 tests in
    the file, 77 of the 105 parts-built cases fail on f26c12b. probe_linked_forms run 2 (35
    linked spellings): 1,274 of 3,346 and 494 of 1,504 cells wrong on f26c12b, now 0 and 0;
    other-number rows held under an unfolded linked form stay 0.
    Run 3 part C (816 linked spellings from the overseer's own parts, 57,120 different-number
    control cells): 6 spellings, a local seven-digit number beside a second full number, held
    nothing on 625ce28; now 0 PASS, 0 caller cells wrong, 0 controls not passing. 16 tests
    (local number x joiner x prefix), all fail on 625ce28.
  - Country rule (Claude duet review on d7e8fbc): 11 tests in tests/checks/test_number_forms.py
    (bare spellings on Mexico City, Shanghai, London and no-zone phones never fold; on Chicago,
    Toronto and Puerto Rico they do; both "+1" fold anywhere; a bare key also on a source abroad
    never folds), 5 fail on d7e8fbc. Overseer probe_fold_country: 0 of 2,160 cells pass where
    they must hold, rules 2 and 3 0 wrong; probe_linked_forms A, B, C 0 with controls passing;
    probe_number_forms and probe_merged_holds unchanged.
  - Round 26a95cb: 8 tests in tests/checks/test_number_forms_both_ways.py (a call of the
    claimed length on "tel:", ";ext=" and a bare spelling on a no-zone phone, with the owner
    and a number and with a number and the phone, plus a different-number control; 6 fail on
    26a95cb) and 6 in tests/checks/test_number_forms.py (received and sent copies from the
    bare own number, messages and calls; 4 fail on 26a95cb). Overseer probe_metamorphic:
    HELD 0 of 5,859, OWN 0 of 63, FOLD 0 of 7,584 (26a95cb: 120 and 36); every older probe
    unchanged at 0. Replay vs 26a95cb: 0 moves, 0 false, X6 0.
  - Round e8dfa66: the direction rule is an allow-list. tests/checks/test_number_forms.py
    reads messages (incoming, unknown) and calls (incoming, missed, unknown x 0 s, 60 s, no
    length) for "at least 1" and "exactly 1" (held), a direction never stored (none,
    "rejected", "blocked"), the outgoing copy against the same row on the phone's own
    account, and the sender and caller checks on such a copy; 12 fail on e8dfa66. Overseer
    probe_metamorphic run 3 grid: OWN 0 of 372 (e8dfa66: 66), outgoing control 0 decided
    otherwise, HELD 0 of 8,049, FOLD 0 of 12,324; older probes and the untied grid (0 of
    360) unchanged. Replay vs e8dfa66: 0 moves, 0 false, X6 0.
  - Round e4cd532 (own-line rule): a grid in tests/checks/test_number_forms.py over check
    (sender, time, caller, absence by caller, count by side at least 1 / exactly 1 / at most
    0) x stored direction (outgoing, incoming, missed for calls, unknown) x owner tie
    (stipulation; a link to one spelling only) x the own line stored bare or "+1": every
    record from a spelling the owner is not exactly tied to decides nothing; controls on the
    exact account still decide. 29 fail on e4cd532. Overseer probe_metamorphic: HELD 0 of
    8,454, FOLD 0 of 13,728, TWO 0 of 660; OWN 26 of 906, the same 26 cells as on main
    8d25ce0 (a claim that names the device account itself; exact accounts are read as on
    main, post-v6 list). Older probes and the untied grid unchanged at 0.
  - Round 43b2388 (shared key): two phones, the owner stipulated on phone A, X linked to the
    bare spelling on A, a recordless "+1" account on A, and phone B's own line on that "+1"
    number with one row from it in every direction: 9 tests, every check open; a party never
    folds a phone's own line; a link to the exact account still decides. 8 fail on 43b2388.
    The overseer's invariant, as a test: an account that holds no record changes no outcome
    (5 spellings of X's number x every other spelling as a recordless account x 7
    directions); 28 of 35 fail on 43b2388. probe_metamorphic BRIDGE 0 of 3,360; HELD 0 of
    8,454, FOLD 0 of 13,728, TWO 0 of 660, MIRROR 0 of 4,248, OWN the same 26; older probes
    and the untied grid unchanged at 0. Replay vs 43b2388: 0 moves, 0 false, X6 0.
  - tests/test_hypotheses.py: the day-boundary search finds a late bare-spelling message on a
    New York phone and with "+1" on a Mexico City phone, not bare on Mexico City; pins
    alternatives 1.2.0. On main it finds nothing. tests/test_hypotheses.py and
    tests/test_challenge.py pass (170).
  - tests/checks/test_own_number_receiver.py (11 tests): the duet's repro on Mexico City and
    New York (time stays PASS on the SMS, weekday stays inconclusive; both fail on 96c4722),
    the same digits with no links on Mexico City and with no zone (time never FAILS, weekday
    never PASSES), the F1 row on a New York phone. Overseer probe_receiver_guard on the new
    code: part A 0 of 560 cells wrong and 0 held where the reference passes (96c4722: 120
    wrong, 210 held); part B 0 of 168 F1 cells pass. fold-country, linked forms, number forms
    and merged holds unchanged at 0. Replay vs 96c4722: 0 moves, 0 false, X6 0.
  - The first 6 tests in tests/checks/test_own_number_receiver.py: 4 fail without the guard,
    including the one false pass found (a person tied to "+1 X" claimed to text "X" stays Unproven).
  - Replay (stored a13, ios15 and v5 runs plus the X6 claim-extraction runs, 663 claims, no
    model): against main 8d25ce0 no claim changes since the own-line rule (round e4cd532), 0
    false Supported and 0 false Contradicted. Before it, 9 v5 claims moved, all on the a14
    owner's own number in two spellings: V056 and V161 went Contradicted (gold
    contradicted) and V015, V046, V047, V049, V057, V060 and V160 settled checks with no
    verdict change; the own-line rule takes all 9 back to main's result (2 decided lost
    against e4cd532, both gold contradicted, 0 false).
    - X6: nothing moves.
    - The country rule moves no claim against d7e8fbc (0 moves, 0 decided lost).
  - Decorated spellings in the stored DBs (v5 a14 and ios17, a13, ios15; 2,075 + accounts):
    none written with tel:, sip:, an extension or pause, slashes, 7 digits or a 00/011
    prefix. One identifier has a format character (an emoji name on ios15), not a number.
  - make eval identical to main: case01 model-free 1.00, unreviewed 0.55 report only, case02
    0.90 aggregate, false supported 0.
- Open: the cost, and three limits.
  - Cost (round e4cd532, overseer ruling: push, fix after v6): on the 663-claim replay this
    PR is now 0 moves against main. V161 and V056 (gold contradicted) go back to Unproven,
    and the 7 tier moves (V015, V046, V047, V049, V057, V060, V160) go back to main's
    result: all rested on the a14 owner's own number, a device line on the call log and "+1"
    on Native Messages, which no longer folds. What the PR still does: it closes main's paths
    where a check decides over a row on another spelling of a party's number. Restoring the
    a14 shape with one central rule is on the post-v6 list (baker/plans/v5-accuracy.md).
  - WhatsApp ids ("1919...@s.whatsapp.net") and "+" numbers on chat apps do not fold. They
    hold an absence or "at most" open instead.
  - A UFDR "unknown" app may also label a chat app with no Source. Its ten-digit identifiers
    are read as numbers, as the filler already reads them.
  - The importer-side cure is to store one account per number (ingestion thread).
- Affects: verdict paths (checks hold open where a party's number, or a phone's own line,
  appears in another spelling; no net replay change against main); "Other explanations" and the
  challenge searches read the folded parties (alternatives 1.2.0); no capability, privacy or
  customer-claim change
- Status doc: pending: (1) In the header list of re-read versions, after "weekday 1.1.1",
  add "; absence 1.3.0, caller 1.1.0, count 1.6.0, sender 1.4.0, time 1.6.0 and weekday 1.2.0
  since #323, re-read at" the merge commit, and change "alternatives 1.1.0" to "alternatives
  1.1.0 (1.2.0 since #323, re-read at" the merge commit ")". (2) In "Other versions (main)": absence 1.2.1 ->
  1.3.0 with "; 1.3.0 #323: a party's number in another spelling folds or holds it open, and
  a recipient that writes the sender's own number is no receiver"; sender 1.3.0 -> 1.4.0 with
  ", 1.4.0 #323: a copy from a spelling of the party's number the checks do not fold, or of a phone's own line, is open"; weekday 1.1.1 ->
  1.2.0 with ", 1.2.0 #323: a quote copy on an unfolded form of a party's number keeps it from
  passing"; time 1.5.0 -> 1.6.0 with "; 1.6.0 #323: the same copy, or a call on such a form that may
  be the claim's call, keeps it from failing";
  count 1.5.1 -> 1.6.0 with "; 1.6.0 #323: rows that may hold a party's number in an unfolded
  form hold an exactly or at-most count open"; caller 1.0.1 -> 1.1.0 with "; 1.1.0 #323: a
  call on an unfolded form of a party's number holds it open and is named"; alternatives
  1.1.0 -> 1.2.0, with "; 1.2.0 #323: parties fold one North American number written two
  ways, and a recipient that writes the sender's own number is no receiver" added after
  "#289" in its brackets. (3) In the
  "6. Checks" row, before the last sentence, add: "One North American number written two ways
  ("+1 X", "1X", "X") on SMS, call apps, Native Messages or the call log is one party's when
  both are written with +1 or every source holding the bare spelling records a North American
  zone; nothing in the case is changed and the check's line names each spelling. Rows that
  may hold a party's number in a form not folded hold absences, exact and at-most counts, the
  caller, time (a quote or a call's length) and weekday checks open; a phone's own line and
  its other spellings never fold, so they are held the same way; and a recipient that writes the sender's own number is no receiver (#323)."
