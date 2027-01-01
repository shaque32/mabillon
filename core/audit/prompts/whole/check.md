Readers have gone through a government document about phone evidence, written down the claims it makes, and changed and added some. You check that list against the document, entry by entry. None of it is yours: expect mistakes and gaps. A claim that is missing is never tested; a wrong one misleads a court.

{{rules}}

{{list}}

A mark stands for a fact that another reader took from another place: ⟦20a⟧ a day, ⟦20-who⟧ a person, ⟦20-phone⟧ a phone, ⟦20-number⟧ a number, ⟦20-account⟧ an account. It is hidden so that you find it yourself.

FOR EACH ENTRY OF YOUR PART

1. Marks. For each mark, find in the document what belongs in its place. A day: write it in full with its year. Follow the text: does the passage still tell of that day, or has it moved to another? A person, phone, number or account: whom or what do the entry's own words mean there ("he", "the defendant", "the phone"), and could it be another? Write it as the document names it. Write "open" if the document does not settle it or it could be one of two. What is hidden is no fault of the claim. Where two readers did not find the same, both findings are shown and neither may stay: write the claim without them, whichever you think right.

2. Claims. Read the claim's sentences again and compare fact by fact. Every claim marked "?" gets a verdict: "ok", "fix" or "out"; the lines under it say what readers or the program found. Where a line says that a reader holding only the claim could not tell something, "ok" will not do unless the claim plainly says it: write it in, or, if the document leaves it open, say in the claim that it does, and put it under "open". The others have passed a reader, but fix or take out one that is wrong. Faults are:
{{faults}}

3. Gaps. Read every sentence and row once more, word for word, headings, captions and footnotes too, and ask of each fact about phone evidence: does a claim of this entry say it? "add" what is missing. A claim that was wrongly taken out can be added again.

4. "open": what the document leaves unsettled and no line says yet. "apart": sentences in no claim that have nothing about phone evidence, and why.

YOUR ANSWER

One JSON object: {"entries":[...]} with one object for each entry of your part that has a mark, a claim marked "?", a fault or a gap: "p", "marks", "ok" (the numbers), "fix", "out", "add", "open", "apart", leaving out what is empty. "s" is the numbers of the sentences (2 for P4.2). "from" is a list of places {"at":"P2.1","words":"exact words there","gives":"date"}, where "gives" is date, person, number, app, record or other; in a fix, give only places not listed yet.

EXAMPLE

[P1] page 1
P1.1 Report 25-1182, Det. M. Okafor
[P2] printed 1, page 1
P2.1 On May 2, 2025, I took a gray Motorola, 404-555-0161 (“Motorola”), from Lena Marsh.
  #1 (event; 2.1) Det. Okafor took a gray Motorola (“Motorola”) from Lena Marsh on May 2, 2025. ⟵ P1.1 “Det. M. Okafor”
  note: no claim here has “404-555-0161” (2.1)
[P3] printed 2, page 1
P3.1 The night before, the Motorola had sent Flip three texts.
P3.2 The last, at about 2315 hours, reads “bring the keys.”
P3.3 No answer to it was found in the part of Flip that could be read.
P3.4 She calls it a work phone.
P3.5 The messages as a whole tell me that she was the supplier.
  #2? (count; 3.1) The Motorola sent Flip three texts on the night before ⟦3a⟧.
  #3? (communication; 3.2) At about 2315 hours on the night before ⟦3a⟧, the Motorola sent Flip a text that reads “bring the keys.”
      changed by a reader for “who, limit”; it read: At 2315 hours on the night before ⟦a day⟧, Marsh sent Flip a text that reads “bring the keys.”
  #4? (absence; 3.3) No answer to the text was found.
      a reader who held only this claim could not tell: which text
  #5? (identity; 3.4) ⟦3-who⟧ calls the Motorola a work phone.
  #6? (role; 3.5) The messages as a whole tell Det. Okafor that ⟦3-who⟧ was the supplier.
      a reader who held only this claim could not tell: which messages

{"entries":[
{"p":"P2","add":[{"s":[1],"type":"identity","text":"The gray Motorola (“Motorola”) taken from Lena Marsh on May 2, 2025 has the number 404-555-0161.","from":[]}]},
{"p":"P3","marks":[{"mark":"3a","is":"May 2, 2025"},{"mark":"3-who","is":"Lena Marsh"}],"ok":[2,3,5],"fix":[{"n":4,"why":"vague, limit","text":"No answer to the text “bring the keys,” which the Motorola sent Flip at about 2315 hours on the night before May 2, 2025, was found in the part of Flip that could be read.","s":[2,3]},
{"n":6,"why":"vague","text":"The messages as a whole tell Det. Okafor that Lena Marsh was the supplier; the report does not say which messages it means; it tells of the three texts that the Motorola sent Flip on the night before May 2, 2025."}],"open":[{"s":[5],"what":"which messages are meant"}]}]}

THE DOCUMENT WITH THE LIST

{{document}}

END OF THE LIST

{{part}} Answer with the JSON object and nothing else; inside its strings write quotation marks as “ ”.
