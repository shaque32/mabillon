## 2026-12-25: Enter in a reason box no longer records a decision (#386)
- Changed: pressing Enter in a form pressed the form's first button. In an evidence item's reason
  box that was Accept (or Confirm contradiction, or Accept these assumptions), so an examiner who
  typed a reason for a dismissal and pressed Enter recorded an acceptance. Every form that records
  something now opens with a button that takes the Enter and sends nothing (`NO_ENTER` in
  `ui/pages.py`, put there by `Page.form`): the page stays, what was typed stays, and only a click
  decides. Enter still sends five forms that record nothing about the evidence, each with one
  button: the reviewer's name, open a case, make a case, save the cloud key, the Timeline and Gaps
  settings. **Cases reviewed before this change can hold an acceptance nobody meant.** To find one,
  read each decided item's own line on its claim's page ("Accepted by <name>: <reason>") or the
  `evidence.decide` lines of the Audit log, and look for an acceptance whose reason argues against
  the item. "Change your decision" on that item corrects it; the log keeps both. Nothing is
  corrected automatically.
- Where: PR #386
- Verified: `tests/test_enter_key.py` walks the pages of an audited synthetic case and fails on any
  form where Enter would reach a button that records something; it fails without the change. The
  scripted demo in Chromium (2026-12-25, Linux), before and after: Enter in every kind of box of
  every kind of form on 60 pages. Before, "Not the same number" plus Enter was stored as accepted;
  after, nothing was stored, the text stayed, and a click on Dismiss stored a dismissal. After, no
  guarded form was sent from a text, password, date, choice or tick box, and every button clicked
  sent its own form with its own value (the import form's buttons were not clicked). A disabled
  first button was tried and dropped: Chrome passes over it when Enter is pressed on a choice, a
  tick box or a date. Twelve pages at two widths look the same as before, apart from the dates and
  ids of a newly made demo case.
- Open: Safari, Mabillon's own window on a Mac and Edge were not run. WebKit's source (Safari 16.6
  and later branches, read 2026-12-25) sends nothing for such a button outside a dialog;
  `packaging/safari_scroll.py` now presses Enter in two reason boxes on the Mac CI job, which only
  reports. The build tagged `validation-v6` keeps the old behavior.
- Affects: capabilities (how a decision is entered)
- Status doc: pending: in the section on the review screen, add "Enter in a text box never records
  a decision; the examiner clicks the button (since 2026-12-25). Cases reviewed before that can
  hold an acceptance entered by Enter."
