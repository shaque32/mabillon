## 2026-12-16: A party's number in another spelling holds a check open; never read as one
- Changed: how the checks read a party's phone number written another way, in
  core/audit/checks/_common.py and the six checks that read it. The PR reads no two spellings
  as one party's: it leaves a check open where they may be. (Until 8262f6d it also folded one
  North American number written two ways into one party, `_fold_numbers`; the validation
  overseer dropped that for the v6 freeze on 2026-12-21, after the fold had brought six of
  nine review rounds and a hold-only replay lost no decided claim. It comes back after v6 as
  its own PR, post-v6 list in baker/plans/v5-accuracy.md.)
  - **Other spellings hold open.** Absence and "at most"/"exactly" counts do not pass over
    rows that may hold a party's number in another spelling or form, and say so
    (`other_forms`, `other_form_rows`). That includes "+1 X", "1X" and "X" of one number on
    any phone and any app, and any identifier whose digits hold the number's ten digits as a
    run or end in its last seven: "tel:+1...", "sip:+1...@carrier", "+1...;ext=4",
    "919/555/0102", "+44 ...", the number on a chat app or in a WhatsApp id. The hold reads
    digit runs both ways with no list of separators (`_party_numbers`; validation overseer on
    f26c12b), so a party whose own linked account writes the number in such a form still
    holds rows on the plain spelling. A party account of seven digits or more that gives no
    number holds every such account (runtime guard). Rows the check already reads as between
    the two are not held again. Such rows are read on the claim's channels as the parties'
    own rows are (`channel_ok` or `channel_maybe`; overseer grid on ecb575b).
  - **Every check holds them.** The caller check keeps its pass and fail open on a call on
    another spelling and names it (Grok review on ff75ce0). A quote copy on such an account
    keeps the time check from failing and the weekday check from passing (`form_accounts`).
    The call-length fail (policy P1) holds on a call on another spelling of the claimed
    length, or not connected (Claude duet review on 26a95cb). The sender check reads a copy
    from such an account as unknown unless a confirmed fact ties it to someone else. A
    phone's own line written another way is held the same way (Claude duet review on
    e4cd532), so a copy from it never counts as the owner's act.
  - **Exact accounts read as on main.** A party is its stipulated phones' lines and its
    linked accounts, by exact key, as on main; no other account ever joins it. An account
    that holds no record changes no outcome (overseer invariant, test and probe). A recipient
    that may be the sender's line in another spelling is set aside; the sender and the other
    recipients read as on main (Claude duet on 60b09be, finding 2; overseer on 43fa6ee).
  - **A number abroad is read by its national number** (`_party_numbers`, so both the hold
    and `may_be_same_line`). A number with another country's code than 1 (ten digits or more
    after "+", "00" or "011"; more than ten written alone, a WhatsApp id too) gives only its
    last ten digits and last seven: a run across the country code is no number, so neighbours such as
    "+447700900100" and "+447700900101" are two lines, while "+447700900101",
    "07700900101" and "00447700900101" still hold each other; a "1" and more than ten digits
    written alone is read the same way. Digits alone, seven to ten of them, give their last
    seven as the local number, not every run ("83454182" and "83454181"). "Written alone"
    allows spaces, dots, dashes and one group in parentheses before the last digits
    ("8345 4182", "+43 1 234567", "(030) 1234567"), so "01 234567" holds "+43 1 234567" and a
    call from "+861012345678" to "010 1234 5678" names one line twice. A North American number
    in its groups with more after it ("919 555 0102 4", "011 1 919-555-0102 7" behind a
    prefix) and two numbers in one field are read by every ten-digit run. To tell whether two
    accounts may be one line, a number also gives every run of whole digit groups that makes
    exactly ten digits, and the last ten of every run of eleven to fifteen that starts where the
    number does and has three digits at most after it (`_whole_group_numbers`), so an extension
    in its own group leaves the line
    readable, abroad too when the national number has ten digits or more, its trunk "0"
    counted ("+44 7700 900300 2", "07700 900300 2", "+49 151 23456700 2", "+447700900300 2").
    The number starts at the first group after the country code's, and at that group too when it
    holds more than the code. The first
    group after a prefix joins no later group for the exact runs; an exact run starting with the
    trunk "0" counts only after Italy's code, whose numbers keep it ("+39 06 1234 5678 2"), or with no
    prefix and at most one digit after it, since "0151 23 45 67 89" goes on. Claude duets on eddd24f and a56885a; validation overseer's neighbour probe.
  - **A row that names one line twice never decides** (`_sides`). A row whose only sides may
    be one line written two ways (`may_be_same_line`: different accounts sharing a ten-digit
    number, read by digit runs both ways as the hold reads them, not tied to different people
    by a confirmed fact) lost a side in the import, and who was on it is not known. It reads
    with no side at all, so no one-party path (`owners_calls`, `owners_messages`) claims it
    for the phone's owner; it is `incomplete`, so absence and count hold it open; the time
    check cannot fail on it (a call of the claimed length, or not logged as connected, that
    names one line twice where a spelling may be a party's line, or with one party the
    phone's own, holds the call-length check and is named, and #304's untied-number guard
    reads its accounts: Claude duet on 43fa6ee); the caller check holds and names it; and its
    accounts stay on the
    row (`Row.same_line`), where `other_form_rows` still finds them (validation overseer on
    60b09be: read with one side blank, a call on the owner's phone, from Y to a spelling of
    Y's own number was claimed for the owner, and counts, absence, caller and a call's length
    decided over it). Two shapes found it: a UFDR import stored an
    incoming SMS with its sender, written without "+1", as the recipient (import check
    2026-12-16, F1; a12 11 messages, a13 1); and a call between the phone's own line and
    another spelling of it read as a complete call with no party on it, so a caller, an
    "exactly 1" and an absence on calls decided over it, on main too (Claude duet review on
    8262f6d). A
    recipient a confirmed fact ties to a different person is another line and stays (Claude
    duet review on 96c4722), and so does a recipient on the sender's own key (a note to self),
    as on main. Finding F2 changes no check outcome and is not guarded. A source test fails on
    any comparison of `number_of` values in core/ outside `may_be_same_line`.
  - **Other explanations read the same rows.** "Other explanations" and the challenge step
    (`core/hypotheses/explain.py`) read rows through `messages_for_accounts`, so the receiver
    rule reaches them. Their version goes 1.1.0 to 1.2.0, so a bundle exported before this
    change gets a NOTE on its re-run searches, not a FAIL (`core/bundle/verify.py`; Claude
    duet review on 923d83e).
  - Check versions (on main after #304): absence 1.2.1 to 1.3.0, caller 1.0.1 to 1.1.0, count
    1.5.1 to 1.6.0, sender 1.3.0 to 1.4.0, time 1.5.0 to 1.6.0, weekday 1.1.1 to 1.2.0. The
    hold stands beside #308's sideless-call hold in absence and count, and the time check
    reads other spellings over the rows before its party filter (#307), beside #304's
    untied-number and not-connected holds.
- Where: PR #323 (branch claude/project-thread-x8ap0v; re-synced on main after #304; on the v6
  freeze list)
- Verified: new check tests, a 663-claim replay and make eval, as follows.
  - Round 8262f6d, fold dropped (validation overseer ruling, 2026-12-21): every test that
    expected a fold now expects the hold (a spelling of "+1 X" on any phone, zone or none, is
    INCONCLUSIVE in absence, at most, at least, time; never FAIL or PASS as the party's); a
    party's keys are its exact keys only. The grid, two-phone and recordless-account tests
    stand. Overseer probes with HOLD_ONLY=1: probe_metamorphic HELD 0 of 10,188, TWO 0 of
    660, MIRROR 0 of 4,248, BRIDGE 0 of 3,360, OWN the same 26 cells as main; receiver_guard,
    linked_forms, forms_x_length and the untied grid 0; the fold_country, number_forms and
    merged_holds lines that expected a fold read held (inconclusive), none PASS or FAIL.
    Replay: 0 moves against main and against 8262f6d, 0 false, X6 0. Same round, the duet's
    8262f6d finding: a grid of a call between the phone's line and its spelling (either
    order) x direction (outgoing, incoming, missed, unknown) x owner tie (stipulation; link)
    x own line stored "+1" or bare, over caller, absence and counts on calls (plain, called_by
    owner or Y; at least 1, exactly 1, at most 0) and a call's length: every cell
    INCONCLUSIVE; the repro beside a real call holds caller and exactly 1; a call to Y alone
    keeps main's result. 34 of the 35 tests fail without it. Then, per the overseer's ruling
    on a24ab57, the same-line match reads ten-digit runs both ways (tel:, ;ext=4, p4, a
    WhatsApp id and "+44" too) and a spelled side reads as blank: the grid now asks each cell
    to equal the same row with that side blank (every cell INCONCLUSIVE but "Y placed no
    call" when the phone's line placed it, as main reads a call its line placed); the
    overseer's invariant as a test (messages and calls, both orders, every direction, eight
    ten-digit spellings, alone or beside a record with Y: same outcome as the blank side in
    every check; all 28 fail on a24ab57); the seven-digit form pinned as the named limit.
    probe_metamorphic HOLD_ONLY=1: SELF 746 of 15,642, all on the seven-digit form (named
    limit; a24ab57: 4,476 on six forms), HELD 0 of 10,188, MIRROR 0, BRIDGE 0, TWO 0, OWN
    the same 26; the exact-account dump equals main in all 27,456 cells; older probes as on
    the hold-only run, untied grid 0. Replay 0 moves against main and a24ab57, 0 false, X6 0.
    Then the overseer's TWICE family on 60b09be (1,184 of 118,272 cells decided, all calls
    from Y's exact account to a spelling of Y's number) replaced that invariant: the test now
    asks, for the owner's line and Y's, messages and calls, both orders, every direction,
    eight ten-digit spellings, alone or beside a record with Y, that (1) no check gives a PASS
    or FAIL the case without the row does not give, and (2) where the same row between the two
    parties would change a check, the row leaves it open; the duet grid is every cell
    INCONCLUSIVE again. 38 tests fail on 60b09be. probe_metamorphic HOLD_ONLY=1
    (metamorphic_run14_local_twice.txt): TWICE 0 decided and 0 not held of 118,272; SELF 0
    (seven-digit 746, named limit); HELD 0 of 10,188; MIRROR, BRIDGE, TWO 0; OWN the same 26;
    exact-account dump = main; older probes as on the hold-only run; replay 0 moves against
    main, 0 false, X6 0. Then the duet on 43fa6ee (call length decided on a doubled row
    with one party and the phone, and #304's untied guard blind to a doubled untied number)
    and the overseer's compare-to-main rule (cell by cell, main's outcome or inconclusive):
    the call-length check holds and names a doubled call that may be the claim's call, the
    untied guard reads its accounts from `same_line`, and a group row keeps its other
    recipients. 34 tests fail on 43fa6ee. compare_to_main.py with ALL dumps against main
    18aea6c: probe_metamorphic HOLD_ONLY=1 0 decided otherwise of 685,344 cells,
    probe_group_rows 0 of 118,800 (72 held, info), probe_doubled_rows (five lines) 0 of
    499,632; sweep lines as above (HELD, MIRROR, BRIDGE, TWO, SELF, TWICE, GROUP 0; OWN the
    same 26); exact-account dump = main; replay 0 moves against main, 0 false, X6 0. Then
    the duet on eddd24f (neighbouring numbers abroad shared a ten-digit run across the
    country code, so a row between them read as one line): `may_be_same_line` reads such a
    number by its last ten digits. tests/checks/test_own_number_receiver.py: UK and German
    neighbours, messages and calls, both directions, two parties and number plus phone, give
    main's outcomes (they pass on main and 33 fail on eddd24f); the hold still finds national
    and "00" spellings of a number abroad and no longer its neighbours. Overseer
    probe_neighbour_numbers + neighbour_split (152,064 cells, 14 named pairs and 80 generated):
    ordinary rows between two different lines held 0 and decided otherwise 0 (eddd24f: 3,252
    held); spelled-row block still held (1,440, info). Every pair there is digits only: the
    duet on a56885a found 2,079 held cells on neighbours written with spaces or dashes, and
    national spellings with spaces not held. The overseer's probes, rewritten with separators,
    now read: neighbours held 0 and decided otherwise 0 (225,280 cells); 14 countries'
    spellings not held 0 of 41,816, and 0 of 7,552 when the linked number has spaces;
    compare_to_main 0 decided otherwise on every probe; replay 0 moves, 0 false. Twelve more neighbour pairs
    (Vienna, Singapore, Berlin, Rome, Sydney, London; spaces, dashes, parentheses) now give
    main's outcomes; 15 tests fail on a56885a. That round lost holds a56885a had, and its entry
    said it had not: "011 1 919-555-0102 7" and eleven more spellings (a North American number
    behind an international prefix, then more) were read as numbers abroad, so probe_linked_forms
    part C passed 168 cells and 48 caller cells, and a row between a line and such a spelling of
    it decided (validation overseer and Claude duet on 8810dd9a). Now "1" and an area code in
    groups are a North American number behind any prefix, and the whole-group rule above reads
    the line. The duet's prompt asked for every ten-digit run that starts at a group; the run
    must also end at a group's end, because without that "447700900100" and "447700900101" share
    "4477009001" again. On the overseer's generated pairs (probe_written_fuzz.py) the prompt's
    wording pairs 777 of 10,262 plain neighbours abroad and 43 of 2,108 US ones, and with whole
    groups 53 and 0. tests/checks/test_number_forms.py: 21 such spellings, on the owner's line and
    on the other side's, messages and calls, both orders, every direction, decide nothing;
    tests/checks/test_own_number_receiver.py: 18 more neighbour pairs give main's outcomes. 47
    tests fail on 8810dd9a. Overseer probes on 4d148eae (its fix, which also
    sets "+9979226 688 1016" and "+9979226 688 1216" apart): compare_to_main 0 decided otherwise
    than main in 2,283,512 cells over five runs, exact-account dump = main; neighbours held 0 of
    225,280 cells; linked forms A, B, C 0; the older probes unchanged. Against a56885a the sweep,
    group and doubled rows are the same in every cell, the abroad run holds 474 cells more, and
    the only holds gone are the 256 between neighbours. Replay 0 moves against main, 0 false,
    X6 0. The duet on de4dc111 found an extension after a trunk-"0", an eleven-digit or an Italian
    number still unread ("07700 900300 2", "+49 151 23456700 2", "+39 06 1234 5678 2"), so a row
    between a line and such a spelling of it decided, as on main. The run from the number's
    start reads them. tests/checks/test_own_number_receiver.py: 17 lines and such spellings, on
    either side, messages and calls, both directions, decide nothing, and 6 more neighbour pairs
    give main's outcomes; 289 tests fail on de4dc111. On the overseer's generated pairs
    (probe_written_fuzz.py, 120,000) it finds 35,101 of 49,763 spellings of one line abroad
    (30,697 on de4dc111) and pairs 614 of 49,982 neighbours abroad (545), all holds. Every
    probe above gives the same cells as on de4dc111. Replay 0 moves, 0 false, X6 0. The rounds
    below tested the fold as it stood then.
  - tests/checks/test_number_forms.py (84 tests at first, 278 now). 11 fail without the change: each folding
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
  - tests/test_hypotheses.py: the day-boundary search reads no other spelling as the party
    (New York, Mexico City, bare or "+1": finds none, as on main); pins alternatives 1.2.0. tests/test_hypotheses.py and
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
- Open: what the hold costs, one named limit, and three more limits.
  - On the 663-claim replay the PR is 0 moves against main. V161 and V056 (gold
    contradicted) rested on the a14 owner's own number in two spellings, which a fold would
    read; the hold leaves them Unproven, as main does. What the PR does: it closes main's paths
    where a check decides over a row on another spelling of a party's number. A fold that
    restores them comes back after v6 as its own PR, tested first by the invariants in the
    overseer's probe_metamorphic.py (post-v6 list, baker/plans/v5-accuracy.md).
  - Named limit: a seven-digit spelling of a phone's own line ("5550101") beside the line is
    not read as the same line, so a call or message between them still reads as a row with
    another account and can decide (probe_metamorphic SELF, 746 cells). A seven-digit run also
    sits inside other numbers, so holding on it makes wrong FAILs (overseer trial on a24ab57:
    28 held cells failed). Pinned by a test; post-v6 list.
  - The hold is loose on purpose: on real phones it may hold a check open over a different
    number that shares a ten-digit run or the last seven digits.
  - Named limit, the seven-digit limit's twin: a row between a line abroad and a national
    spelling of it that shares fewer than ten digits with it reads as on main, so it can
    decide, as in Australia, France, Iceland and Singapore ("0412 345 678" for
    "+61412345678", "06 12 34 56 78" for "+33612345678", "771 2345" for "+3547712345",
    "01 234567" for "+431234567", "9123 4567" for "+6591234567"). Matching a line on fewer
    than ten digits makes wrong FAILs. The hold does find those spellings, by their last
    seven digits. Pinned by a test; post-v6 list.
  - Two neighbours abroad may hold a check when the first ten digits of a longer national
    number end at a group's end ("+49 2204 1234 56 7" and "+49 2204 1234 56 8"): nothing in the
    writing tells that last group from an extension. In the overseer's generated pairs, all in
    random groupings, 41 of 6,535 plain ones (31 on de4dc111). A short national number (nine digits
    or fewer) with an extension of its own is not read ("+61 412 345 678 2"), nor an extension of four digits
    or more after a longer number ("07700 900300 2345": those digits may be the number's own, as in
    "+20513493-044-9538"), nor one written with
    no prefix whose ten digits start with "0" before an extension of two digits or more
    ("06 1234 5678 23", which "0151 23 45 67 89" looks like), nor a number that starts with
    a trunk "011" and an area code ("011 98765-4321", Brazil), as that is North America's prefix.
  - A number abroad written with a slash ("030/1234567") is read by every run, so its
    neighbour may hold. So may the neighbour of a number abroad grouped like a North American
    number and an extension ("974 466 5056 232"). An identifier with words before the number ("Ex 447700900100") is
    still read by every run. A short national number abroad with an extension digit
    ("65 053 96 40;ext=4") is not matched to its line ("+61 650539640") when number and
    extension make ten digits; main has no hold there either. Post-v6.
  - A UFDR "unknown" app may also label a chat app with no Source. Its ten-digit identifiers
    are read as numbers by the receiver rule.
  - The importer-side cure is to store one account per number (ingestion thread).
- Affects: verdict paths (checks hold open where a party's number, or a phone's own line,
  appears in another spelling; no net replay change against main); "Other explanations" and
  the challenge searches read the receiver rule (alternatives 1.2.0); no capability, privacy
  or customer-claim change
- Status doc: pending: (1) In the header list of re-read versions, after "weekday 1.1.1",
  add "; absence 1.3.0, caller 1.1.0, count 1.6.0, sender 1.4.0, time 1.6.0 and weekday 1.2.0
  since #323, re-read at" the merge commit, and change "alternatives 1.1.0" to "alternatives
  1.1.0 (1.2.0 since #323, re-read at" the merge commit ")". (2) In "Other versions (main)":
  absence 1.2.1 -> 1.3.0 with "; 1.3.0 #323: rows that may hold a party's number in another
  spelling hold it open, and a row that may name one line twice never decides"; sender 1.3.0 -> 1.4.0 with ", 1.4.0 #323: a copy from another spelling
  of the party's number, or of a phone's own line, is open"; weekday 1.1.1 -> 1.2.0 with ",
  1.2.0 #323: a quote copy on another spelling of a party's number keeps it from passing";
  time 1.5.0 -> 1.6.0 with "; 1.6.0 #323: the same copy, or a call on such a spelling that
  may be the claim's call, keeps it from failing"; count 1.5.1 -> 1.6.0 with "; 1.6.0 #323:
  rows that may hold a party's number in another spelling hold an exactly or at-most count
  open"; caller 1.0.1 -> 1.1.0 with "; 1.1.0 #323: a call on another spelling of a party's
  number holds it open and is named"; alternatives 1.1.0 -> 1.2.0, with "; 1.2.0 #323: a
  row that may name one line twice reads with no side" added after
  "#289" in its brackets. (3) In the "6. Checks" row, before the last sentence, add: "Rows
  that may hold a party's number in another spelling or form ("+1 X", "1X", "X", "tel:",
  an extension, seven digits, a chat app) hold absences, exact and at-most counts, the
  caller, time (a quote, or a call's length, also with one party and the phone) and weekday
  checks open; no two spellings are
  read as one party's, a phone's own line written another way is held the same way, and a
  row that may name one line twice, in two spellings, never decides (#323)."
