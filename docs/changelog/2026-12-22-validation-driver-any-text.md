## 2026-12-22: Validation driver takes a number abroad and prints any claim's text (#371)
- Changed: the validation driver (`eval/validation/hickman_run.py`, setup 9) stopped on two kinds of
  input that Mabillon itself reads.
  - A header may define a person by another country's telephone number, written with "+" and its
    country code ("+44 7700 900123"). It links the accounts that write the same whole number with
    "+", or as a WhatsApp id. A number with no "+" ("07700 900123", "0044 7700 900123") is still
    refused, since its country would be a guess. North American numbers read as before, also when
    written as "+" and ten digits, as some call logs do; a number abroad of that same shape (some of
    Singapore's) still reads as North American.
  - A claim's text reads back word for word when it holds emoji, other scripts, joining marks or a
    long address (`eval/validation/claim_print.py`). Before, the affidavit the driver prints had
    boxes in their place, and the run stopped. A last line in capitals ("EDT.") no longer reads as a
    heading. No claim's text is changed and the check that stops the run is the same.
- Where: main (#371, merged 2026-12-24)
- Verified: `tests/test_validation_run.py` and `tests/test_validation_claim_print.py` (synthetic data;
  one test runs two unusual phones from the header to the score). Local free replay of v5's two phones
  (development data, stored answers, Linux cloud container, 2026-12-22): the same accounts linked and
  the same 150 verdicts. Every synthetic test document is byte for byte the same.
- Open: the driver still stops, and never goes on, where the PDF library itself changes the text: a
  ligature such as U+FB01, Arabic and Hebrew presentation forms, a character that stands for several
  (such as an ellipsis) inside right-to-left text, some mixes of rare right-to-left scripts, and a
  claim whose last character is a hyphen. An account stored without "+" stays unlinked, so a claim
  about it can stay Unproven. In a real affidavit a last line in capitals can still be read as a
  heading; that belongs to `core/ingest/govdoc.py` in its own PR.
- Affects: none (evaluation only; no `core/` change)
- Status doc: no change
