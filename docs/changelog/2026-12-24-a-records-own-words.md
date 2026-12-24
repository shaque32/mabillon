## 2026-12-24: A record's own words never block the report or a page
- Changed: Mabillon refuses to print a page on which it says guilty, innocent, leader or deleted
  itself. The check also counted those words when a line of Mabillon's named a record without
  marking it as quoted, so a real case could lose its report or a claim page: a partly quoted
  message that says "deleted", an account named "Deleted Account" (as Telegram names a closed one), a
  file, a phone, a thread or a contact. An examiner named Leader could not open the app, and a case
  named "Team Leader" blocked the list of cases.
  - A page that holds one of the words is now checked against the case
    (`core/audit/record_words.py`). The word is the record's only when it stands inside a value the
    case stores, printed as stored: in quotation marks, or as the whole of a name, number, file name
    or printed time that says more than the word itself. The examiner's name, the cases' names and
    what the last form typed count the same way. Anything else is Mabillon's word and is refused.
  - A name of an account, a contact, a person, a thread or a phone that holds one of the words is
    printed in quotation marks (`core/report/own_names.py`): sent by telegram 5551234 ("Deleted
    Account"). So nobody reads it as Mabillon saying that something was deleted. A record's own
    exported line, such as a cited contact or call, is printed word for word, as before.
  - If one claim's section still held such a word, the report names that claim as not shown, says it
    is a fault in Mabillon, and is written with everything else. Before, there was no report at all.
    Report 0.46.0.
- Where: branch, not merged
- Verified: `tests/test_record_words.py` plants the four words in 36 text fields of synthetic case01,
  audits it, and opens the report, both bundles' reports and every claim page: none refused. One field
  at a time, outside the suite, on case01 in three ways and on case03 to case06 in one: none refused.
  Planted between two of Mabillon's own words in every stored check line, search line and link note,
  while every one of those fields holds the word too: all refused. With every named account of case01
  called "Deleted Account", no claim page and no part of the report prints it bare outside a
  record's own line. `make eval` is unchanged.
- Open: a word of Mabillon's own inside quotation marks counts as the record's if a record holds those
  quoted words. A bundle that leaves records out is still refused as a whole, not claim by claim. A
  file name that is only the word and an ending ("deleted.zip") counts as a name.
- Affects: capabilities (the report, the claim pages and the bundles open for cases they refused). No
  verdict, check, quote or time changes. A page that opened before changes only where it prints such
  a name, and the activity page marks the examiners' names as typed by a person.
- Status doc: pending: in the report's description, add "a record's or a person's own words never
  block the report; if one of Mabillon's own lines ever held a word it never prints, that claim is
  named as not shown and the rest is written (report 0.46.0)."
