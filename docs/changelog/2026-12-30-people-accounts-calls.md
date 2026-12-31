## 2026-12-30: Checks read people, accounts and calls as the records hold them (#411)
- Changed: faults the 2026-12-30 bug hunt found in who wrote a message, which account is whose, and
  which call a claim means.
  Accounts: a message from a phone with no confirmed user no longer contradicts "X wrote it". An
  account with two confirmed users never shows which of them wrote or called; the check names both
  and stays open, unless the person's own accounts give the same answer alone. Being among those who
  received a message does not show that the person sent it. A name shown with no
  identifier is one account for each chat, printed "(shown by name only)", and one confirmed link
  covers that account alone; records in no chat, such as calls, that show one name on one app of one
  file are one account, and the People page and the report say how many a link covers ("all 7 calls
  that WhatsApp in item1.xlsx shows only as "Alex""). When the case holds another account on that
  app under that name, not confirmed as the same person's, such a link settles nothing. A phone number with and without its country code, two kinds of id on
  one app, two addresses on a phone's own messages, and two usernames no one file holds together are
  neither "the same account" nor "different". A handle that is an account's own identifier
  ("@dp_garage") now finds it.
  Calls: when the claim names no app, the caller and call-length checks look at calls on every app
  and in every phone's log before they contradict a claim or say "every call between them", and name
  a call that may be the one claimed. A call of the wrong length on the day claimed contradicts it
  (signed policy P1) even when a call of the claimed length exists on another day; one on the same day
  as a stated clock time keeps it open. When the claim names no app, a call with a number nobody is
  tied to keeps it open on any app, and a call with no recorded length on another app never shows who
  called when the claim states a length.
  Messages: one with the claimed words from a number nobody is tied to, or in another phone's log,
  keeps a claim from being contradicted by a copy on another day, and is named, unless an expert
  rejected that link. So does a message or a call from such a number when the claim writes a party by
  a name the export shows and the case has no such person: that name may be on another number too. A
  user id or "@name" is that account alone, and so is a number on a phone app's calls; an account
  that shows a name is read as the name elsewhere, even where the claim writes its number. "A text
  message" may be stored as SMS, MMS, RCS or iMessage. A quote of emoji alone is searched.
  Counts: "no more than", "no fewer than", "or more" and like bounds are read as written, and the
  number in a phone's name or number ("Item 1", "iPhone 14") is no count.
  Lines: "None found" is no longer said when a message or call with only a missing side is there;
  the time check names the app it searched; "other explanations" counts call-log calls that name one
  side.
  New: `core/audit/checks/_elsewhere.py`, `core/audit/channels.py`. Versions: report 0.61.0, filler
  44, testability 0.7.0, quote check 1.2.2, other explanations 1.2.6, retriever 0.4.3, sender 1.4.8,
  time 1.6.11, count 1.6.10, absence 1.4.7, caller 1.2.8, weekday 1.2.9, nearest record 1.1.7,
  same_account 1.0.8, contact 1.1.4.
- Where: PR #411
- Verified: `tests/test_people_accounts_calls.py` (151 tests, each fault beside a neighbour that
  must stay decided). Free replay (no model call, cloud container, 2026-12-30): 663 stored claims
  and 181 signed ones, no verdict moved. Made-up message and call logs compared with an answer
  worked out from the raw rows (1,200 logs, two
  seeds): 0 wrong verdicts. Two fresh sessions tried
  to break it, twice; every wrong verdict they found has a test.
- Open: for after v6, none seen to give a wrong verdict: when one account of a phone has two confirmed
  users, the phone's other accounts lose their tie too; an app call that came in on the other side's
  second number is read as placed by its caller, where the call log's own is not, so such a claim can
  be supported where the same row in the call log leaves it unproven; a quote that is
  only a skin tone or keycap mark is found inside an emoji.
  A claim about a phone whose own number has two confirmed users stays unproven. A message the
  owner sent the other way round still holds the time check's fail. "At most" and "no contact" can
  pass without naming messages from a number nobody is tied to, as before. Two usernames in one file
  read as two accounts. Two people a phone shows by one name
  only in its calls are read as one account. A call claim that names a party by the name shown on a
  phone app's account, where the model gives that account, is read as its number.
- Affects: capabilities (fewer wrong "supported" and wrong "contradicted"; some plain wordings are
  now tested).
- Status doc: pending: section 2, other versions: the numbers above. Filler 44: a phone's name or
  number is no count; bounds such as "no more than" are read; "a text message" is any phone message
  service. Checks: a claim that names no app is checked against calls on every app; an account two
  people use decides nothing between them; an account shown by name only is one account per chat.
