## 2026-12-24: A record's own words never block the report or a page (#380)
- Changed: Mabillon refuses to print a page on which it says guilty, innocent, leader or deleted
  itself. The check also counted those words when a line of Mabillon's named a record without
  marking it as quoted, so a real case could lose its report or a claim page: a partly quoted
  message that says "deleted", an account named "Deleted Account" (as Telegram names a closed one), a
  file, a phone, a thread or a contact. An examiner named Leader could not open the app, and a case
  named "Team Leader" blocked the list of cases.
  - A page that holds one of the words is now checked against the case
    (`core/audit/record_words.py`). The word is the record's only when it stands inside a value the
    case stores, printed as stored: words of a message, a translation, a paragraph or a claim in
    quotation marks; or a whole name, number, file name or printed time that says more than the word
    itself. A name of ordinary words or of the word alone ("the leader", "Leader", a file called
    "not guilty") counts only in the fixed places where Mabillon prints such a name: beside its app
    or number, or in the words of one fixed line ("Contacts named ... on"). Quotation marks around
    a name prove nothing. The examiner's and the cases' names count the same way, and stand alone
    only as a typed or cited span. The answer to a form may repeat the names it was given
    ("Added Leader.") and quote its text; nothing else on a page may. Anything else is
    Mabillon's word and is refused.
  - A name of an account, a contact, a person, a thread or a phone that holds one of the words is
    printed in quotation marks (`core/report/own_names.py`): sent by telegram 5551234 ("Deleted
    Account"). So nobody reads it as Mabillon saying that something was deleted. The same in the line
    Mabillon writes for a cited call, and for any stored value of ordinary words. The words of a
    message are never changed. The marks go only where the check already takes the words for the
    record's (beside an app or a number, or another place where a page prints a name), so they
    never let a word through, and every page, the whole report and a bundle's report are checked
    before any marks are added: with a contact named "the leader", a line of Mabillon's that says
    "he is the leader of it" is still refused.
  - The AI reviewer's reason is a model's text, so it is checked by itself, as a stance rationale
    is. One that uses such a word is not shown, also when a record holds the word or the model put
    it in quotation marks: a notice names the word.
  - If one claim's section still held such a word, the report names that claim at its top and in its
    place as not shown, says it is a fault in Mabillon, and is written with everything else. Before,
    there was no report at all. The command line says so and ends with an error, also for a bundle
    it exported; `make eval` and the validation run still stop on it. Report 0.46.0.
- Where: PR #380
- Verified: `tests/test_record_words.py` plants the four words in 36 text fields of synthetic case01,
  audits it, and opens the report, both bundles' reports and every claim page: none refused. One field
  at a time, outside the suite, on case01 in three ways and on case03 to case06 in one: none refused.
  Planted between two of Mabillon's own words in every stored check line, search line and link note,
  while every one of those fields holds the word too: all refused. With every named account of case01
  called "Deleted Account", no claim page and no part of the report prints it bare outside a
  contact's own line. A line of Mabillon's that says the four words, planted in every check and
  every assumption of case01 while records hold the same words, reaches no report, page or bundle.
  With "the leader" in each of 29 name fields at a time, on case01, case04 and case05, no page is
  refused; the same line of Mabillon's with a contact, an account, a thread or an examiner of that
  name, in quotation marks or split by a tag, is left out of the report, the bundle and the page.
  The overseer's probe (22 awkward names and 12 texts on case01, case04 and case06, two seeds each):
  no claim left out, 1 of 456 pages refused: a request letter for a phone labelled "<leader>" (a
  follow-up PR fixes the letter). `make eval` is unchanged.
- Open: a word of Mabillon's own inside quotation marks counts as the record's if a message, a
  translation, a paragraph or a claim holds those quoted words. A row whose place in its file is
  itself ordinary words with one of the four in it refuses the page (importers write a sheet and a
  row there). A contact's own line ("name: number") prints the name as the record's text has it.
  One message that holds the words of such a name (a chat app's own notice is enough) turns the marks
  off wherever a cited span is only the name, since that may be a quote; a call's line keeps them. A
  bundle that leaves records out is still refused as a whole, not claim by claim. A file name that is
  only the word and an ending ("deleted.zip") counts as a name.
- Affects: capabilities (the report, the claim pages and the bundles open for cases they refused). No
  verdict, check, quote or time changes. A page that opened before changes only where it prints such
  a name, and the pages that name the examiner (every page's top line, the audit log, the activity page and
  the report's activity part) and the list of cases mark those names as typed by a person.
- Status doc: pending: in the report's description, add "a record's or a person's own words never
  block the report; if one of Mabillon's own lines ever held a word it never prints, that claim is
  named as not shown and the rest is written (report 0.46.0)."
