## 2026-12-30: A draft is never read as sent, and import faults in UFDR and LEAPP (#410)
- Changed: a check of every importer with made-up files (2026-12-30) found records stored as more
  than the file says. Fixed here (docs/ingest/sides.md row MU, ufdr.md, leapp.md):
  - A draft, failed or unsent message was stored as sent by the phone's owner, so "X sent Y" could be
    Supported on it. Words that fit a sent or received message are now a closed list; with any other
    Status or Folder, or a Type that says draft, failed or not sent, the message has no direction and no sender, is listed, and never dates a
    claim. The report and the claim page say beside it that the file does not show it as sent. This
    covers UFDR, Cellebrite Excel and PDF, AXIOM, and LEAPP's iPhone texts (`Message Sent`), Google
    Messages rows with no SMS or MMS copy, and Snapchat.
  - The same holds where the record's own columns or owner marks disagree (Status Draft beside
    Direction Incoming), where they say both sent and received, where a LEAPP direction cell is empty
    (ALEAPP SMS `Type`, MMS `Direction`), and for an iLEAPP Telegram row marked unsent, failed or
    being sent, scheduled or saved as a quick reply, and an iLEAPP WhatsApp row scheduled for a later time.
  - A row with no words and no attachment was counted as a message and taken as contact. It is still
    imported and listed; no check counts it, and it holds an absence, an "exactly" and an "at most"
    open where its app, people, direction and time could fit the claim.
  - A UFDR forward marked by `Label`, `ForwardedMessageData` or `OriginalSender` was not marked
    forwarded. A subject or an attachment's transcript that is not stored is now listed, and so is
    every field with a value that Mabillon does not read.
  - Of two UFDR messages or calls under one record id the second was dropped without being compared.
    It is now dropped only when it says nothing more; else both are kept and flagged
    (`same_id_says_something_else`), so no count over either passes. An absence searches the second like any other record.
    Calls the import lists as possible copies now hold a count of calls open, as messages do.
  - LEAPP: a sent MMS may name one receiver of several, and holds an absence or an exact count about
    others open; the rows of one WhatsApp group call are one call; a WhatsApp System Message is no
    person's message; two SMS rows with one id are both kept, where the whole import was refused; a
    module that did not finish is listed, and the app it reads is not read in full.
  - Folder "Outbox" is no longer read as sent, however it is parted ("OutBox", "Out Box", "Out-box").
  UFDR and Cellebrite importers 0.5.5, LEAPP 0.4.6, AXIOM 0.4.5, ufdr-check 0.6.5, import check 1.4.5;
  absence check 1.4.5, count 1.6.8, time 1.6.9, weekday 1.2.7; report 0.59.0, citation tracer 0.15.0.
- Where: PR #410
- Verified: on 2026-12-30, cloud container, no model, against 9ef15870: 2,100 made-up messages with
  known answers in 7 formats, 50,244 check answers: 3,909 wrong before, 0 after. 154,800 answers on
  made-up ordinary calls, texts and chats: none changed. Five public phone files before and after:
  no record added or lost, and 18 rows changed, none with words: 14 iOS UFDR rows in the folder "Recents"
  (direction not recorded, so they no longer name a sender) and 4 WhatsApp System Message rows. An independent count
  of the three UFDRs' messages, calls and contacts agrees. 663 stored practice claims: no verdict and no check outcome
  moved; five list fewer records, the ones with no words. 256 claims on freshly imported Android 13
  and iOS 15 UFDRs, zone question open and answered: nothing moved. New tests: tests/test_unsent_messages.py,
  tests/test_leapp_records.py, tests/test_ufdr_unread_words.py, tests/test_ufdr_same_id.py,
  tests/test_held_message_words.py, tests/checks/test_held_messages.py. On the copy joined with #401's
  last head (b60a6f5e) every check line of the 663 claims is the same as before the join. For the
  drafts whose columns disagree, the empty cells and the iLEAPP rows: 38 made-up messages, one per
  shape, none dates a claim now (37 did before; an SMS `Type` Draft did not); 6,000 random iLEAPP
  Telegram and WhatsApp rows are read alike by the importer and the check's plain reader; the 663
  claims, 181 synthetic verdicts and three public UFDRs did not move.
- Open: the status words of Cellebrite Excel, PDF and AXIOM files are assumed; no real export of
  them has been checked. Of LEAPP's chat tables only
  Snapchat's, iLEAPP's Telegram and iLEAPP's WhatsApp state a send state, and how iLEAPP writes the
  last two was not checked on a real export. A sent row of any other (ALEAPP's WhatsApp and
  Telegram, Signal, Viber, Facebook Messenger, GroupMe, Kik, TikTok, Instagram, Discord) is still
  read as sent. A sent text that only
  Google Messages holds has no direction either, because its table does not tell it from a draft. A
  status in another language is listed and gives no direction. The claim page's "Other explanations"
  may still name a row with no words. Faults only in Excel, PDF and AXIOM files follow in a second PR.
- Affects: capabilities, customer-facing claims (fewer claims can be Supported or Contradicted by a
  message that was never sent; none new)
- Status doc: pending: in the version list, UFDR and Cellebrite importers 0.5.5, LEAPP importer 0.4.6,
  AXIOM importer 0.4.5, ufdr-check 0.6.5, import check 1.4.5, absence check 1.4.5, count 1.6.8, time
  1.6.9, weekday 1.2.7, report 0.59.0, citation tracer 0.15.0; section 2, the import row: add "A message whose
  file does not show it as sent has no direction and no sender, and one with no words and no
  attachment is no message for a count or an absence."
