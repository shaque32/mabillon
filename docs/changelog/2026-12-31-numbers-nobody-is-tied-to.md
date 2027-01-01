## 2026-12-31: "At most N" and "exactly N" wait for a number nobody is tied to (count 1.6.14)
- Changed: "at most one message between Diaz and Reyes" was SUPPORTED (checked) although a number
  no confirmed fact ties to anyone also exchanged a message with one of them in the window. That
  number may be the other's second one. Found by the duet while reviewing #411; it was on main.
  1. `untied_rows` (`core/audit/checks/_elsewhere.py`) lists the messages or calls on the claim's
     sources and apps, in its window or with no usable time, that such a number may put between the
     two sides. It follows rule (d) of the time check's `_untied_calls`: a side given as a number, a
     user id or an "@name" is that account only and is never held; a person may have another. A row
     between two such numbers counts too, as it does there, also when a known third person is among
     its receivers.
  2. "At most N" stays open when what is counted plus these rows is more than N. "Exactly N" stays
     open when there is any. "At least" does not change, and a count that already fails still
     fails.
  3. "No contact" no longer says "Found none" past such a row. A claim of no contact was Unproven
     before too; a claim that two people were first in contact on a day could be SUPPORTED (checked)
     on that line, and now waits.
  4. The line names the numbers and up to ten records (an "exactly" cites every such record, an
     "at most" those ten), and says that an expert settles it under
     People and accounts. A number tied to a third person, or a link to that party the expert
     rejected, holds nothing. A number tied to the other party is counted.
  5. A count of calls that names no app is still made on the phone's own call log. A call on any
     other app that is between the two, or may be (with such a number, with a side left out, with one
     line named twice, or naming several people), now holds "at most" and "exactly" open. Before,
     only a call with a party's own number did. One with no side stored whose kind (voice, video) is
     not the claim's holds nothing.
  6. A message stored with no sender and no receiver, as a LEAPP chat import stores the phone's own,
     counts as one with whoever is in its chat. Where such a number is, it holds a count or "no
     contact" open like the rest, on a line of its own.
  7. A count or "no contact" whose time can mean another ("at midnight on June 2") stays open
     unless it fails at every time the words can mean. Before, a fail at one midnight stood while the
     other was only open, which such a number now makes it. A pass stays open too where the count at
     the other time may be more than the claim's.
  8. The citation tracer reads a named account by its app too, reads the new lines, and leaves every
     record of such a number out of what it counts.
  Versions: count 1.6.14, absence 1.4.11, report 0.65.1, citation tracer 0.21.1 (it reads the new
  line without the tool's code).
- Where: PR #423
- Verified: 2026-12-31, cloud container, no model run. Replay of 663 stored claims and 181 signed
  ones, and two public practice phones imported afresh (150 and 106 claims): no verdict moves.
  2,000 made-up logs, each count compared with every reading of who used the untied numbers: 162
  passed that could be false before, 0 now; 14 more than before stay open though true in every
  reading. 1,400 more made-up call logs across two apps, with a claim that names none: 0; without
  part 5, 7 of the first 700 passed wrongly. After CodeRabbit's review of #423, 1,400 more with
  sides left out, user ids and group messages: 0. After a review of 9e5b4101 found parts 6 and 7,
  800 more with several chats, messages with no side stored and vague times: 0 wrong passes and 0
  wrong fails; 9e5b4101 had 5 wrong passes in the first 400. New tests:
  `tests/test_untied_counts.py`.
  Time on the large made-up phone (200,000 messages, `eval.large_phone`, a cloud container of 4
  cores), a claim over one year of WhatsApp between two people tied by links, where 24,594 messages
  are with numbers nobody is tied to: the count check takes half a second more. The claim's whole
  audit goes from 7.3 to 7.8 seconds for "at most", and from 7.4 to about 9.6 for "exactly", most of
  it for sealing the 24,594 records it cites in the audit log. The claim page and the report take
  as long as before.
- Lost, by the rule: seven right "exactly N" answers in the made-up cases, now Unproven until an
  expert says whose the numbers are: case03 C02; case04 C25, C26, C28; case05 C28; case06 C26, C28.
  The keys keep the true answer; `tests/untied.py` names the seven, and their tests check that each
  passes again once the numbers are tied. Older tests in which an untied number meant nothing now
  tie it to a third person first (`test_count_and_its_limits` checks both).
- Open: on a phone with many numbers nobody is tied to, most "exactly N" claims about two people
  wait. Under rule 2d accepted messages never carry "at most N", so only a link, a rejected link or
  an override settles that one; "exactly N" is also settled by accepting the N and dismissing the
  rest. A short code (22000) counts as such a number. The v5 phones were not imported afresh for
  this change; the overseer runs that replay on the last joined commit. An app
  call that the phone's own call log also holds is two records, so an "exactly one call" waits on it.
  Left open here and closed in count 1.6.15 (2027-01-01-the-phones-own-number-as-a-side.md): a claim
  about the phone's own number that nobody is tied to, where a record leaves that side blank.
- Affects: capabilities (fewer wrong "supported", more "unproven"), customer-facing claims (none
  changed)
- Status doc: pending: in the row on deterministic checks, after "a call that may fit with a number
  tied to no one keeps it open (time check 1.5.0, #304)", add "; a message or call that such a
  number may put between the two sides holds an "exactly" count open, and an "at most" count it
  could take past its number (count 1.6.14)"; set count 1.6.14, absence 1.4.11, report 0.65.1,
  citation tracer 0.21.1.
