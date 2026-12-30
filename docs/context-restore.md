# Context Restore

The expert pastes the messages a government exhibit quotes. Mabillon finds each one in the imported
extraction and shows it in its own conversation. Code finds and verifies every match; no model
decides one. Screenshot OCR is not part of this version: the expert types or pastes the text.

On the review screen: **Exhibits** (`/exhibits`) to add one. A typed line that is only a name or a
time is asked about before the exhibit is saved. Open an exhibit (`/exhibit`) to see its messages
in their conversations, with the ones it leaves out, and the lines that need a look first; the
exhibit's text can be corrected there, which searches again. Open a line (`/exhibit/match`) for that
line alone.

## How a quoted message is found (`core/restore/match.py`, matcher 1.2.0)

1. The exhibit is split into quoted messages: one per line, or one per paragraph (blank line
   between messages) when a message runs over several lines.
2. For each, Mabillon searches the text of every imported message:
   - the quote as pasted; if nothing matches, the text after a label the exhibit printed in front
     of it (`3/12/2026 4:15 PM PETROV: ...`), at least two words; then the same without a closing
     period or comma. Wrapping quotation marks are set aside;
   - a label may also be the line or lines above the message, when they hold only a time or date
     and a name (`Petrov 8:03 PM`). Last, the same without a time printed after the message
     (`need 2 more by friday 8:03 PM`), which counts only where the phone's message ends there too;
   - exact (character for character), then tolerant (letter case, spacing and line breaks,
     quote and dash styles, Unicode form), then Cyrillic-Latin transliteration, which counts only
     when one side is written in Cyrillic. The first that finds anything decides.
   - An ellipsis means the exhibit left words out. Each piece must be found, in order, in the
     same message, and the screen shows the words that were left out.
3. Every match is checked again from the stored message body before it is stored: the paired
   spans must agree under the method's own rule, start and end on word boundaries, and cut no
   number short: "need 2" is not found in "need 2.5 kilos" or "need 2 1/2", nor "500" in
   "$500", nor "6 kilos" in "5-6 kilos", nor "500" in "1 500".
   A long number may be quoted without its first or last groups, with seven digits or more of it
   ("612 345 678" in "+34 612 345 678"). A match
   that fails is dropped and counted in the audit log, never shown; one refused only for cutting a number short is not counted there, and its
   message is shown under "Not found" as holding other symbols or numbers.
   Where a message holds the whole line but for a number, the line is not found by only the words
   after its colon, dash or bracket, in any message. Numbers are compared as written, after spacing
   and quotation marks ("1,500" is not "1500", nor "3)" "4)"); the time and date of a printed label
   are not compared. Nor is it found by them in a message that has another number right in front of
   them ("2) call me" in "at 7, call me"); only that message is left out.

**The count.** "2 of 2 quoted messages found" (`tally` in `core/restore/store.py`) is one count,
used by the Exhibits page, the exhibit's page, the report and the request letter. A line or
paragraph that is only a name in the case, a time, or one word printed beside them is not counted
as a quoted message, unless it is the whole text of a message found. A short real
message can read like that ("Meet 7:30?"), so the draft request tells counsel how many parts are not
counted. Each is still listed, as "not
counted". A name the case does not hold, alone on its line, still counts as a quoted message not
found.

Text beside a match that is more than a time and a known name in front of it (a time after the
words, or a name or words the case does not hold) may be part of what the exhibit quotes: "meet me
at 8:03 PM" matches a message "meet me at". The match counts as found, and the count and the match
both say that the match does not cover that text and that Mabillon cannot tell which it is. An
exhibit whose search is out of date shows no count until it is searched again.

A line not found word for word, whose words are in a message with other punctuation (or that has
one stray quotation mark), is not counted as found. Its emoji, currency signs, percent signs and
numbers must be the same: "$500" is never "€500" with other punctuation. The exhibit's section says
so and names the message, and the request letter does not list the line as not located. A bracketed note in the
letter counts such lines for counsel, and names each exhibit that prints words or a time beside a
quote that were not compared, so counsel can ask for those too. `reworded` in
`core/selection/audit.py` decides this for both, with the lookup the Selection audit uses.

A line whose words are only in messages with another emoji, sign or number is not found, and the
request letter lists it as not located. The exhibit's section shows those messages under it, so
the expert can check the line against the exhibit.

Every match shows how it was found, what the tolerant step set aside, the exhibit text that was
not compared (a printed time or sender), the words the exhibit left out, and whether the message
continues past the quoted words. All matches are listed, up to 25; text found more often than that
is too common to place on its own.

## What is shown

- The matched message in its conversation: in view the messages sent close together around it (no
  pause longer than an hour, at most 20 on either side), older and newer ones in folds. The
  conversation reads in the phone's local time (derived from UTC and the phone's time zone, never
  from the offset a report printed). "For the record" at the end has each message's row, its UTC
  time (observed), the time exactly as the report printed it, the sender, the direction and the
  tier. The match itself is tier derived.
- Related threads between the same participants, on any phone: identifiers compared as the
  sources show them (phone numbers by their digits), plus identity links an expert confirmed. A
  thread on another phone needs two shared identifiers (the page says so when it lists none), so
  the other phone's owner alone does not make every thread there related, and an account and the
  person confirmed behind it count as one. "For the record" shows their messages from the same
  days.

## Not found

A quoted message that is not found says what was searched: each source, its coverage (curated
report or full extraction), its message count and dates, and the methods tried. It never says the
message does not exist. Only message text is searched, not translations, attachments, call logs,
contacts or images.

## Request for the full extraction (`core/report/letter.py`)

The selection audit ([selection-audit.md](selection-audit.md)) shows each quoted message of an
exhibit in its own exchange, with the messages around it the exhibit left out.

When any evidence source is a curated report or of unknown coverage, the report's Selection audit
section ends with, and the screen's **Request letter** page carries (to save as a Word document or
as text), a draft request for each
phone's full extraction, the extraction summary, how the report was produced from it, and the
examiner's notes. It lists each report with its device, extraction type, tool, extraction date
and SHA-256, and any exhibit whose quoted messages were not located. Only a curated report is said
to hold what an examiner chose; a file that does not state its coverage is said not to state it,
and the request leaves out what was already produced. An exhibit whose search is out of date is
named in a bracketed note instead of counted. Bracketed fields are for counsel. It is a draft, not legal advice, and Mabillon never sends it anywhere.

## Storage

`exhibits` keeps the pasted text exactly, with its SHA-256; adding or removing one is an expert
action in the audit log. `exhibit_excerpts` and `exhibit_matches` are derived and rewritten when
the expert searches again (the screen says when a new import or matcher version makes them out of
date). Context Restore never touches claims, evidence or verdicts.
