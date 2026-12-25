## 2026-12-24: A proposed claim's own full stop inside a quote no longer drops the claim; the examiner decides it
- Changed: American typesetting puts a sentence's full stop inside the closing quote mark ('used
  "lena.ost."'). Where the document has no such mark, the quote is not its words and the whole
  claim was dropped. Code now moves that one full stop or comma out of the quote, or takes it out
  in the middle of a sentence (`settle_quote_ends` in `core/claims/extract.py`). A quote with any
  other difference still drops the claim.
  - Code cannot tell a whole message from the start of one ("I did." from "I did not take it"), and
    it no longer tries: every claim changed this way is marked on Set up, with the quote and the
    reason, and "Accept all" always leaves it for the examiner.
  - The "claims.proposed" audit entry records the claim as the model wrote it, as kept, and the
    quotes changed.
  - For the record, not in #379's entry: since #379 the quote check also reads «», „“ and ``…'' as
    quote marks, so a quote set in them must be the document's words too, and it ignores zero-width
    marks.
- Why: earlier versions in #379 tried to tell whole quotes from cut ones, and four reviews each
  found a cut quote that came through unmarked. #379 took the step out; this is its replacement.
- Where: local only; its pull request opens on top of #385
- Verified: replay of all 1,842 stored proposals, no new model calls: 16 were dropped, now 0; those
  16 are the only ones changed, all 16 were read and quote the document right, and all 16 wait for the
  examiner. Every cut quote from the four reviews of #379 is a test that it comes through named. Full tests:
  17,972 passed; `make eval` identical to main at 67dca15. Cloud container, 2026-12-24.
- Open: the replayed documents are the ones the rule was written on, so this is no pass rate on new
  documents. A cut quote is still kept where the examiner accepts it unread.
- Affects: capabilities (claim proposal, Set up). No verdict path, prompt, model or network change.
- Status doc: pending: in the claim proposal row, add "a full stop or comma the model put inside a
  closing quote mark is moved out, and that claim always waits for the examiner".
