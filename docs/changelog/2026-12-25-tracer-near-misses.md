## 2026-12-25: The citation tracer reads near misses and the timeline's new chips (0.8.0)
- Changed: #394 prints things the tracer did not know, and it stops on what it does not know.
  Near misses (rules 0.9.0 to 0.11.0): the tracer works each "Close, but not the same" line out again
  from the case's rows, with code of its own (`eval/fidelity/near_misses.py`, `check_near.py`, new):
  which words differ, the app and service, who sent or placed it, how far it is from the stated time,
  its length, whether another record holds the same words or stands in the same minute, the zone, and
  the time as stored. A sentence in a form it does not know is a finding. It also reads the block's
  two questions, what the claim still needs, the wrong weekday in a claim's own date, the note on an
  "on or about" day, and the counts of calls with no length.
  The timeline: "Negation not read", a denial with nothing after it that opens another clause, and
  distances such as "later that month" and "two weeks on".
  Skype's two ways to write one id ("8:live:x", "live:x") are one account in a lead.
- Where: PR #394
- Verified: 2026-12-25, #394 at 4f36bc29, cloud container, $0: 0 mismatches on 1,200 pages of the
  three public development phones (v5 444, Android 13 338, iOS 15 418). The case databases are a
  free replay of the same audit and import code, made at the commit before the last wording
  changes; the pages were drawn again on 4f36bc29. Of 40,000 made sentences with a denial, and 47
  distances, the tracer and `core/timeline/check.py` read every one alike. Tests plant a changed
  word in each kind of near-miss line (tests/test_fidelity_near_misses.py).
- Open: no practice phone gives a claim with a failed count, or a covered claim with an open
  near miss, so those lines are held by tests only. A case with a near miss an expert has answered
  says more than the tracer knows, and fails. It still refuses a case that holds an exhibit;
  reading one comes after #389.
- Affects: none (evaluation only)
- Status doc: pending: in the header's "Verified on" list and in the version list, the citation
  tracer's version becomes 0.8.0, with #394 added after #392.
