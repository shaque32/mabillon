## 2026-12-22: Validation driver prints no claim across two pages (#363)
- Changed: the validation driver (`eval/validation/hickman_run.py`, setup 8) starts a claim on the
  next page when it would run off this one (`keep_together` in `eval/synthetic/govdocs.py`, off for
  every other document). It also compares the paragraph the filler reads with the claim's text and
  records any claim read in part as `cut_paragraphs` in run.json, because v6's go/no-go needs none.
  Before, a page break between two sentences could leave the rest of a claim in a paragraph of its
  own, which the filler does not read. This happened to one of v5's 150 claims.
- Where: main (#363, merged 2026-12-22)
- Verified: `tests/test_validation_run.py` (synthetic data). With the new layout none of v5's claims
  (development data) crosses a page, and 0 of 2,400 random synthetic claims are split.
- Open: this steps around a real limit, it does not fix it: in a real affidavit, a page break
  between two sentences can still leave the rest of a paragraph unread by the filler, and the v6
  report must say so. The reader also takes a short last line in capitals, such as "EDT." after
  "3:03 p.m.", for a heading; one v5 claim is still read in part for that reason, and the fix
  belongs to `core/ingest/govdoc.py` in its own PR.
- Affects: none (evaluation only; no `core/` change)
- Status doc: no change
