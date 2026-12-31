## 2026-12-25: A name beside a blank app or number is never read into Mabillon's own sentence
- Changed: a name of ordinary words ("the leader") counts as a record's only where Mabillon prints
  names, such as after an account's app. An account with a blank app left only a space there, so the
  name matched in any sentence, and a line of Mabillon's that said "PETROV is the leader of it" was
  shown with "[account name 1]" instead of being refused. The same held for a blank number, a blank
  tool name or version, and a crafted bundle's list. `RecordNames._put`
  (`core/report/record_names.py`) now keeps such a name only for a place that holds a letter or a
  digit, or one Mabillon writes itself ("- <exhibit>: "); some exports print "-" for a blank field
  (overseer's probe). Found by the Claude duet after #388. No importer read so far stores a blank
  app: each writes "unknown".
- Where: main (#394, merged 2026-12-29)
- Verified: `tests/test_record_words.py`, on synthetic case01: three names, ten kinds of blank and
  seven pairs of fields, a bundle's list, and a report whose claim is left out. The new tests fail
  without the change.
- Open: an account with a blank app and such a name is refused, not labeled, in a line that prints
  the name after the blank.
- Affects: none of the known imports; it closes a gap in the check for the four words.
- Status doc: no change
