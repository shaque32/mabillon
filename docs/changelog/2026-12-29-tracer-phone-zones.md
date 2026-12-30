## 2026-12-29: The citation tracer reads the question about a phone's time zone (0.8.4)
- Changed: this branch prints things the tracer did not know, and it stops on what it does not
  know. `eval/fidelity/phone_zones.py` (new, imports nothing from `core/` or `ui/`) reads:
  - the Case page's question: each phone whose zone only its file states, the zone, the three
    answers, the answer given, its reviewer and time, and the phone each form is for;
  - the line beside a window on the claim's page and in the report, while the question is
    unanswered and after "No" or "I don't know". The line must stand beside every held result and
    nowhere else, with the zone and date the tracer works out;
  - the report's limitations: one item per phone, with the answer the audit used, or that answer
    and then the newer one, with the sentence that the audit ran before it;
  - which phones a result waits for: the named ones; where no named phone states that zone, every
    phone that does, or none if the examiner gave a named phone that zone;
  - the stored detail of a held result: its result must be inconclusive, its zones the phone's own
    and others, its answers those given before the audit, and at least one of the other zones must
    really move the window the check read. A page that leaves any of these out is a mismatch.
- Where: PR #403, with the phone-zone question
- Verified: 2026-12-30, on c4bc82cd (the tracer's phone rule as merged), cloud container, $0: 0
  mismatches on the 959 pages of the three public development phones audited again with the
  question unanswered (v5 311, Android 13 298, iOS 15 350; every stored row and verdict equals
  e0e6013f's; Android 13's file states no zone). On an earlier build of this PR, also v5 with the
  phones answered "No" and "I don't know" before the audit, and "Yes" and "No". No practice case
  has a kept or covered phone beside one that waits, so the one-phone-at-a-time rule is shown by
  tests only. Tests change, drop or repeat each sentence, answer, link and stored detail, and leave
  out a covered phone beside another of its zone (tests/test_fidelity_phone_zones.py).
- Open: a claim whose audit is older than an answer shows as "Not current", which the tracer does
  not read; only the report's limitations are read there.
- Affects: none (evaluation only)
- Status doc: pending: in the version list, the citation tracer's version becomes 0.8.4.
