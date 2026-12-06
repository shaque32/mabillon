## 2026-12-06: Filler 16: a reply or an answer does not get another act's clock time (#283)
- Changed: the v5 fidelity audit (2026-12-05) found one wrong window, V150: in "at approximately
  3:38 p.m., SUBJECT-3 sent the SECOND PHONE a picture, after which SUBJECT-2 wrote "Got it."" the
  reply got the picture's time, the class v4 failed on. V068 was the same kind of mistake inside
  tolerance: 'answered SUBJECT-3's question "Are you here yet?" within a minute, at about 3:04
  p.m.' gave the question the answer's time. In `core/audit/assumption_filler.py` (assumption
  filler 15 to 16) a clock-time range, for any template and claim type, on the model's path and
  on code's own stated-range path, is now refused when:
  - the quoted message is what an answer answered: after a message's noun or a possessive
    ('answered X's question "..."', 'a reply to X's message "..."', 'replied by Telegram to
    X's question "..."', 'answered the question X sent, "..."'), right after the verb ('responded to "..."', 'answered "..."'), after
    "who had written", or after "asked" in a claim with a reply verb. A quote after a colon,
    a comma or a place ('replied to the TARGET PHONE by iMessage: "..."', v5 V004, V008) is
    the reply's own words and keeps its time;
  - the claim names a second act: a joining word (", after which", "followed by", "then",
    "subsequently", "whereupon", "to which", "in response"), a "when", "once" (not "at
    once"), "as soon as" or "next" (not "next to", "next day") clause, "within a minute", or, in a claim that quotes a message, a reply verb
    after another act or a quote ('a picture arrived ... and PETROV replied "..."') or a
    reply noun ("PETROV's reply was "..."") or a second finite act verb, in any claim ('REYES
    sent a picture and PETROV wrote "..."', '... and PETROV called REYES'; a participle or a
    relative clause is the same act: 'sent ... an iMessage asking, "..."', v5 V002; acts "at
    the same moment" share the time, v5 V053). One rule
    then decides by position: the time stays only for a row whose quote is the one quoted
    span before the second act, with every clock time before the end of the quote's own clause
    ('At 9:10 p.m. PETROV wrote "...", then went offline'; not 'REYES wrote "..." and, at 9:04
    p.m., PETROV called her'), or for a row with no quote (a call, an event) when every
    clock time comes before the only second-act word, every quote comes after it, and no call
    word does (case01 C11's call). The quoted message after the second act gets an open range only when the
    model's range words hold a forward joining word ("and after that call", case01 C11; never
    "before which"): it
    starts at code's reading of the stated time, never the model's, and ends at 6 a.m. the
    next day, as the signed C11 key's range "after the 10:05 p.m. call" does, and at most 12
    hours after its start; an answered quote never gets one.
  "answered" is also another act on a quoted message for code's own time row, as "replied"
  already was. Such a claim goes untested rather than tested in a borrowed window. A range of
  whole days still dates both acts ("On March 12, PETROV replied ..., and then wrote ...").
- Where: PR #283
- Verified: `tests/test_fill_quotes.py`, filler 16 section (seven Claude review rounds on #283
  added wordings): replies after another act (26 wordings), answers that must not date the
  question (19), a time in the second act's clause, calls after another act, the model's
  range words, offsets, a quote inside a word or quoted twice, and open ranges (forward
  words only, at most 12 hours), fail on filler 15 and pass; one-act claims keep their time
  (V004/V008 shapes, participles, two calls "at the same moment", a question before a reply,
  a "when" after the reply, a joining word after the act's own quote). Tests matching fill,
  assum, filler, window, stated, time or call: 2,361 passed.
  Free replay of the two spent v5 passes' stored answers (no model call, $0; the v5 phones and
  claims are development data now that v5 is scored), filler 15 against 16 on the same answers:
  only V150 and V068 change, both from tested to untested (no assumption kept); every verdict
  is unchanged (140 unproven, 9 contradicted, 1 supported); false Supported 0 of 113, false
  Contradicted 0 of 88 in R1 and R2, bar 4 (v5 wording) 1 of 62 on both; code-checked 46 to
  44. `make eval` unchanged from main: case01 model-free 1.00, unreviewed 0.70 (report only),
  case02 0.90 aggregate; false supported 0. Cloud container, Linux x86_64,
  2026-12-06.
- Open: the refusal is broad and fails safe: it reaches every claim type's clock-time range (a
  call claim with "followed by" loses its window too), any "when" outside quotes counts as a
  second act, a model quote that is not exactly one quoted span in the claim is refused, an
  answered quote refuses every row of its claim (the answer's own quote too), and two finite
  verbs for one message ('texted REYES and asked "..."') read as two acts, and so does a
  quoted account name before a reply verb ('the Telegram user "DFIR Two" replied'). A quote
  written before its own reply verb ('"on my way," PETROV wrote back') is still read as the
  first act's.
  On code's own stated-range path the open range never applies (its words are only the date
  and time), so the act after the first goes untested there. Not read yet, so the first act's
  time can still reach the second: "after" alone joining two clauses ("after SUBJECT-3 sent a
  picture, SUBJECT-2 wrote ..."), since "after 3:38 p.m." is a range of its own; a trailing
  offset ('PETROV wrote "..." a minute after'), since "a minute after a Telegram call" after
  the message's own time is read today; a bare offset with no answer ("read it within a
  minute"), as filler 10 did. Checked on the spent v5 set and the synthetic tests only.
- Affects: capabilities (which claims with a clock time code tests)
- Status doc: pending: section 2 table, step 5 (Assumptions): add "Filler 16 reads no clock time
  from a claim that joins two acts in order (', after which X wrote', 'followed by', 'and
  then'), except an open range from the first act's time, nor gives a quoted message an
  answer answered the answer's time, so such a claim goes untested rather than tested in a
  borrowed window (v5 fidelity audit, V150)." Header "Other
  versions": assumption filler 16.
