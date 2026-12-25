## 2026-12-24: A record's own words never block the report or a page (#380)
- Changed: Mabillon refuses to print a page on which it says guilty, innocent, leader or deleted
  itself. A record may hold those words: Telegram names a closed account "Deleted Account", a file
  is called "deleted.zip", an examiner is called Leader. A line of Mabillon's that named such a
  record was refused too, so a real case could lose its report or a claim page, and an examiner
  named Leader could not open the app.
  - A name that holds one of the words no longer stands in a sentence of Mabillon's
    (`core/report/record_names.py`). The sentence says "sent by telegram 5551234 ([account name
    1])", and the names are listed under that claim in the report, and at the end of the page on
    screen, each as a cited value with its record: [account name 1]: "Deleted Account" (account
    name, telegram 5551234). The label says what the name is, and one name has one label throughout
    a report or a page. Table cells and rows keep the name, as a cited or typed span, and so does
    the examiner's line at the top of the report.
  - This happens before the word check, and the check knows no names: only cited and typed spans
    are left out of it, as before. So a name can take one of the words out of a sentence, and none
    can let the word through. A name of ordinary words or of the word alone ("the leader",
    "Leader") is replaced only next to the words Mabillon prints beside a name: an app or a number,
    or one fixed line. The examiner's name after "Accepted by", "Confirmed by" and the like is
    marked as a name where the line is written, and prints as typed. A name that could not be
    ordinary words ("Team Leader", "Deleted Account") is replaced wherever it stands. Double quotes
    inside a name do not count for that: 'the "leader"' is ordinary words.
  - A test reads every string in `core`, `ui`, `cli` and `account`: none that Mabillon prints in a
    sentence holds one of the words, so a sentence can hold one only through a name or a quote.
  - A quote in a check's line ("the whole message reads '...'") becomes a cited span when a message,
    a translation, a paragraph or a claim holds it word for word, and a record's id likewise.
  - The check now reads a tooltip, a label and a placeholder in a tag, and nothing else there.
  - The AI reviewer's reason is a model's text, so it is checked by itself, as a stance rationale
    is. One that uses such a word is not shown: a notice names the word.
  - If one claim's section still held such a word, the report names that claim at its top and in its
    place as not shown, says it is a fault in Mabillon, and is written with everything else. Before,
    there was no report at all. The command line says so and ends with an error, also for a bundle
    it exported; `make eval` and the validation run still stop on it.
  - A bundle that leaves records out carries, in `withheld.jsonl`, the names of left-out records its
    report has to list, so it renders the same report on its own (`docs/bundle.md`). A
    left-out name and left-out quoted words that say the same are two items in it. The check takes
    only the kinds of name an export writes, and the report prints a kind as text, never as markup.
    Report 0.48.0.
- Where: PR #380
- Verified: `tests/test_record_words.py`, on synthetic case01. The four words in 36 text fields, and
  six names in every name field and as the examiner's: no page and no bundle refused, no claim left
  out, and none of the words outside a cited or typed span. The 26 lines that the reviews of the PR
  and of #388 got printed or named: each is refused, or says the label. A name of every field can be listed
  with its records, and every page that prints an event's name opens. One of the words planted between two of
  Mabillon's own in every stored check line, search line and link note, while every one of those
  fields holds it too: all refused. Outside the suite: 145 runs with a name in one field at a time
  (case01 and case05) and 80 cases of random awkward names (case01, case03, case05, case06; the
  overseer's probe), none refused after the last fix then. Both were run before a3956219 (#388), which
  can refuse more lines that hold an ordinary name with double quotes in it. For case01 and case05, whose names hold none of
  the words, the report, both bundles and every page crawled are the same bytes as main's but for
  the version, times and hashes.
- Open: names and quotes are found by the words around them, not marked where a line is written. So
  two kinds of sentence would print if a line of Mabillon's ever said them, and none does today.
  First, one of the words in quotation marks beside words Mabillon uses with a quote (`reads "..."`,
  `"..." (UTC)`), when any message, translation, paragraph or claim of the case holds the quoted
  words: it prints as a cited value. Second, a sentence that holds a name such as "Team Leader" by
  chance: it prints with "[contact name 1]" there, which can change what it says. Marking both where
  each line is written is planned for later, with labels a stored text cannot imitate. A name listed for a record the bundle leaves out cannot be compared with that record.
- Affects: capabilities (the report, the pages and the bundles open for cases they refused) and the
  bundle's `withheld.jsonl`. No verdict, check, quote or time changes.
- Status doc: pending: in the report's description, add "a name that holds a word Mabillon never
  prints is listed under the claim as a record's value and never stands in one of Mabillon's
  sentences; if one of Mabillon's own lines ever held such a word, that claim is named as not shown
  and the rest is written (report 0.48.0)."
