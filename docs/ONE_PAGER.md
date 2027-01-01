# What Mabillon does and doesn't do

One page for forensic examiners. Mabillon is alpha software, tested on
synthetic cases and public test phones, never on a real case.

## In one line

Mabillon is a verification layer on top of Cellebrite and AXIOM. It checks the government's specific
claims about phone evidence against the extraction you already have. It takes the scrolling, not
the judgment.

## What it does

1. **Reads what you already have.** The government's document (an affidavit or report, as a PDF)
   and the phone extraction reports: Cellebrite Excel, PDF and UFDR, and Magnet AXIOM XML and
   Excel. Each file is opened read-only and its SHA-256 recorded. The UFDR reader is tested on
   real-format Cellebrite UFDR exports from public test phones (Reader 7.48). Other
   Cellebrite versions are not yet tested. The Cellebrite Excel and AXIOM readers are not yet
   tested on real exports.
2. **Splits the document into claims.** The case's AI proposes one claim at a time; you accept,
   edit or remove each one and add your own. The claim list is yours.
3. **Tests each claim.** Code checks what can be computed (sender, account, time and time zone,
   weekday, counts, what a source can and cannot show). A language model labels individual
   records as supporting, contradicting or neither, and every quote it gives must appear word for
   word in the record or it is thrown away.
4. **Gives each claim a status from fixed, versioned rules:** supported, contradicted or unproven,
   with the records and reasons. **The model never decides a verdict.** A claim is supported
   when you accept its evidence; a message, timing or count claim can also be supported when every
   part of it passed the code checks against the records ("Supported by the records (code checks)", with no
   model label used). A model's "contradicts" label counts only after you confirm
   it (until then the claim shows "Contradiction found, confirm to finalize"). A code check that
   fails, such as a wrong sender or a time outside the stated window, contradicts a claim
   directly, with the failed check shown.
5. **Shows you where to look.** The records behind each claim, the messages around each quote,
   gaps in the timeline, and what the document left out around a quote.
6. **Keeps a record.** Every decision goes into a hash-chained audit log under your name. The
   report lists source hashes, the rule version, the model file and prompt versions, and the
   log's last hash.

## What it doesn't do

1. **It doesn't decide for you.** No opinion, no conclusion about any person. Any opinion is
   yours, and you can override any status. To mark a claim supported, you first accept evidence for
   it.
2. **It doesn't replace your tools.** It does not extract phones, recover data, or replace
   Cellebrite, AXIOM or your own review of the source data.
3. **It doesn't treat "not found" as "did not happen".** Each search says what it covered. A
   curated report (the examiner's selection) can never show that something is absent.
4. **It doesn't link identities on its own.** Links between a number, a handle and a person stay
   proposed until you confirm them.
5. **It makes no speed or accuracy claim.** There is no accuracy figure for real cases: Mabillon has
   been measured only on synthetic cases and public test phones, and no figure is published until it
   is measured on real extractions. UFDR is tested only on Cellebrite
   Reader 7.48 exports of public test phones; Cellebrite Excel and AXIOM are not yet tested on
   real exports.

## Where your data goes

Your files and the case database stay on your computer, and the app's screen answers only that
computer. For each case you choose at setup where the AI runs. Cloud AI (Claude Opus, through
Anthropic) is recommended for an ordinary case. To use it you attest that the case's protective
order (or the court's or the government's written consent) allows it, that your client has given
informed consent, and that your Anthropic key belongs to an organization with zero data retention in
writing. Text goes out one question at a time, and each request is logged before it is sent. A case
you mark as concerning sexual material or conduct involving a minor, or someone presented as one, or
where neither the order nor written consent allows cloud AI, runs its AI on your computer. Only a
cloud model setup that passed Mabillon's stance test can be used, and the report says which model
ran. Cases can be encrypted with a passphrase.

## Getting help

- **Support:** support@getmabillon.com. It is also on the **Help** tab in the app.
- **Bug report:** on the Help tab, save the bug report and attach it to your email. It holds
  Mabillon's versions, your computer's system and model setup and recent errors, with no case data:
  no case or file names, no text from the case, no hashes. Read it before you send it
  (`docs/SUPPORT.md`).
- **Never send case content:** no case files, case database or screenshots of evidence.

More detail: `docs/METHODS.md` (how each finding is reached), `docs/PILOT_ONBOARDING.md` (install
and first case), `docs/SECURITY_PRIVACY.md` (data flow).
