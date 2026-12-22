## 2026-12-22: A number or e-mail address saved in a contact list is looked up
- Changed: filler 32 to 33 (`core/audit/saved_contact.py`, new, and `_saved_contact` in
  `core/audit/assumption_filler.py`), contact check 1.0.0 to 1.1.0, and the `contact_entry` template,
  which now takes one account or, from code only, the one number or address the claim writes.
  - 'The TARGET PHONE's contacts list saves (919) 555-0142 under the name "Kay R"' was left untested
    when nothing but the contact list held the number, because no account of the case did. It is now
    read when the whole sentence is one of a closed list, with the phone written, the name in quotes,
    and one to three numbers or e-mail addresses. Each one is its own contact row.
  - The check passes only on a contact row of that phone with exactly that name and that number (its
    separators and a North American +1 aside) or address (its case aside). It never fails: a contact not found is not
    evidence that none existed. It no longer reads a contact the source files under another phone.
  - A claim that one entry holds several values keeps a core event for the examiner, as the case
    keeps one row for each value.
- Where: local only (until the v6 tag); built on the "no contact of any kind" change of the same date
- Verified: tests/test_fill_saved_contact.py. 1,500 random contact lists (two phones, doubled rows,
  blank names and values, other spellings): 0 answers differ from a separate count of the raw rows.
  Free replay (no model call, cloud container, 2026-12-22) on 663 claims: 5 more claims tested, 4
  with the contact found (key: Supported) and 1 not found (key: Contradicted); 0 verdicts change, 0
  false. These phones shaped the change, so this is regression evidence.
- Open: identity claims only, so each still waits for an examiner to accept the contact shown. An
  app's own contact list ("Telegram contacts") is not read, as contact rows do not say which app they
  came from; nor is any other country's code left out.
- Affects: capabilities (such claims are tested and show the contact row); no privacy or performance
  change; no customer-facing claim change.
- Status doc: pending: section 2, filler 33 and contact check 1.1.0 "a number or e-mail address that is
  only in a contact list is looked up by the name the claim quotes; an examiner still accepts it".
