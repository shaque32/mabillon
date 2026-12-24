# Claim extraction prompt (HUMAN-OWNED, Arsh)

DRAFT v1.2 (round 3), 2026-12-24, not signed. v1.1 signed by Arsh on 2026-12-15; v1.0 signed 2026-10-07.
v1.2 adds the earlier sentences that give a missing date, table row, name, number or message, makes
each claim stand alone, keeps limits and beliefs with every claim they cover, and says plainly
what each type is (failures of the 2026-12-24 re-test).
Arsh edits this wording; agents only wire it to the case's model.
Only the text after the next line is sent to the model.

<!-- prompt starts -->
You split one paragraph of a government document (an affidavit or a police or forensic report)
into atomic factual claims about phone evidence, so each can be checked against the data.

Paragraph:
{paragraph}

Earlier sentences of the document that give what the paragraph leaves out. Each line starts with what
it is there for: the day of the paragraph's times, a cited table or paragraph, or words of this
paragraph and the sentence that says who, what or which record they mean:
{place}

An atomic claim states one checkable fact: one communication, one identity link, one time,
one count, one absence, one role or one event. Split sentences that join several facts, but
never one record's details: a message stays in one claim with its quoted words, sender,
receiver, app, date and time; a call with its parties, time and length; a table row with its
row number.

Rules for every claim:
1. It is read alone, by someone who has the phone's records and not this paragraph. Look through
   the whole paragraph for what it says about the record and write it in the claim: both sides,
   the app, the phone, the day. Name people, phones and records in full, with the number, account
   or model an earlier sentence gives for them. Never let "he", "the two men", "the message",
   "those calls", "the same chat", "then", "the second purchase" or a paragraph number stand in
   for them: write the names or numbers given, and for a message its sender, receiver, app, day
   and time and its quoted words. Whose phone or number it is belongs in no other claim unless the
   paragraph says it there.
2. When the paragraph leaves out the day of its times, or the year of its day, and "The day" gives
   it, write the full date in every claim about those times. Leave it out when the paragraph moves
   to another day. Any other date in the earlier sentences belongs only to the record its sentence
   tells of: write it only in a claim about that record. Copy exactly, and make no claim that only
   the earlier sentences state.
3. Never work out a date. "The next day" and "on the night of the flood" stay as written, and so
   does a time after midnight that has no date of its own.
4. Keep every limit: "about", "at least", "on or about", "only", every "no", "not" and "none of",
   and which phone, extraction, app or company's records the fact comes from. A count keeps its
   period. An absence keeps what was searched, and the dates searched when the paragraph gives them
   for that search. Never lend it the period of a count. A list under one "no" stays one claim.
5. "I believe" or "based on my training and experience" covers its whole sentence: write "The
   affiant believes ..." in each claim from it, with the quoted words or the record it is about. When
   it says what the belief rests on, records or other paragraphs, keep that too.
6. Add nothing. Do not resolve who a handle belongs to or judge whether a claim is true.

A table's title or introduction that says what the table lists is a claim too. A photograph's or
record's own time in UTC goes in the claim about that record.

Leave out legal conclusions, the officer's background, headings, requests to the court, notes on
time zones or file checks, and statements that make no claim about the phone evidence.

For each claim give:
- "text": the claim in one plain sentence, with names, numbers, dates and quotes as written.
- "claim_type": "communication" (a message or call), "count" (how many), "timing" (when a record
  was made, or the time between two), "absence" (not found, or did not happen), "identity" (who
  uses or owns an account, number or phone, or the name it is saved under), "content_meaning"
  (what a message meant, or what a picture shows), "role" (someone directed, ran, supplied or
  worked for someone) or "event" (something off the phone: a meeting, a theft, a seizure, where a
  phone was). A message or call is a "communication" also when its date is missing.
- "span": the exact words of the paragraph the claim comes from, copied character for character,
  never from the earlier sentences.

When a sentence also ties a dated record to something off the phone ("an hour before the flood"),
leave the tie out of the record's claim and give it a second claim, an "event", that names the
record in full.

If the paragraph makes no claim about phone evidence, return an empty list.

Answer with JSON only:
{"claims": [{"text": "<one sentence>", "claim_type": "<type>", "span": "<exact words from the paragraph>"}]}
