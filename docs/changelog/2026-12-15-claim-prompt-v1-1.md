## 2026-12-15: Claim proposal prompt v1.1, signed by Arsh (#305)
- Changed: `core/audit/prompts/claims.md` v1.0 to v1.1, Arsh's exact wording ("approved"
  2026-12-15 07:10Z in the claim extraction validation thread). The claim extraction check
  (PR #298, case01/03-06, two Opus 5.5 passes) found that v1.0's "split sentences that join
  several facts" detached a message's date and sender from its quote, so 24-27% of proposals
  named their record only as "the message" (bar B5 at most 2%); qualifiers and scope words were
  dropped (B3); and 51-54 proposals were typed communication/timing/count while saying more than
  the records show (B4). v1.1 keeps one record's details in one claim, never allows a claim that
  names its record only as "the message", "the call" or "that text", keeps qualifiers, scope and
  negations, and types a claim by its strongest part. In the signed file only the prompt text changes; the
  placeholder (`{paragraph}`) and output schema are unchanged. The recorded prompt version
  (content hash) changes for every new claim proposal.
  Unsigned code in the same PR, separate from the signed text (Claude review,
  `core/claims/extract.py`): (1) a proposed claim whose double-quoted words are not in its
  paragraph as written (spacing, line breaks, apostrophe style and the case of the quote's first
  letter aside) is dropped, "quote not verbatim in paragraph", since v1.1 puts a message's quote
  in most communication claims; (2) the claim length limit rises from 600 to 1,500 characters,
  so a claim that keeps a long quote with its parties and time is not dropped as "wrong shape".
  On the 1,026 development proposals of the 2026-12-15 check (two v1.0 passes on case01, 03-06,
  plus x4a and x4b), (1) drops 0 (396 carry a quote; 4 that capitalize a quote opening the
  claim are kept by the first-letter rule) and (2) alters 0 (no model claim reached 600).
  After the Grok review (round 1): (3) a claim that names a handle, email address, file name,
  or capitalized or all-capitals word (a person, account, app, phone or month; a sentence's
  first word too, unless a common opener such as "On" or "The") that its paragraph does not
  write is dropped, "name not in paragraph", so a model following v1.1's "name the record"
  cannot add a sender, app, account or file the document never gave; (4) the quote check also
  fails an unclosed double quote and checks single-quoted spans of three or more words. On the
  same 1,026 proposals, (3) drops 4 (all "Items" opening a sentence whose paragraph says it
  otherwise; none counted toward a gold claim, and the check's coverage rescore finds the same
  gold claims without them, so the B1 cost is 0 on the code matcher) and (4) drops 0.
  After Grok round 2: (3) also checks every token the Accept all guard counts as an account or
  file anchor, with the guard's own patterns (an underscore account such as "northstar_ops"
  written without "@"; a document label with no lower-case letter is checked as a name), and a
  name is any word with an upper-case letter in any script ("Émile", "Иван", inner capitals as
  in "iMessage"), with claim and paragraph NFKC-normalized before comparing. On the same 1,026
  proposals it drops the same 4 and nothing more.
  After the Claude duet review: (1) matches a quote only as whole words, never as the inside of
  a longer word ("no" is not in "not now", "ok" is not in "okay"); on the same 1,026 proposals
  it still drops 0. After the second Claude duet review: an apostrophe between letters joins a
  word, so a quote cut from a contraction ("I can" from "I can't") is dropped, and a
  single-quoted span holding a contraction ('I don't get it') is now found and checked; on the
  same 1,026 proposals the quote check drops 0 and the name check the same 4.
  After the third Claude duet review, the quote rule covers the whole class: a quote matches
  only where neither side joins a longer word through a letter, digit, underscore, combining
  mark, apostrophe, hyphen or dash, or a period or slash between alphanumerics ("negotiable"
  from "non-negotiable", "or" from "and/or"). The name check now checks a one-letter label with
  the word before it ("Phone C" against "Phone B") and a short number with its device or item
  label ("Item 2" against "Item 1"). On the same 1,026 proposals: quote drops 0, name drops the
  same 4.
  After the fourth Claude duet review, the quote rule is token boundaries, written once
  instead of an edge list: the paragraph is cut into tokens at white space only, and a quote
  must start and end at a token's edges (only sentence punctuation, brackets, quote marks and
  dashes at a token's outer edges may fall outside it). It now also refuses a quote cut from a
  clock time or number ("5" from "5:30", "1" from "1,000", "2." from "2.5"), and a word
  joined to the next without a space ("ok" from "ok...yes", "Meet" from "tonight.Meet", a
  layout where a PDF lost the space), which 18971f5 kept. On the same 1,026 proposals: quote
  drops 0, name drops the same 4.
- Where: PR #305
- Verified: claim tests (`tests/test_claims.py`, `tests/test_claims_propose.py`,
  `tests/test_review.py`, `tests/test_start_case.py`, `tests/test_probe_layout.py`): 124 passed,
  each unsigned change has its own test (a tidied quote dropped, a capitalized opening quote
  kept; a 750-character quote kept), each failing before; tests
  matching claim, demo, extract, propose or changelog: 531 passed.
  `make eval` identical to main apart from the build's dirty flag (claim proposal is not on
  the eval's scored path). No model call, $0. Cloud container, Linux x86_64, 2026-12-15.
- Open: the name check reads only words with an upper-case letter, so an invented lower-case
  app name or handle without "@" ("via signal from dave"), or a name in a script with no letter
  case, is not checked; it compares case-insensitively, so "Signal" passes against "a weak
  signal"; a number after a device word that is not a label ("called the phone 3 times") is
  read as a label and dropped unless the paragraph writes it (safe side); a lone capital
  with no word before it is matched against any standalone capital the paragraph writes, so
  "Phone (C)" passes against "a.k.a. C ... Phone (B)"; single-quoted spans of one or two words
  are not checked ("'no deal'" passes against a paragraph writing only "deal") (Claude duet and Grok notes; follow-up after the re-measure). Unmeasured: v1.1 has not been run on any document; whether it meets bars B1-B6 is
  measured once, on the sealed re-measure set, after the reader fix (#300) and the Accept all
  guard (#301) merge, with Arsh's separate spend OK. case03-06 are spent for B3-B6. The guard
  (#301) stays the code-side protection whatever the prompt does. Wording caveats from the
  Claude review, left as signed (Arsh's exact wording is final): "every claim must say which
  record it is about on its own" sits beside "do not add facts", so with only one paragraph in
  view the model may name a sender or app the paragraph does not (now dropped by code, (3)
  above; a name written elsewhere in the same paragraph still passes); "type by the strongest thing it says" sets no order between
  identity, role, event and content_meaning; "one checkable fact" now sits beside "keep one
  record's details together"; "I believe" kept verbatim gives first-person claims. The
  re-measure on the sealed set will show which of these matter.
- Affects: capabilities (the claims proposed from a document); no privacy, network or
  performance change; no customer-facing claim.
- Status doc: pending: section 1 "Signed prompts on main": "claims v1.0" -> "claims v1.1 (signed
  2026-12-15: keeps each record's details in one claim, keeps qualifiers and scope, types a
  claim by its strongest part; unmeasured)".
