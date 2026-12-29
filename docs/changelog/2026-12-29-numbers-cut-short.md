## 2026-12-29: A quoted message that cuts a number short is not found
- Changed: the exhibit matcher (now 1.2.0) read "need 2" as found in "need 2.5 kilos", "500 to the
  lot" in "$500 to the lot" and "at 5" in "at 5:30", and said only that the exhibit quotes part of
  the message. A quote's first and last number must now be the whole number in the message, with
  its sign, currency or percent sign, decimals, thousands, fraction and time. Such a line counts
  as not located. The exhibit's own section now shows, under "Not found", the messages that hold
  the same words with other symbols or numbers, as the Selection audit already said; the request
  letter still lists the line as not located. Matcher 1.2.0, report 0.55.0.
- Where: branch claude/project-thread-hlojfa
- Verified: `tests/test_page_faults.py` (12 cut numbers, 8 whole ones), and the exhibit, selection
  and report tests.
- Open: "€ 5" beside "€5" still reads as another symbol. An exhibit added before this change asks
  to be searched again once.
- Affects: capabilities, customer-facing claims (fewer lines count as found; none is new)
- Status doc: no change
