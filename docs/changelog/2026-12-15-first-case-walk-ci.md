## 2026-12-15: CI walks a first-time examiner's first case in a browser (#295)
- Changed: Pre-pilot validation (install and examiner use). A new workflow,
  `.github/workflows/first-case.yml`, runs on every pull request, every push to main and weekly,
  on Ubuntu and Windows. It starts the product's own screen on an empty cases folder through
  `eval/first_case_standin.py`, where only the model's answers are scripted from the signed
  case01 key (claims, assumption sheet and the demo's evidence labels; no model loads and no
  request leaves the runner). `packaging/first_case_ui.py` then walks docs/PILOT_ONBOARDING.md
  section 4 in headless Chromium the way an examiner clicks: name; a new encrypted case, whose
  recovery key is shown once and then hidden; the affidavit PDF and two phone reports imported;
  Fast chosen with its attestation, a mistyped key refused with a plain message, then a key
  saved and never shown back; 20 claims proposed and accepted; both phone users stipulated; the
  audit started, which loses the cloud model once after 60 labels, says no claim was labeled by
  another model, and is resumed to the end; one claim's evidence accepted, verdicts re-run and
  the verdict confirmed; the report saved and checked for the three files' SHA-256, the case,
  the examiner, a rule version number and the confirmed verdict; then the case locked, a wrong
  passphrase refused, and the case opened with the passphrase and again with the recovery key,
  with the confirmed verdict still there. Any page error, console error, failed request or HTTP
  error fails it. Each step's time, clicks and page loads go to the run's summary, with a
  screenshot per step and the saved report as an artifact. The same walk also runs on the
  installed copy, served by the installed app's own Python, packages and files: in the Windows
  installer's fresh-runner smoke test (`windows-installer.yml`) and in the Mac clean install
  (`clean-install.yml`). A new `reinstall` job in `windows-installer.yml` installs the last good
  build of main on a fresh runner, has it build a case and remember an examiner's name, then runs
  this build's Setup over it: every file under ~/Mabillon and ~/.mabillon must be byte for byte
  the same (Setup's own model.json aside), the new copy must read the old case with the same
  counts and an intact audit log, and uninstalling must keep the case.
  `docs/validation/first-case-test.md` is the human version: task cards,
  observer rules (what counts as a rescue), pass bars for an outside install and for a
  first-time examiner finishing the synthetic case alone, and a results sheet;
  `python -m eval.first_case_standin --inputs DIR --inputs-only` builds its synthetic pack.
  No product code changes.
- Where: PR #295
- Verified: the walk passed all 10 steps locally (Linux container, Chromium 1243, 2026-12-15,
  main `5d9e6bf` plus this branch): 37 clicks, about 15 s with the stand-in. New
  `tests/test_first_case_standin.py` (3 tests) keeps the stand-in's scripted claims, assumptions
  and labels matched to the signed key. GitHub CI on 2026-12-15, PR head `0a700c6`: the walk
  passed all 10 steps (37 clicks) on all four runs, a source checkout on ubuntu-24.04 and on
  windows-latest, the installed copy on a fresh Windows runner (windows-installer smoke-test)
  and the installed copy on a fresh macos-15 runner (clean-install). Each took 14 to 24 s of
  walking with the stand-in; these times are not an examiner's. `make check` passed on Ubuntu
  and Windows: case01 model-free 1.00, 0 false supported; unreviewed 0.70; hostile PASS; case02
  0.90, 0 false supported (same as main). The `reinstall` job passed at PR head `c553dc0`, over
  main `5d9e6bf`'s installer: 11 examiner files unchanged, the old case read by the new copy with
  the same counts (23 claims, 46 verdicts, 158 audit log rows) and an intact audit log, and the
  case kept after uninstall. It skips with a warning when no main installer from the last 30
  days is left.
- Open: the stand-in makes this a test of the examiner's path, not of accuracy. Chromium only:
  not the Windows app window (WebView2) or Safari. A key with
  no credit, a full disk and stop-then-resume by the Stop button are not walked here (the last is
  covered by `tests/test_start_case.py`). Click counts are a baseline for the human first-case
  test, not a usability measure.
- Affects: none (CI only; no capability, privacy, performance or customer-facing change)
- Status doc: pending: section 10, after the CI paragraph's first sentence, add "A first-case
  workflow (`first-case`, Ubuntu and Windows) walks an examiner's first case in headless
  Chromium against the real screen with scripted model answers, from a new encrypted case to the
  saved report and unlocking with the recovery key, from a source checkout and from the installed
  copy on Windows and Mac (#295)."
