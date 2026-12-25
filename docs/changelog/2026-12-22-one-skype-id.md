## 2026-12-22: A Skype id written with and without "8:" is one id
- Changed: `norm_identifier` in `core/audit/checks/_common.py` reads "8:live:.cid.1a2b" and
  "live:.cid.1a2b" on Skype as one id. Versions: absence 1.4.1, caller 1.2.2, count 1.6.4,
  same_account 1.0.3, sender 1.4.3, time 1.6.3, weekday 1.2.3, alternatives 1.2.3, filler 34,
  retriever 0.4.1.
  - One store of a phone writes the id with Skype's own "8:" (a user) before it and another without. A
    display name on both was then two accounts, so its party was never resolved and the claim stayed
    untested. The same split let the same_account check fail on one account, and let a count or an
    absence that names one spelling miss a call kept under the other.
  - Only "8:" right before "live:", on Skype alone. "8:alice", group ids ("19:") and Teams ids are
    compared whole, as before. No account rows are merged, no identity link is made, and the
    check's detail names both stored spellings.
  - The records listed for the expert follow the same rule (`core/audit/retrieval.py`), so a check never
    rests on a call kept under the spelling the claim does not name without that call being listed.
    The related threads of Restore context do too (`core/restore/view.py`).
- Where: PR #394
- Verified: tests/checks/test_skype_ids.py. 1,500 random call logs (both spellings, calls kept twice,
  missing sides, directions and times): each check answers as it does when every row has one
  spelling, and none is wrong against a separate count of the raw rows. Free replay (no model call,
  cloud container, 2026-12-22) on 663 claims: 2 more claims' time ranges now pass on the calls they
  name (one keyed Supported, one Contradicted); both stay Unproven, 0 verdicts change, 0 false.
  These phones shaped the change, so this is regression evidence.
- Open: Microsoft documents "8:" as the mark before a user's id ("8:orgid:", "8:acs:") and "4:" before a
  phone number (learn.microsoft.com/azure/communication-services/concepts/identifiers), but names no
  "8:live:". That part rests on one test phone, whose two spellings carry the same names and calls.
  Facebook Messenger ids that differ by "PR:" and "EPR:", and a GroupMe name on two numeric ids, stay apart,
  because nothing shows they are one account.
- Affects: capabilities (claims naming a Skype contact by display name can be tested); no privacy or
  performance change; no customer-facing claim change.
- Status doc: pending: section 2, the check versions above and filler 34 "a Skype id with and without
  its 8: prefix is one id", and retriever 0.4.1.
