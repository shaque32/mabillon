## 2026-12-22: What two phones each hold of one exchange is counted by text and time (#370)
- Changed: when a document quotes an exchange that is on two phones and the two differ, the
  Selection page and the report say how many messages each holds that the other lacks. The two
  were compared by text alone, so a blank message on one phone cancelled out a blank one half an
  hour away on the other, and too few were stated. Messages are now paired one to one by the rule
  the audit already uses for a copy (`same_message`: the same words within two minutes on two
  sources), in time order, which leaves the fewest over (`not_copied`, `core/selection/audit.py`).
  A message with no usable time is never called a copy. No verdict, quote or time reads these two
  counts. Found by the citation tracer's new count checks.
- Where: PR #370
- Verified: a new test compares the counts with every pairing tried, on 1,500 random exchanges with
  blank and repeated texts, a clock that is off, missing rows and untimed rows; another sets two
  blank messages 40 minutes apart. Both fail without the change. On the public Android 13, iOS 15
  and v5 phones (cloud container, 2026-12-22) every passage, copy, order and quote is the same as
  before, and one line of counts moved: v5 paragraph 134, "holds 2 ... lacks 1" before and 3 and 2
  now, which is the count made by hand from the rows.
- Open: two different messages with the same words within two minutes, one on each phone, still
  read as one, as they do everywhere in the audit.
- Affects: capabilities (two counts on the Selection page and in the report)
- Status doc: pending: section "Report version": 0.45.0 becomes 0.45.2 on main, and add "0.45.2
  (#370): what two phones each hold of one exchange is counted by pairing the messages one to one,
  by words and time". In the version list on line 13, report 0.45.0 becomes 0.45.2.
