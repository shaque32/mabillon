## 2026-12-24: "Just over a minute" has a far end
- Changed: the filler turns a stated call length into the seconds a call may last. It read "just
  over", "a little over" and "slightly more than" as plain "over", up to a day, so a call of 30
  minutes passed the check of "spoke for just over a minute". "Just under ten minutes" was passed by
  a call of one second. Filler 28 (`duration_range`):
  - A word near the number ("just", "a little", "a bit", "slightly", "barely" and a few more, before
    "over", "more than", "under", "less than" and the like) has a far end on its own side: the 25%
    "about" gives. On the other side of the number it allows 5%, at least 5 seconds, since a call
    outside the range contradicts the claim. "Just over ten minutes" is 570 to 750 seconds and "just
    under ten minutes" 450 to 630. Above a length in minutes the far end is never before the end of
    the minute stated, so "just over a minute" is 55 to 119 seconds, since "a minute" is 60 to 119.
  - "Nearly" and "almost" were read as "about", 25% either side of the number. They are now below it:
    "almost two minutes" is 90 to 126 seconds, no longer 90 to 150.
  - "Upwards of", "in excess of" and "exceeding" were read as an exact length, as were "shy of",
    "not quite" and "close to". They now read as "over", "just under" and "about".
  - Two bounds together ("at least just over two minutes"), one end of a range ("two to three
    minutes") and a hedge no list knows ("barely") are refused, and the claim stays untested. Read
    from the nearest word alone they could contradict a true claim.
  - "Well over" and "well under" still read as the plain bound: a call on the wrong side of it
    contradicts the claim.
  - Code cannot judge "just", "nearly" or "well", so each of these words keeps a core event: a call
    that fits always waits for the examiner. "Nearly" and "almost" did not, before.
- Where: branch, not merged
- Verified: a closed list of every such wording, read whole, from its bound and from its length alone,
  and a call one second inside and one second outside each end of each (`tests/test_fill_calls.py`,
  `tests/test_assumption_filler.py`). 4,500 random call logs and wordings, each check result compared
  with the raw rows outside the suite: 0 wrong; the code before this change fails the same run. The
  free replay of 663 stored claims: no verdict changes, and two claims test a narrower length. No
  claim was found that the fault turned Supported without an examiner: "almost" was held only where
  the claim names a phone's owner (rule 3c'').
- Open: a length word not on the list ("a smidge over") is read as the bound after it and waits for
  the examiner. A call the log gives more than 24 hours fits no stated length, so "over an hour" on it
  is contradicted.
- Affects: capabilities (a call far from "just over" or "nearly" a length can now contradict the
  claim, under policy P1). No change to privacy or performance.
- Status doc: pending: in row 5 (Assumptions), add "a stated length 'just over' or 'nearly' a number has a far end on its own side of it, and waits for an examiner before Supported (filler 28)".
