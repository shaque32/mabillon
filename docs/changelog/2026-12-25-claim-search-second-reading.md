## 2026-12-25: Claim search: a second reading that can only turn a part to open (#377)
- Changed: code cannot read every wording that says more than a record does ("on a whim", a role
  no record gives). So the same model now reads each answer that passed code's checks once more
  (`core/audit/second_reading.py` 0.1.0), in a call of its own that carries nothing of the first
  conversation. For each part marked shown or differs it says "holds" or "doubt", with a reason. A
  doubted part becomes open. It never makes a part shown and never changes a part's words, records,
  searches or reason, or a verdict.
  - Its prompt holds the claim, what the document says around it, the case's phones and people, the
    parts, and the records and searches they rest on as code prints them now, with the message before
    a cited one. All of it stands between lines with a marker no text in it holds.
  - A reply code cannot use gets one more try. After a second one every such part is open, and the
    reason says so. A reason that quotes words from nowhere is not kept; the doubt is.
  - An answer with no part shown or differs makes no call. Parts marked confirm are not read again.
  - It has its own model run. Each call is logged (`claim_search.second_reading`: prompt hash,
    versions, call id), and the `claim_search.answer` entry keeps the first finding and the reason
    beside what stands. `mabillon verify-bundle` replays both with no model. The claim page and the
    Log page say what happened.
  - Off, as the claim search is. Without signed copies of both prompts the app cannot start the
    search. The draft is `docs/prompts/claim_second_reading_v1.md`.
- Where: PR #377
- Verified: `tests/test_second_reading.py`, with the claim search, bundle, export and pipeline tests
  (scripted models only). No model has run the step. The agent that wrote the prompt read stored
  answers by it, 2026-12-25 (development data, no claim to customers): of 100 right answers it
  doubted a part in 5, 3 of the 60 it had tuned the wording on and 2 of 40 new ones; the wording was
  then loosened for those 2. Of 80 wrong answers that pass code's checks it doubted 79, but it knew
  all of them were wrong.
- Open: what a real model does with this prompt is unverified, and so is the local model's. The
  prompt needs Arsh's signature. It adds a call, and so time and cost, for most answers.
- Affects: capabilities, privacy (one more kind of filled-in prompt on the case's model, holding the
  same kinds of text as the claim search's), performance
- Status doc: pending: in the claim search's entry, add: "An answer that passes code's checks is read
  once more by the same model in a call of its own (`core/audit/second_reading.py`), which can only
  turn a part to open. Each call is logged and replayed by `mabillon verify-bundle`. Off, prompt
  unsigned, not measured with any model."
