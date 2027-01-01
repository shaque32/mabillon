## 2026-12-31: Claude Opus 5.6 by default, chosen per case, with Opus 5.5 beside it (#422)
- Changed: a cloud case runs on Claude Opus 5.6 unless its examiner chooses Opus 5.5 in step 2 of
  Set up and run. The model is kept with the choice in the case's audit log, so a later default or a
  setting on the computer never moves a case, and neither does a time on this computer in between. A
  case from before the choice stays on the model that answered it last. As before, an audit uses one
  model for all its questions, and the next audit after a change asks every question again (claim
  proposal does not: see Open).
  Why: Opus 5.6 passed the signed stance test (below), and an account with zero data retention that
  Anthropic has not approved for Opus 5.6 gets an error for every request, so it needs Opus 5.5.
  That error now pauses the audit at its first question with a plain sentence that says what to
  choose, and the paused page links to the choice.
  An answer that the API ends with `schema_enforcement_failed` (new on Opus 5.6) drops that one answer, as a refusal does,
  and is never read, even when it is whole JSON.
  `PROBE_PASSED` in `core/llm/cloud.py` gains ("claude-opus-5-6", "medium",
  "sha256:2863d8dbf66960f6") and keeps the Opus 5.5 entry. No prompt, rule or check changes.
  Arsh signed the entry and every new sentence on 2026-12-31 (11:01Z).
- Where: PR #422
- Verified: paid check of Opus 5.6 at medium effort, 2026-12-31, on Arsh's Mac through the Anthropic
  API, synthetic data only, 915 of 915 requests answered by claude-opus-5-6, $12.79; all 19 marks set
  beforehand were met. Signed stance set: supports 33 of 33, contradicts 11 of 11, nothing
  contradicting labeled supports. 56 new items: supports 18 of 18, contradicts 14 of 14, nothing
  contradicting labeled supports. AI reviewer on the signed set: 0 of 37 traps accepted. case01 with
  the signed sheet: 19 of 20 verdicts right, 0 false supported. 100 stored claims filled again: 35
  decided, none wrong; 1 of the 36 decided before was lost. A stance answer took 2.1 s on average
  with five requests at a time. Per-item answers:
  `eval/probe/results/2026-12-31-opus-5-6-medium-stance-v1-2.jsonl`.
  Weak points in that check: Opus 5.6 labeled 2 of 20 open new items supports (a joke and a
  hearsay), and as the AI reviewer it accepted 4 of 38 new items that do not support their
  assumption. Opus 5.5 was not run on the new items, so they do not compare the two models.
  The refusal is tested against a stand-in API behind Anthropic's own client
  (`tests/test_case_model.py`), not against a real account.
- Open: a claim proposal that stopped part way and is continued after the case's model changed keeps
  the claims that the first model proposed, because a paragraph that has claims is skipped, so one
  list then holds both models' claims. It was so before between the cloud and this computer. No
  verdict rests on it, and every proposed claim waits for the examiner. To be fixed before the
  launch: the paragraphs whose claims nobody has reviewed are proposed again.
  Mabillon knows the refusal by Anthropic's own words for it; if they change, the audit still pauses
  at its first question, but without the advice to choose Opus 5.5 or this computer.
  The time estimate on the screen still uses the 3.2 s per question measured on Opus 5.5.
  Saving a key sends nothing, so a refused account shows only at the case's first question.
  Mabillon cannot see whether an account or its workspace keeps data. Claim proposal on Opus 5.6 has
  no paid measurement in this change.
- Affects: capabilities, privacy, customer-facing claims
- Status doc: pending: in the models table, change "Claude Opus 5.5, medium effort" to "Claude Opus
  5.6 (default) or Opus 5.5, medium effort, chosen per case" and its "(signed 2026-10-20)" to "(Opus
  5.5 signed 2026-10-20; Opus 5.6 signed 2026-12-31)"; where the text says that `PROBE_PASSED` holds
  one entry or lists Opus 5.5 at medium, say that it lists Opus 5.6 and Opus 5.5 at medium; in the
  cloud benchmark table add "Opus 5.6 medium, cloud prompt v1.2 | 95% | 0 | 493 calls, 2.1 s each,
  five at a time | $7.66 | Anthropic API | 2026-12-31".
