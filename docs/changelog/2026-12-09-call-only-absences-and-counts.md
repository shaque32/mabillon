## 2026-12-09: Call-only absences and counts are tested; a call naming only the other side is read through the phone's owner (#287)
- Changed: the v5 accuracy diagnosis (2026-12-08, 89 misses, all "unproven" where gold had a
  verdict) found that absences scoped to calls ("no call history with X"), and count proposals in
  which the model put the number on the call channel ("four calls with X"), were refused
  before any record was read, because such a number was never read as the call log's for a
  count or an absence (a count code read from a call's time proposal could already reach the
  call log) (Greptile on #253:
  "no contact with X" read on the call log alone would miss texts). Assumption filler 17 to 18 (17 is #285, merged)
  (`core/audit/assumption_filler.py`, `calls_alone`): when the claim's one kind of contact is
  calls, written as the noun right after a determiner, a number in figures, or a number word
  from zero to ninety-nine (`_NUMBER_WORDS`; "one hundred calls" is refused) ("no calls", "no
  call history", "thirteen calls"; never a first word "Call", which may be a verb),
  with no message
  word, no word for contact of any kind ("calls or communications"), no text message app or app word ("calls or SMS", "the Phone app", "on Phone", "telephone calls"), no
  quoted words, no "by phone", no side ("called", "did not call", "did not at all call", "calls from", "placed", "received", "incoming", or what one side did with a call or how it ended: "initiated", "took", "picked up", "accepted", "ignored", "attempted", "connected", "dropped"; Claude review on #287) and no
  kind ("missed", "video", "FaceTime", "voice"), a count reads the number on the call log as
  one call's time already does (ruling R1), and an absence is filled on the call channel alone,
  which the absence check reads as every app's calls with the number and no message, only on
  the two sides code reads from the claim's own words (two sides the model gave skip that
  reading, so they are refused; CodeRabbit on #287). A kind of contact written only inside quotes (no "calls" with X) is still read as that kind, so it is refused, never filled as contact of every kind, whether code or the model names the two sides (CodeRabbit on #287). Any absence, call-only or of every kind, takes a date out of its words only when the claim writes one date or one whole range ("from March 7, 2026 to March 14, 2026"); a list of days ("on March 7, 2026, March 14, 2026, or March 21, 2026") two ranges, or two days joined by "and" without "between" ("on March 7 and March 14, 2026", which the date pattern reads as one range), a day number after a date, in figures or words ("on March 7 or 14, 2026", "on March 7 or on the 14th, 2026", "on March 7, 2026 or the fourteenth", "or the last day"), a relative day joined on as another day ("or the following day", "and the day after", "then the following day", also with a comma after the joining word, "then, the following day", and a weekend, "or the following weekend", "and the weekend after" (Claude review on #287); "on March 12, 2026, two days after the seizure" names the same day), a weekday that does not name the date right after it ("and again on Friday"; "on Saturday, March 7, 2026" stays one day, and so does a party alias such as FRIDAY right after "with" or at the start of a sentence; anywhere else, as in "or around FRIDAY" or "between PETROV and FRIDAY", it counts as a day and the claim is refused, on the safe side), a year outside every date ("on March 7, 2026 or 2027", "in 2026 or 2027", "or in 2027-2028"; digits inside a phone number written in full such as "(212) 555-2026", "212-555-2026" or "(212) 555  2026" (any run of spaces, dots or hyphens between the groups), or a number written with "+" and 8 to 15 digits such as "+44 20 7946 2026", are not a year), a day number written alone beside a month or a full date, or two of them ("in March 2026 on the 7th or the 14th", "in March 2026 on the 7th", "in March 2026 on 7 or 14", "on March 7, 2026, and again on the 14th" (Claude review on #287); an hour of a clock range, "between 2 and 3 p.m.", is not a day; a number in figures or words is not a day only when a known noun comes right after it, as in "the first call" or "the 1st report"; any other word, as in "on the 7th only", leaves it a day, and nor is a single day-first date such as "on the 7th of March 2026"), a list of day numbers before a month, in figures or words ("on 7 and 14 March 2026", "on the seventh or fourteenth of March 2026", "on the seventh as well as the fourteenth of March"; days joined by and, or, "&", "/", commas, "as well as", "plus", "along with" or "together with"; "between 7 and 14 March 2026" and "between the seventh and fourteenth of March 2026" pass this guard as one range, but the filler does not read day-first dates, so without model-given parties the claim is still refused), more than one numeric date ("on 3/7/2026 or 3/14/2026", "2026-03-07 or 2026-03-14"; one numeric date or one from/to or between/and numeric range stays one period) and a month beside a day or another month, with or without its year ("on March 7, 2026 or in April 2026", "in March 2026 and in April"; a month name in any case or a short form with its period ("in april", "Apr."), while lowercase "may" and "march" count only after a word that dates them ("in may", "during march"; after "this", "to", "and" or "or" unless the next word is on a short list of verb follow-ups, so "this may show", "this may in fact show" and "told to march to" stay verbs while "or may.", "or may this year", "or may in spring 2026", "or march on the 3rd", "or march on the third", "or march on the twenty-first" and "or march on the last day" are months while "march on with the group" stays a verb; after "may" only, an "-ly" word may sit before the verb follow-up, as in "this may actually show"), so the verbs do not, and one run of months with one year, "in April and May 2023", stays one period, and a party's name such as an alias APRIL is not a month unless a dating word such as "in", "around", "or" or "and" comes right before it ("or in APRIL"; so "between PETROV and APRIL on March 7, 2026" is refused, on the safe side) are refused, on every no-contact path, including two sides the model names (`one_absence_period`), since one window may not cover them (`_absence_range_dates`; this also closes the gap on main for absences of every kind; CodeRabbit on #287). Anything else is refused as before. Absence check 1.0.2 to 1.1.0 and count check 1.3.1 to 1.4.0
  (`core/audit/checks/`): a call on a phone that names only the other side is a call with the
  phone's owner when the phone's one confirmed device_owner stipulation makes one party its
  owner, as the time check has read it since #273 (`owners_calls`, moved to `_common.py`). A
  call count on some apps ("exactly" or "at most" N) is held open when the phone holds a call
  in the window on another app with an account of the same number (last ten digits; other
  people's accounts only, never a number the phone holds as its own, compared as the whole number so another country's number with the same last ten digits still counts, and neither a copy of the owner's number; a number of 8 or 9 digits is matched whole or as the end of a longer one, which holds the count open on the safe side, and one under 8 digits is not read), which those apps' rows do not hold, and cites those calls (Claude review and CodeRabbit on
  #287). A
  call count still never fails, a call-only absence says it searched calls on every app (not messages) and reads call rows alone, so a message whose app a UFDR labels "Call" neither fails nor holds it open (CodeRabbit on #287), and an absence still passes only on a full extraction whose
  records span the window. Time check 1.2.0 to 1.2.1: its searched line raises only the first
  letter; `str.capitalize()` had lowercased the rest, so the claim's quote and the parties were
  shown, and cited, in words the claim never wrote (fidelity validation; text only, no outcome
  changes). No verdict rule, prompt, contract or schema changed.
- Where: PR #287 (branch claude/project-thread-ftbgdp)
- Verified: new tests in tests/test_fill_absence.py, tests/test_assumption_filler.py and
  tests/checks/test_unit.py (a call-only absence never reads the day's texts; it fails on the
  call; thirty-three wordings with a quote, a side (also "from", "to" or "by" away from the word "calls": "no call record from X to the TARGET PHONE", "four calls, all from X") or a kind (quoted too), a second kind of contact, a
  text message app or the Phone app, a second period, a list of days, two ranges or more words stay refused (one from/to or between/and range still reads the whole range), and so are two sides the model gave; a call count with a side or kind keeps the number off the log; an exact call count on
  one app is held open by another app's call with the same number; a call naming only
  the other side fails an absence only through a confirmed owner stipulation). Free replay of
  stored filler answers (no model call), recount tool, last run 2026-12-10 on commit b63e75c plus the Claude review fixes (cloud container, 4-core Intel Xeon 2.30 GHz; replay and `make eval` are deterministic, so hardware does not change the numbers): v5 held-out phones (now development
  data) 61 to 63 of 150 correct (V093, V100 now Contradicted by a failed absence check, as gold
  says), code-checked 44 to 46, V081 tested (3 calls found, claim says 4: inconclusive, since a
  call count never fails); Android 13 and iOS 15 development phones unchanged; 0 false
  Supported and 0 false Contradicted on all three. `make eval` unchanged (case01 model-free
  1.00, unreviewed 0.70, hostile PASS, case02 aggregate 0.90).
- Open: the gains were found on v5's key, so they overstate a fresh set; v6 measures them.
  Absences and counts with a side or a kind of call (missed, outgoing, voicemail, "calls from
  X") need a call-direction field in `core/contracts.py` (Arsh-signed, drafted separately).
  A call-only absence reads every account on the phone whose identifier is the number, on any
  app with calls, as `_absence_parties` already does for an absence that names no app.
- Affects: capabilities (more absence and count claims tested); no privacy, performance or
  customer-facing claim change.
- Status doc: pending: in "Other versions (main)", set the absence check to 1.1.0 and the count
  check to 1.4.0, and the assumption filler to 18 (`FILLER_VERSION`); in the "6. Checks" row
  of section 2 (Pipeline), add "absences scoped to calls alone are tested on every app's calls,
  and call counts with no app named on the phone's own call log (filler 18)".
