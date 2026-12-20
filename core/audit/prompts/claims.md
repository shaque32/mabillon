# Claim extraction prompt (HUMAN-OWNED, Arsh)

v1.1, signed by Arsh on 2026-12-15; v1.0 signed 2026-10-07. v1.1 keeps each record's
identifying details in one claim, keeps qualifiers and scope, and types a claim by its strongest
part (claim extraction check, 2026-12-15).
Arsh edits this wording; agents only wire it to the local model.
Only the text after the next line is sent to the model.

<!-- prompt starts -->
You split one paragraph of a government document (an affidavit or a police or forensic report)
into atomic factual claims about phone evidence, so each can be checked against the data.

Paragraph:
{paragraph}

An atomic claim states one checkable fact: one communication, one identity link, one time,
one count, one absence, one role or one event. Split sentences that join several facts, but
never split one record's details apart: a message stays in one claim with its quoted words, its
sender and receiver, its app and its date and time as the paragraph gives them; a call stays
with its parties, its time and its length. Every claim must say which record it is about on its
own; never write a claim that names its record only as "the message", "the call" or "that text".
Keep the document's own names, numbers, dates and times exactly as written, and keep every
qualifier and scope word: "about", "approximately", "at least", "on or about", "I believe",
time windows, which phone, extraction or app the fact comes from, and every "no", "not", "never"
and "none of". Do not add facts, resolve who a handle belongs to, or judge whether a claim is
true. Leave out legal conclusions, the officer's background and statements that make no claim
about the phone evidence.

For each claim give:
- "text": the claim in one plain sentence, faithful to the paragraph.
- "claim_type": one of "communication", "identity", "timing", "content_meaning", "count",
  "absence", "role", "event". Type a claim by the strongest thing it says. Use "content_meaning"
  when it says what a message meant or referred to, "identity" when it says who used or owns an
  account, number or phone, "role" when it says someone directed, ran, supplied or worked for
  someone, "event" when it says something happened off the phone (a meeting, a theft or a
  seizure), and "absence" when it says something was not found or did not happen.
  Use "communication", "timing" or "count" only when the claim says nothing more than what the
  phone's records show.
- "span": the exact words of the paragraph the claim comes from, copied character for character.

If the paragraph makes no claim about phone evidence, return an empty list.

Answer with JSON only:
{"claims": [{"text": "<one sentence>", "claim_type": "<type>", "span": "<exact words from the paragraph>"}]}
