## 2026-12-20: App look "Case file", part 2: claim page, Claims list, Set up and run (#350)
- Changed: the three main screens take the approved "Case file" layouts. Same data, same forms
  (action URLs, field names, values), same stored values; nothing under `core/` or `eval/`
  changed; still no script and no image request (the CSP is unchanged). `ui/app.py` passes two
  new query values to the pages, `item` (claim page) and `open` (Set up), and the upload
  redirects go to the open Files step; nothing else in it changed.
  - Claim page (`claim_page` and helpers in `ui/pages.py`, `ui/css/claim.py`): two columns.
    Left, the argument: a top row (All claims; Previous, "C16 of 23", Next, in `claim_states`
    order; "Next needing you: <claim>"), the claim's place and kind, the claim as a serif
    headline, the verdict card (stamp, what is needed, an absence claim's "Searched"/"Found"
    and coverage in view, the untested-export-format limit as a chip that opens every notice in
    full), then "What has to be true", one row per assumption with its full wording, state,
    kind, and how many items wait or are decided. A part the records cover ("Records found
    (derived)") has a plain list mark and is no longer green; the tick and green are only for a
    part at the confirmed tier. Right, the evidence viewer: one open item at a time, picked by
    radio inputs and CSS (every item and form is in the page), the record among its neighbours
    as bubbles with sender, direction and full time, its tier, file, sheet and row, then the
    review bar ("Judged for" and the part's wording, one instruction line, Reason, Accept,
    Dismiss, Next item). AI-reviewed and counsel-reviewed items keep their own chip and tier,
    never the confirmed look. Under the columns: "Already decided" (one card per record, one
    row per part with stance, tier and who decided) and "More about this claim" (confirm or
    override, paragraph as printed, selection audit, other explanations, irrelevant records,
    rules' working, flags, technical details, edit). The side ledger of every claim is gone.
    #344's no-script navigation is kept in the new markup: the top row's arrows carry
    `rel='prev'` and `rel='next'` (the separate bar at the end of the column is gone), and the
    evidence page's link back is `/claim?id=..&item=<id>#<id>`, which opens that item in the
    viewer (or lands on its row under "Already decided").
  - Claims list (`claims_queue`, `ui/css/claims.py`): "<N> claims" and the serif headline;
    Find a claim (#344) is first among the header's actions, one box with a magnifier and its
    button; a verdict bar with one segment per claim (Contradicted, Unproven, Supported, Not
    audited) and a legend of counts with how each splits, replacing the count tiles; every
    claim that waits on the expert as a card (verdict, short chips for what waits, Review; the
    full sentences in its "What to do" fold); then each verdict's claims as a card of rows.
    Each claim is listed once (a waiting claim is a card only, and its verdict's heading says
    it is above). Supported is a fold whose heading keeps its count and basis split. Three
    labels show as a pill word plus words beside it (`SHORT_LABEL`); a Contradicted row says
    what it rests on ("records check failed", "expert-accepted records", `_basis`). Only an
    earned Supported is green, in the bar too (`_vcls`). A Find keeps only matching claims,
    replaces the bar with the "N of M claims have" line, opens Supported, counts only the cards
    it shows under Needs you, and leaves the headline counting every claim.
  - Set up and run (`setup_page`, `ui/css/setup.py`): a headline that says what waits and a
    rail of the five steps. A done step is one row (name, one fact, limit chips: "Limit:
    untested export format", "Cannot show absence", "Import needs review", "Stipulated, not a
    finding") that opens in place; the step that needs the examiner is the one raised card with
    the page's one solid button; Run is a dashed panel until its turn. Files are a list, the
    claims and devices tables stack. The model step's two choices are cards (same `mode`
    radios) with the key form and local model check under each. The model step is never a
    closed row: the cloud consent box and the box about sexual material involving a minor stay
    whole and in view in every state, also after the choice is saved (outside its turn it is a
    quiet open card). A form inside a row comes back to it (`/setup?open=<step>`). "Case file"
    under the rail holds your name, encryption and backup as rows; beside the rail, "This case"
    and the last audit with one mark per claim.
  - Shared: one new color token, `--neutral` (#B4AEA3), only ever the fill of a neutral mark
    (Unproven segments in the Claims bar and in Set up's audit card), never text or a fill
    behind text; `tests/test_design_system.py` holds it to those two marks. `ui/icons.py` gains
    `code` and `search`. `ui/theme.py` is otherwise unchanged.
  - Review fixes: the confirmed tick (and the Supported group's tick) only for a current
    expert confirmation; a confirmation made before a later change is counted apart as "not
    current"; changing a decided item comes back to that item; "Accept all" comes back to the
    claim; an upload comes back to the open Files step (`/setup?open=files#files`, `ui/app.py`).
- Where: branch claude/project-thread-btye3y (PR #350)
- Verified: 2026-12-20, cloud container (Linux, Python 3.12). `ruff check .` and
  `ruff format --check .` pass. Whole suite without `tests/test_encryption.py`: 7,130 passed, 17 skipped, 1 expected failure, 28 failed (with part 3 and the review fixes below).
  The 28 failures are the container's (22 need `sqlcipher3`; 6 `Asia/Calcutta` zone tests in
  `test_zone_same_clock.py`, `test_leapp.py`, `test_validation_run.py`), not rerun on main
  here. Tests that pinned old markup were moved to the new markup with their safety checks
  kept (tiers, verdict words, earned green, notices in view, consent text, absence coverage);
  `tests/test_no_js_navigation.py` keeps every #344 intent on the new markup. New tests cover
  the top row, the `item` parameter, the tick only at the confirmed tier, AI and counsel chips
  never looking confirmed, the Claims bar and cards (`tests/test_claims_list.py`), a Find never
  leaving a match in a shut fold, the rail's states, the two consent boxes outside every fold
  in every state of the choice, and the `--neutral` token's two uses. Looked at in headless
  Chromium on the scripted demo (synthetic case01, no model, no network): every page at 1440
  and 390 px, Claims with a Find, claim C16 at 1366x768 (Accept in view without scrolling,
  button bottom at 744 of 768), Set up with the choice open and with the model step done; no
  page scrolls sideways. `make eval` not run (nothing under `core/` or `eval/` changed), so no
  eval numbers are reported. Safari and the Mac window's WebKit: unverified.
- Open: Safari/WebKit unverified for `:has()`, CSS subgrid (Needs you cards; without it each
  card keeps its own height) and the `form` attribute on the choice's fields. Wording not yet
  through the lawyer review: the review bar's instruction line ("Accept if this record
  supports the part above; Dismiss if it does not."), the Claims chips beyond the mockup's ("2
  to confirm", "Waits on a re-run", "Check who used the phone" and others; the full sentences
  are in the fold beside them) and "records check failed" / "expert-accepted records". The
  picked item's highlight is paired by generated `:has()` rules for up to 12 parts and 16 open
  items; past that only the highlight is missing. After Accept or Dismiss the page returns to
  the item's row under "Already decided", not the next open item. With a done model step the
  Set up page is longer than the mockup's, since the choice and its two boxes stay open. A
  running job and an encrypted case on Set up were not seen live (held by tests). The Files
  row does not open by itself after an import. `--neutral` on the canvas is about 2:1, below
  the 3:1 asked of a graphic that carries meaning alone; the legend under the bar says the
  same counts in words. The claim's type is no longer on the Claims list. `/run` keeps its
  layout.
- Affects: none (layout and wording of three screens; no capability, model, verdict path,
  privacy, network or performance change, and no new customer-facing claim)
- Status doc: pending: section 8 "Implemented features", item 3 (Expert review screen).
  (1) Replace "The claims queue (`/claims`, #108) opens with how many claims need the expert
  and one count per group (#206), then groups the claims (Needs you, Contradicted, Unproven,
  Supported, and Not audited when there are any), with each unproven claim's gap topics on one
  plain line (#206, #222;" with "The claims queue (`/claims`, #108, laid out by #350) opens with
  how many claims need the expert, then a verdict bar with one segment per claim and a count
  per verdict under it (#206, #350); Find a claim (`?q=`) narrows the list to claims whose name,
  id, place or wording holds every typed word (#344); then the claims that need the expert as
  cards and the rest as rows under Contradicted, Unproven, Supported (folded while claims
  wait) and Not audited when there are any; each claim is listed once, and each unproven claim
  shows its gap topics beside its verdict (#206, #222;". This takes in #344's pending addition
  to the same sentence, so do not apply that one again. (2) Replace 'The claim page (#109)
  leads with a "What has to be true" checklist, one line per assumption, shows each evidence
  record among its neighbouring messages as a conversation, and folds the rules' assumption
  and check tables under "Show the rules' working".' with 'The claim page (#109, laid out as
  two columns by #350) puts the claim, its verdict and a "What has to be true" checklist, one
  row per assumption, beside an evidence viewer that shows one open item at a time among its
  neighbouring messages as a conversation, with the decision form under it; decided items are
  rows under "Already decided", and the rules' assumption and check tables fold under "Rules'
  working". The page no longer lists every claim at its side: a top row steps to the previous,
  next and next-needing-you claim (#344, #350).' (3) After that sentence add "Set up and run
  (#350) is a rail of five steps (files, claims, who used each phone, the model, run): a done
  step is one row with its limits as chips, and the choice of where the case's AI runs, with
  its consent box and the box about sexual material involving a minor, is never folded." (4)
  In the merged-PR list at the end of section 8, add "app look Case file, part 2: claim page,
  Claims list, Set up and run (#350)".
