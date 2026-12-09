## 2026-12-07: Filler 17: the act after "after which" gets no range; more second acts read (#285)
- Changed: a follow-up to filler 16 (#283, merged as 39e3fa8), from Claude review round 8 on
  #283, rounds 9 to 19 on #285 and eleven CodeRabbit reviews. In `core/audit/assumption_filler.py` (assumption filler 16
  to 17), as the code stands at the PR head. Every change but the last refuses a clock time
  in more claims; the last finds a quote the claim punctuates inside its marks, which filler 16
  refused, and the position rule still decides whether that row keeps the time:
  - the quoted message after a forward joining word ("after which", "and after that call")
    no longer gets an open range from the first act's time to 6 a.m. the next day. "After"
    writes no end, so any end code chose could fail a true claim whose reply came later
    (false Contradicted). That row is refused and the act goes untested;
  - in a claim of two acts, a row with no quote (a call, an event, or a message the model gave
    no quote for) keeps no clock time: code cannot tell which act it times. A claim that puts
    both acts at one time ("at the same moment", "simultaneously") is read as one act, so its
    rows keep the time. Filler 16 kept it
    for the first act in some claims; every narrower rule tried in rounds 8 to 13 left a
    wording where a later call, picture or message got the first act's minute;
  - more second acts are read: a "who" clause on a person ('sent to PETROV, who wrote "..."');
    a "that"/"which" clause with its own subject or tense ('told PETROV that SMITH wrote',
    'a picture, which PETROV forwarded', 'that had been sent', 'that was later forwarded'),
    while one whose verb follows at once, or after one of was/were/is/are/also/just/only/
    simply (never two words, so filler 16's one-word allowance only narrows), is the same act
    ('a text that said', 'a picture that was sent by REYES'), except a forward, share, post,
    upload or delivery ('a picture that was forwarded to SMITH'); "phoned", "dialed",
    "emailed", "FaceTimed", "iMessaged", "DMed"/"DM'd", "Snapchatted", "contacted", "pinged", "got" (not the passive "got sent", "got forwarded", "got uploaded", ..., in any letter case), "typed",
    "left ... voicemail(s)/message(s)/note(s)", "tried to reach", and "reached" or "reached out to" a person (a
    capitalized name) or their phone, not a place; any clause (after the claim's start, a
    comma, semicolon, colon or sentence end) that opens with "After", "Following", "Upon",
    "Before" or "Prior to" before the claim's first clock time, unless a clock time, midnight
    or noon follows ("After 9:10 p.m."), a lone "upon request" / "upon arrival", "Before long", or the clause
    ends at a comma right before a clock time that opens the main clause ("After the meeting, at 9:10 p.m., PETROV wrote",
    a title's period and a zone such as "(EDT)" allowed, and the main clause may open with a pronoun such as "someone" or "you"; never "after REYES, at 9:10 p.m., hung up, ..." nor a zone, a weekday or month before a comma or number, or a time phrase ending at a comma such as "our time," or "that night," after the time, in any letter case; "MAY wrote" and "the night shift supervisor wrote" keep it; and the main clause's act or reply verb (never a noun such as "reply") must follow its subject before the next comma, with at most three words and no joining word between ("PETROV from Chicago wrote", "the chief of staff wrote" and "PETROV that night wrote", "PETROV was replying", "PETROV replies" and "the chief of staff replies" keep their time, but not "his new replies in hand" or "the answering machine went silent" (an -ing reply verb counts only after a helper such as "was"; "replies" or "answers" counts only when no determiner or possessive opens a phrase running up to it); "REYES hung up before PETROV wrote" and "AFTER REYES, AT 9:10 P.M., ANSWERED, ..." keep the leading act), so "Tuesday in Chicago, hung up, ..." stays with the leading act, except past one modifier after a bare subject: "PETROV, using the TARGET PHONE, wrote" and "PETROV, the defendant, wrote" keep it); and elsewhere an act phrase,
    "Following/After/Upon" plus a determiner, possessive or participle and an act's noun
    (call, message, picture, FaceTime, voice note, DM, screenshot, ...), with up to four words
    between that are no act verb ("After the 10:05 p.m. call", "After the TARGET PHONE's brief
    missed FaceTime", "After receiving pictures"; nouns include conversation, chat, exchange),
    or "after/before" plus talking, speaking, hanging up, chatting, hearing from, reading,
    seeing, viewing, opening, calling, texting, messaging, phoning, dialing, emailing, sending,
    receiving, getting or "receipt of"; never "the day after the RAID" or "sent the following message"; such a phrase that opens the claim or a clause before the first clock time and ends at a comma right before a time that opens the main clause ("After the call, at 9:10 p.m., PETROV wrote") leaves the time to the main clause, by the same test as above;
  - trailing punctuation, spaces and an ellipsis the claim puts inside the quote marks at the
    end ("on my way,", "Got it!") are not part of the quote; punctuation inside the words
    ("on, my way") still is.
- Where: PR #285
- Verified: each review round's new tests fail on the round before and pass (rounds 9 to 19 and
  CodeRabbit: about 100 cases in `tests/test_fill_quotes.py`); filler tests 1010 passed, 1 xfailed (C11,
  strict, below). The full test suite, held-out tests excluded, passed in the cloud container except encryption and
  recovery-key tests that need sqlcipher3, which it lacks (CI runs them). `make eval`
  unchanged from main (case01 model-free 1.00, unreviewed 0.70 report only, case02 0.90
  aggregate, false supported 0; the model-free eval uses the signed assumption spec, so these
  changes do not reach it). Free replay of the two spent v5 passes' stored answers after every
  round ($0, no model call): against filler 15 only V150 and V068 change, as with filler 16;
  every verdict is unchanged. Cloud container, Linux x86_64, 2026-12-07.
- Open: a model-filled claim shaped like case01 C11 loses the record_time FAIL its key expects
  (a lost catch on the model path: a strict xfail in the good-answers test, pinned in
  `test_c11_s_open_range_is_left_untested`) and leaves the message and the call untested (the
  signed C11 key carries an open range "after the 10:05 p.m. call" to 05:59 the next day);
  testing it safely needs a check that fails only on a record before the first act, which no
  check has today. Safe-side losses: quoteless rows in two-act claims, object relative clauses
  ('a picture that REYES sent'), claims ending "after a text from SMITH", and a claim whose leading "after the
  meeting" clause comes before a time written after the quote go untested, as do a few
  one-act main clauses after such a clause and time ('the night shift supervisor replies' reads
  "replies" as a noun; more than three words between subject and verb).
  Older gaps, not fixed here: a whole-day range still dates both acts, so a reply after
  midnight to an 11:50 p.m. first act could fail a true claim (a fix must cover the model path
  and code's tied-event day in `_stated`); a passive clause with a verb other than forward,
  share, post, upload or deliver ('a picture that was sent by SMITH', after "forwarded") is
  still read as the same act; a trailing "followed" ('PETROV's text "..." followed') is not
  read as a second act. The filler 16 entry's
  Open gaps still hold.
- Affects: capabilities (which claims with a clock time code tests)
- Status doc: pending: section 2 table, step 5 (Assumptions): in the filler 16 sentence, drop
  "except an open range from the first act's time" (the act after the first gets no range),
  and add "a row with no quote in a claim of two acts keeps no clock time, unless the claim
  puts both acts at one time". Header "Other
  versions": assumption filler 17.
