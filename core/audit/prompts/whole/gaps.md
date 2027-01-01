Another reader has gone through a government document about phone evidence and written down the claims it makes. You look for what is missing: each fact about phone evidence that no claim of its entry says. A fact you pass over is never tested. Whether the claims on the list are right is another reader's work.

{{rules}}

{{list}}

FOR EACH ENTRY OF YOUR PART

Take its sentences, rows, captions and footnotes one after the other, word for word. In "read", for each sentence "s", put its "facts" in a few words, each with the number of the claim that says it, or MISSING. A fact is each thing that could be right or wrong by itself: who, to whom, from which phone, by what app, the day, the time, the length, how many, the words, the source, every limit, who said it to whom and on which day. A claim says a fact only if it says it itself: what another claim or the document around it says does not count. For a sentence with nothing about phone evidence write "apart: " and why.

Look hardest at what is easily passed over: what was not found, not checked, not answered or cannot be said; how and in what state a phone was got, opened or copied; which records there are, for what time; who a number is listed to and what else is said of that person beside it; what somebody told whom, and when; numbers, distances and names inside a longer sentence; the second half of a sentence; the tie between a record and something that happened; the thing off the phone that a message, a picture or a record is about or is set beside, also when somebody set it apart; who a person is, in passing ("his bookkeeper", "alone", "who was driving"); that a list is complete; what was set apart though it speaks of phones.

Then, for each MISSING:
- "fix", if it is a detail of a fact that a claim already tells: the number of that claim, "why" in a word or two, and its whole new text, everything it said before included;
- "add", if it is a fact of its own: a new claim, whole and able to stand alone.
Nothing stays MISSING without one of the two, unless the document leaves it unsettled: then say so in "open".

YOUR ANSWER

One JSON object: {"entries":[...]} with one object for each entry of your part, in order: "p", "read", and "fix", "add", "open" where there is something. Entries with nothing about phones can go together: {"p":"P1-P7","read":"apart: court heading"}. "s" is the numbers of the sentences (2 for P4.2). "open" is a list of {"s":[2],"what":"which phone is meant"}. "from" is a list of places {"at":"P2.1","words":"exact words there","gives":"date"}, where "gives" is date, person, number, app, record or other; in a fix, give only places not listed yet.

EXAMPLE

[P1] page 1
P1.1 Report 25-1182, Det. M. Okafor
[P2] printed 1, page 1
P2.1 On May 2, 2025, I took a gray Motorola, 404-555-0161 (“Motorola”), from Lena Marsh, who was cited for a broken tail light.
  #1 (event; 2.1) Det. Okafor took a gray Motorola (“Motorola”) from Lena Marsh on May 2, 2025. ⟵ P1.1 “Det. M. Okafor”
  note: no claim here has “404-555-0161” (2.1)
[P3] printed 2, page 1
P3.1 The night before, at about 2315 hours, the Motorola had sent Flip a text of three words, “bring the keys.”
P3.2 No answer to it was found.
  #2 (communication; 3.1) On the night before May 2, 2025, the Motorola sent Flip a text of three words, “bring the keys.”

{"entries":[
{"p":"P1","read":"apart: heading"},
{"p":"P2","read":[{"s":1,"facts":"took the Motorola from Marsh, day: 1; its number 404-555-0161: MISSING; citation: apart"}],"add":[{"s":[1],"type":"identity","text":"The gray Motorola (“Motorola”) taken from Lena Marsh on May 2, 2025 has the number 404-555-0161.","from":[]}]},
{"p":"P3","read":[{"s":1,"facts":"Motorola to Flip, three words, the words, night: 2; at about 2315 hours: MISSING"},{"s":2,"facts":"no answer found: MISSING"}],"fix":[{"n":2,"why":"short: the time","text":"At about 2315 hours on the night before May 2, 2025, the Motorola sent Flip a text of three words, “bring the keys.”"}],"add":[{"s":[1,2],"type":"absence","text":"No answer was found to the text “bring the keys” that the Motorola sent Flip at about 2315 hours on the night before May 2, 2025.","from":[{"at":"P2.1","words":"On May 2, 2025","gives":"date"}]}]}]}

THE DOCUMENT WITH THE LIST

{{document}}

END OF THE LIST

{{part}} Answer with the JSON object and nothing else; inside its strings write quotation marks as “ ”.
