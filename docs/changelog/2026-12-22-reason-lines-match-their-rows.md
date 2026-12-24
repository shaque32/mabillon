## 2026-12-22: the lines that explain a held claim say only what their rows show (#372)
- Changed: wording only, in the check details a reader sees on the claim page and in the report. No
  verdict was wrong. The fidelity check found lines that said something the rows they cite do not
  show, some since #323 and some older. Now: (1) the line on another spelling of a number names only
  the numbers on the rows it cites, not every look-alike number on the phone; (2) only rows that
  store no account on a side are said to name no sender, receiver or other side, and rows held for
  another reason (another spelling, or one phone line that may be named twice) are listed with that
  reason; (3) time checks about calls say calls, not "messages with the words"; (4) an absence no
  longer says that a row between the two parties, held because it does not say its service, kind or
  caller, could not be tied to them; (5) the sender and caller lines on a row that may name one line
  twice say so and name the spellings; (6) held rows with no recorded sender or no usable time in a
  count are now named; (7) a message stored as SMS or MMS is no longer said not to state its
  service, nor a call whose caller is stored not to state it; (8) a party's own number is never
  listed as another spelling the checks cannot read: rows held only because the two parties' numbers
  end alike get their own line, and the caller check says when such a call is on a phone the claim
  does not name; a look-alike number a confirmed link or stipulation ties to someone else is said to
  be theirs, and rows on it alone or with the owner's number are never said to be maybe the claim's;
  a message between the parties that such a number is on too is said to name them; (9) "Other
  explanations to check", the identity page and the weekday check quote a name or weekday as the
  message or claim writes it ("DFIR Two"), not in lower case; (10) "Someone else may ..." and "The
  conversation may have gone on another app" state as many records as they list: two statements that
  each found 3 said 3 above a list of 6, and now say 6, a record both found counting once (records
  of different pairs of people, or of two dates worded the same, keep their own numbers, and the
  pairs are named; a claim on two accounts is not told of "the account"); (11) the notes on what an
  import did not read agree with their counts ("so they have no direction", not "so them have"; "1
  record is a group call", not "is group calls").
- Where: PR #372
- Verified: tests/checks/test_reason_lines.py reads each of these lines back and checks every
  number, count and quoted name in it against the rows it cites, on random logs (6 seeds in the
  suite; 200 more seeds run once, 0 wrong lines) and on names in mixed case, with accents and curly
  quotes. It fails on main. Replay of 663 development claims against main: every result, verdict,
  basis, rule, search note and cited record the same; the text changed on 14 claims. The
  alternatives and link proposals of the same 13 cases: same rows, scores and order; one note
  changed, in letter case only, and twelve summaries now give one number, equal to the list, or say
  "one of the accounts" where a claim is on several. tests/test_hypotheses.py checks that number on
  every case01 claim; tests/test_coverage_display.py renders every import note for 1 and for 2
  records. `make eval` numbers unchanged.
- Open: a line that lists more than ten rows still names the first ten and counts the rest, where it
  did before. Reports already exported keep the old wording and the old check versions; no import
  stores the notes' text (they are written from the stored coverage record), so no importer version
  or digest changes, but the report prints them, so its version does. Check lines still name an
  account with its app in lower case ("native messages +1..."), not in quotes.
  Three wording faults are known and left for after the v6 tag. No outcome changes with any of
  them, and none shows on the 663 development claims: (a) an absence can still say "No record inside
  the window names both parties" when a record on another service does name both, or one whose other
  side was set aside because the row may name one phone line twice (a group message); (b) a row
  between two spellings that are both confirmed as someone else's is still said to be maybe the
  claim's (time, weekday and call-length checks); (c) the caller check can say that the two numbers
  on a call on another phone are written alike when the look-alike is a party's other number, which
  is not on that call.
- Affects: capabilities (explanation text)
- Status doc: pending: in the check versions, count 1.6.1, absence 1.3.1, sender 1.4.1, time 1.6.1,
  weekday 1.2.1 and caller 1.1.1 (wording only); alternatives 1.2.1 (wording only); report 0.45.1
  (wording only)
