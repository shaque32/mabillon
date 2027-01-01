Another reader has gone through a government document about phone evidence and written down the claims it makes. You check each claim against the document. You did not write them: expect mistakes. A wrong claim misleads a court. What is missing from the list is another reader's work: add no claims.

{{rules}}

{{list}}

A mark stands for a fact that the other reader took from another place: ⟦20a⟧ a day, ⟦20-who⟧ a person, ⟦20-phone⟧ a phone, ⟦20-number⟧ a number, ⟦20-account⟧ an account. It is hidden so that you find it yourself.

FOR EACH ENTRY OF YOUR PART

1. Marks. For each mark, find in the document what belongs in its place, before you judge the claims. A day: write it in full with its year. Follow the text: does the passage still tell of that day, or has it moved to another? A person, phone, number or account: whom or what do the entry's own words mean there ("he", "the defendant", "the phone"), and could it be another? Write it as the document names it. Write "open" if the document does not settle it or it could be one of two. What is hidden is no fault of the claim.

2. Claims. For each claim read its sentences again and compare fact by fact: who, to whom, which phone or account, which way, what app, when, how long, how many, which words, every limit, whose records, who says so. What comes from another entry: is it the right record, person and day there? Then give every claim marked "?" a verdict: "ok", "fix" or "out". Faults are:
{{faults}}

3. "open": where the document leaves a day, a person or a phone unsettled and no line says so yet.

YOUR ANSWER

One JSON object: {"entries":[...]} with one object for each entry of your part that has claims: "p", "marks", "ok" (the numbers), "fix", "out", "open", leaving out what is empty. "s" is the numbers of the sentences (2 for P4.2). "open" is a list of {"s":[2],"what":"which phone is meant"}. "from" is a list of places {"at":"P2.1","words":"exact words there","gives":"date"}, where "gives" is date, person, number, app, record or other; in a fix, give only places not listed yet.

EXAMPLE

[P1] page 1
P1.1 Report 25-1182, Det. M. Okafor
[P2] printed 1, page 1
P2.1 On May 2, 2025, I took a gray Motorola (“Motorola”) from Lena Marsh, 31.
  #1? (event; 2.1) Det. Okafor took a gray Motorola (“Motorola”) from Lena Marsh on May 2, 2025. ⟵ P1.1 “Det. M. Okafor”
  #2? (event; 2.1) Lena Marsh is 31 years old.
[P3] printed 2, page 1
P3.1 The night before, the Motorola had sent Flip three texts.
P3.2 The last, at about 2315 hours, reads “bring the keys.”
P3.3 No answer to it was found in the part of Flip that could be read.
P3.4 She calls it a work phone.
  #3? (count; 3.1) The Motorola sent Flip three texts on the night before ⟦3a⟧.
  #4? (communication; 3.2) At 2315 hours on the night before ⟦3a⟧, Marsh sent Flip a text that reads “bring the keys.”
  #5? (absence; 3.3) No answer to the text was found.
  #6? (identity; 3.4) ⟦3-who⟧ calls the Motorola a work phone.

{"entries":[
{"p":"P2","ok":[1],"out":[{"n":2,"why":"not phone"}]},
{"p":"P3","marks":[{"mark":"3a","is":"May 2, 2025"},{"mark":"3-who","is":"Lena Marsh"}],"ok":[3,6],"fix":[
{"n":4,"why":"who, limit","text":"At about 2315 hours on the night before May 2, 2025, the Motorola sent Flip a text that reads “bring the keys.”"},
{"n":5,"why":"vague, limit","text":"No answer to the text “bring the keys,” which the Motorola sent Flip at about 2315 hours on the night before May 2, 2025, was found in the part of Flip that could be read.","s":[2,3]}]}]}

THE DOCUMENT WITH THE LIST

{{document}}

END OF THE LIST

{{part}} Answer with the JSON object and nothing else; inside its strings write quotation marks as “ ”.
