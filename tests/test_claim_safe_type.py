"""core/claims/safe_type.py: a claim that rests on something off the phone keeps no type that code
checks alone may settle. The sentences are synthetic, in the shapes the re-test of 2026-12-24
found."""

import json
from datetime import UTC, datetime

import pytest

from core.audit import rules
from core.audit.invariants import CODE_SUPPORT_TYPES
from core.claims.propose import PROPOSE_ACTION, load_paragraphs, propose_claims
from core.claims.safe_type import defined_labels, rests_outside
from core.contracts import ClaimType
from tests.test_claims_left_out import _case, _claim

C, T, N = ClaimType.COMMUNICATION, ClaimType.TIMING, ClaimType.COUNT


def test_the_types_read_are_the_ones_the_verdict_rules_let_code_settle() -> None:
    assert CODE_SUPPORT_TYPES == rules._CODE_MAY_SUPPORT


@pytest.mark.parametrize(
    ("text", "kind", "to"),
    [
        # dated by an event no phone records
        ("The 10:51 PM message was sent about half an hour before the assault.", T, "event"),
        ("The 5:02 p.m. call was less than an hour after PETROV's release.", T, "event"),
        ("On the night of the YARD THEFT, REYES sent PETROV 4 messages.", N, "event"),
        ('At 6:03 a.m., the morning after the thefts, REYES wrote, "ok".', C, "event"),
        ("REYES called PETROV within ten minutes of the YARD THEFT.", T, "event"),
        ("The last call from Item 1 before the search was placed at 6:02 a.m.", T, "event"),
        ("Five of the calls took place during the theft window.", N, "event"),
        ("PETROV called REYES the day REYES was shot.", C, "event"),
        ("PETROV texted REYES as the officers arrived.", C, "event"),
        ('The Monday after the RAID, REYES wrote "ok" to PETROV.', C, "event"),
        # a tower or a place
        ("During the 1:12 a.m. call, Item 1 used sector 2 of cell site K-14.", C, "event"),
        ("Item 2 was within approximately 40 meters of the ramp from 20:31 to 20:44.", T, "event"),
        ("The location records of Item 2 begin on February 9, 2026.", T, "event"),
        # not a record at all
        ("Four pistols were taken from the lockers.", N, "event"),
        ("The three phones were seized on April 8, 2025.", T, "event"),
        ("The posted video shows at least nine watches on a bed.", N, "event"),
        ("Officers stopped a white van at 3:10 p.m. on May 4, 2026.", T, "event"),
        ("The affiant reviewed all 2,318 image files.", N, "event"),
        ("According to CS-1, PETROV called REYES on March 3, 2026.", C, "event"),
        # what a message meant, or said in words not its own
        ("On May 4, 2026, REYES asked PETROV by text to move the motors.", C, "content_meaning"),
        ("PETROV agreed to REYES's request.", C, "content_meaning"),
        ("REYES texted PETROV that the staff had gone.", C, "content_meaning"),
        ('REYES asked PETROV to hold "the 6 pieces" until Tuesday.', C, "content_meaning"),
        ("They exchanged messages about the lot on July 6, 2026.", C, "content_meaning"),
        # who someone is, or who runs whom
        ('The number (555) 555-0193 is saved in Item 1 as "Shay Work."', C, "identity"),
        ('REYES\'s sister wrote to REYES "he dropped it off".', C, "identity"),
        ("Item 1 shows the DRIVER's Telegram account under two names.", N, "identity"),
        ("Item 1 called REYES's number, (555) 555-0193, at 9:05 p.m.", C, "identity"),
        ("Item 1 made 14 calls to REYES's cell number (555) 555-0193.", N, "identity"),
        ('PETROV, under the name "pet_77", sent Item 1 "fri."', C, "identity"),
        ('PETROV sent HAL to "the unit on pulaski".', C, "role"),
        # said in words no list names: an act, a place or an event beside the record's own words
        ("PETROV texted REYES at 9:05 p.m. and picked up the bag.", C, "event"),
        ("PETROV texted REYES at 9:05 p.m. and then drove home.", C, "event"),
        ("PETROV texted REYES at 9:05 p.m. while driving on Route 9.", C, "event"),
        ('PETROV texted REYES "ok" at 9:05 p.m., confirming the deal.', C, "event"),
        ("PETROV called REYES at 9:05 p.m. from the parking lot.", C, "event"),
        ("PETROV called REYES at 9:05 p.m. at the bar on Third Street.", C, "event"),
        ("PETROV called REYES at 9:05 p.m. near Ridgeline Outfitters.", C, "event"),
        ("PETROV was at Ridgeline Outfitters when he texted REYES at 9:05 p.m.", C, "event"),
        ("PETROV called REYES the morning after the November burglary.", C, "event"),
        ("PETROV called REYES the day that PASHA vanished.", C, "event"),
        ("PETROV called REYES the same day the bank was robbed.", C, "event"),
        ("PETROV called REYES at 9:05 p.m. as PASHA got out of jail.", C, "event"),
        ("PETROV called REYES at 9:05 p.m., as PASHA told agents.", C, "event"),
        ("PETROV texted the owner of the shop at 9:05 p.m. on May 4, 2026.", C, "identity"),
        ("PETROV called REYES at 9:05 p.m., as a witness recalled.", C, "event"),
        ("PETROV texted REYES at 9:05 p.m. about the stolen bikes.", C, "content_meaning"),
        ("PETROV sent a text to his parole officer at 9:05 p.m. on May 4, 2026.", C, "identity"),
        ("PETROV sent a text to an associate at 9:05 p.m. on May 4, 2026.", C, "identity"),
        ("PETROV called REYES at 9:05 p.m., as told by CW-1.", C, "event"),
        ("PETROV called REYES at 9:05 p.m., per CW-1.", C, "event"),
        # an end of contact: an absence, which only a person can judge
        ("PETROV's stop in messaging REYES began on March 4, 2026.", T, "absence"),
        ("PETROV stopped messaging REYES on WhatsApp on March 4, 2026.", C, "absence"),
        # phones are counted from the case's extractions, never where officers found them
        ("Three phones were found in the van.", N, "event"),
        # not said to be a call: people also speak face to face
        ("PETROV and REYES spoke for ten minutes on March 3, 2026.", T, "event"),
        ("PETROV kept watch on the shop in the hour before REYES's 9:05 p.m. text.", T, "event"),
        # for whom, or on whose account or phone
        ("PETROV called REYES at 9:05 p.m. on May 4, 2026 for Kessling Motors.", C, "event"),
        ("For Kessling Motors, PETROV texted REYES at 9:05 p.m.", C, "event"),
        ("At 1248 hours PETROV called REYES through a Kessling Motors account.", C, "event"),
        ("PETROV called REYES at 9:05 p.m. from a Kessling Motors phone.", C, "event"),
        # a place, at the end of a claim that opens on who sent it
        ("PETROV sent a WhatsApp message to REYES at 16:48 from Cleveland.", C, "event"),
    ],
)
def test_a_claim_that_rests_on_something_off_the_phone_is_moved(text, kind, to) -> None:
    moved = rests_outside(text, kind)
    assert moved is not None and moved[0].value == to
    assert moved[1].casefold() in " ".join(text.split()).casefold()  # the claim's own words


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ('On March 2, 2026, at 2:11 p.m., CS-1 texted PETROV "u good for 20 today?"', C),
        ("Item 1 placed a call to +1 (212) 555-0122 at 5:02 p.m. on March 11, 2026.", C),
        ("PETROV called REYES within two minutes of the 9:05 p.m. message.", T),
        ("REYES replied one minute after the unanswered call.", T),
        ("The call after March 3, 2026 lasted about four minutes.", T),
        ("REYES called PETROV after he texted PASHA at 9:05 p.m.", T),
        ("From March 1 through March 7, 2026, Item 1 recorded 9 calls with REYES.", N),
        ("Between March 1 and March 15, 2026, they exchanged 63 text messages.", N),
        ("Of the 31 calls between them after March 3, 2026, 22 were placed by Item 1.", N),
        ('HAL warned the DRIVER by text message to "stay off the phone till tuesday".', C),
        ('PETROV wrote to REYES, "we met before the robbery, he agreed".', C),  # a message's words
        ("The user of Item 1 sent 14 messages to PASHA on March 5, 2026.", N),  # the phone's user
        ("In the hour after the clocks went back, REYES sent PETROV two texts.", N),
        # the extraction itself, and words inside single quote marks
        ("This affidavit is based on forensic extraction reports for two phones.", N),
        ("PETROV texted REYES in Russian at 9:05 p.m.", C),
        ("PETROV texted REYES from Item 1 at 9:05 p.m.", C),
        ("PETROV called REYES from the BURNER at 9:05 p.m.", C),
        ("The text from PETROV was sent at 9:05 p.m. in Telegram.", C),
        ("PETROV received 12 calls from REYES in May 2026.", N),
        ("A text to PETROV from REYES was sent at 9:05 p.m.", C),
        ('The photo is in the "Recently Deleted" album with a date of May 4, 2026.', T),
        ("The extraction of the PETROV PHONE was performed on March 16, 2026.", T),
        ("PETROV wrote to REYES, 'he agreed to it before the robbery'.", C),
        ("PETROV wrote to REYES, \u2018he agreed before the robbery\u2019.", C),
        ('PETROV sent REYES a text at 9:05 p.m. on May 4, 2026 reading "ok" and saying "bye".', C),
        ("The call began at 9:05 p.m. on May 4, 2026 and lasted four minutes.", T),
        (
            "The call log in the extraction of Item 1 lists 9 calls from REYES in the early hours.",
            N,
        ),
        ("On May 4, 2026, a day after the April messages, PETROV texted REYES.", C),
        ("As Table 1 shows, REYES and PETROV were in contact eight times on May 4, 2026.", N),
        ("PETROV sent a text to a second phone number at 9:05 p.m. on May 4, 2026.", C),
        ("Per the extraction report, PETROV called REYES at 9:05 p.m. on May 4, 2026.", C),
        # a label the document gives a phone, whatever its words
        ("The PURCHASE PHONE sent the Seller Phone a text at 9:05 p.m. on May 4, 2026.", C),
        ("At 9:05 p.m. on May 4, 2026, PETROV texted the BROTHER PHONE.", C),
        # "for" that says no more than who, when, how long or which phone
        ("PETROV left 73 voicemails for REYES from May 1 through May 5, 2026.", N),
        ("PETROV called REYES for 45 seconds at 9:05 p.m.", T),
        ("PETROV called REYES at 9:05 p.m., as the log for Item 1 shows.", C),
        ("PETROV called REYES at 9:05 p.m., as the log for REYES's phone shows.", C),
        ("PETROV messaged REYES through a WhatsApp account at 9:05 p.m.", C),
    ],
)
def test_a_claim_about_the_phones_records_keeps_its_type(text, kind) -> None:
    assert rests_outside(text, kind) is None


_DOC = [
    'On March 7, 2026, wire was taken from a yard on Belmont Avenue (the "BELMONT SITE").',
    "On March 21, 2026, officers searched the unit (the \u201cSEARCH\u201d). That theft is the"
    ' "SHOP\nBURGLARY". DEZ (the "DRIVER") was stopped. The Federal Bureau ("FBI") helped.',
]


def test_a_label_the_document_defines_is_read_with_its_line_break_folded() -> None:
    assert defined_labels(_DOC) == {"BELMONT SITE", "SEARCH", "SHOP BURGLARY", "DRIVER"}


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Two days before the SEARCH, PETROV sent REYES a text message.", C),
        ("PETROV's text to REYES was sent on the night before the SEARCH.", T),
        ("PETROV's texts to REYES were sent during the SEARCH.", T),
        ("On the evening before the BELMONT SITE theft, PETROV texted REYES.", C),
        ("On the night of the SHOP BURGLARY, between 11 p.m. and 3 a.m., they sent 4 texts.", N),
        ("Within an hour after the SHOP BURGLARY, PETROV called REYES.", T),
        ("Two days before the SEARCH began, PETROV called REYES.", C),
    ],
)
def test_a_time_counted_from_an_event_the_document_names_keeps_its_type(text, kind) -> None:
    """The audit dates such a claim only by a day the examiner entered for that event
    (core/audit/case_events.py), or leaves the claim unproven."""
    assert rests_outside(text, kind, defined_labels(_DOC)) is None
    moved = rests_outside(text, kind)  # a label the document never defines dates nothing
    assert moved is not None and moved[0] is ClaimType.EVENT


@pytest.mark.parametrize(
    "text",
    [
        "PETROV texted REYES after the search.",  # an ordinary noun, not the label
        "PETROV texted REYES after the FBI raid.",
        "PETROV texted REYES an hour after the DRIVER left.",  # what a person did
        "PETROV texted REYES before the DRIVER was stopped at 3 p.m.",
        "PETROV texted REYES after the DRIVER arrived.",
        "PETROV texted REYES after the DRIVER's release.",
        "PETROV texted REYES after the SEARCH and before the assault.",
        "The SEARCH took place on March 21, 2026.",  # the event itself
        "The night of the SHOP BURGLARY was the night the clocks went back.",
        "AFTER THE SEARCH AND THE ASSAULT, PETROV TEXTED REYES.",
    ],
)
def test_a_defined_label_excuses_only_its_own_time(text) -> None:
    moved = rests_outside(text, T, defined_labels(_DOC))
    assert moved is not None and moved[0] is ClaimType.EVENT


@pytest.mark.parametrize(
    ("text", "moves"),
    [
        ("PETROV's text to REYES was sent two days before the SEARCH.", True),
        ("PETROV's text to REYES was sent on the day after the SEARCH.", True),
        ("PETROV's text to REYES was sent on the day of the BELMONT SITE theft.", True),
        # windows and parts of a day, which the audit never reads from an event
        ("PETROV's texts to REYES were sent in the five days before the SEARCH.", False),
        ("PETROV's texts to REYES were sent within two days after the SEARCH.", False),
        ("PETROV's text to REYES was sent on the Tuesday after the SEARCH.", False),
        ("PETROV's text to REYES was sent two days before the SEARCH, at 11:30 p.m.", False),
    ],
)
def test_a_timing_claim_that_is_only_a_count_of_days_from_an_event_is_moved(text, moves) -> None:
    """The one tie to an event code reads by itself (assumption_filler.event_windows): the claim's
    whole point would then rest on the event's day, which no phone holds."""
    labels = defined_labels(_DOC)
    moved = rests_outside(text, T, labels)
    assert (moved is not None) is moves
    assert rests_outside(text, C, labels) is None  # there it only says where to look
    if moved:
        assert moved[0] is ClaimType.EVENT and moved[1].split()[-3:][0] in text


def test_a_claim_is_only_ever_moved_away_from_what_code_can_settle() -> None:
    texts = ["REYES met PETROV before the raid.", "REYES sent PETROV 4 messages.", "x"]
    for kind in ClaimType:
        for text in texts:
            moved = rests_outside(text, kind)
            if kind not in CODE_SUPPORT_TYPES:
                assert moved is None
            elif moved is not None:
                assert moved[0] not in CODE_SUPPORT_TYPES


def test_proposing_stores_the_safe_type_and_logs_the_models_own(tmp_path) -> None:
    text = "REYES called PETROV at 9:05 p.m., an hour before the raid."
    conn, ex = _case(
        tmp_path, [_claim(text, "REYES called PETROV", "timing")], []
    )  # the paragraph does not write "raid": only the type is under test here
    (c,) = propose_claims(conn, ex, load_paragraphs(conn), lambda: datetime.now(UTC)).claims
    row = conn.execute("SELECT text, claim_type FROM claims").fetchone()
    assert tuple(row) == (text, "event")
    (payload,) = conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = ?", (PROPOSE_ACTION,)
    ).fetchone()
    assert json.loads(payload)["retyped"] == [
        {"claim_id": c.id, "from": "timing", "to": "event", "words": "before the raid"}
    ]
    (raw,) = conn.execute("SELECT raw_output FROM model_calls ORDER BY seq LIMIT 1").fetchone()
    assert json.loads(raw)["claims"][0]["claim_type"] == "timing"  # the model's answer stays


def test_proposing_reads_labels_from_every_paragraph(tmp_path) -> None:
    text = "REYES called PETROV at 9:05 p.m., an hour before the RAID."
    conn, ex = _case(tmp_path, [_claim(text, "REYES called PETROV", "timing")], [])
    conn.execute(
        "UPDATE govdoc_paragraphs SET text = 'On March 13, 2026, officers searched it (the"
        " \"RAID\").' WHERE id = 'para:gd1:2'"
    )
    conn.execute(
        "UPDATE govdoc_paragraphs SET text = text || ' It was an hour before the RAID.'"
        " WHERE id = 'para:gd1:1'"
    )
    one = [p for p in load_paragraphs(conn) if p.id == "para:gd1:1"]  # as the app does, one by one
    (c,) = propose_claims(conn, ex, one, lambda: datetime.now(UTC)).claims
    assert c.claim_type is T


@pytest.mark.parametrize(
    ("text", "kind", "word"),
    [
        # one plain word no record holds, wherever it stands: none is on a list of bad words
        ("PETROV texted his dealer at 7:40 p.m.", C, "dealer"),
        ("REYES used a burner phone to call PETROV on May 4, 2026.", C, "burner"),
        ("REYES called PETROV in retaliation for the robbery.", C, "retaliation"),
        ("Item 1 made 41 calls to victims in May 2026.", N, "victims"),
        ("REYES secretly texted PETROV at 9:05 p.m.", C, "secretly"),
        ("REYES, a known gang member, texted PETROV at 9:05 p.m.", C, "known"),
        ("PETROV called REYES from inside the house at 9:05 p.m.", C, "inside"),
        ("REYES sent PETROV 14 increasingly angry texts.", N, "increasingly"),
        ("PETROV panicked and called REYES twice.", N, "panicked"),
        ("Angrily, REYES texted PETROV at 9:05 p.m.", C, "Angrily"),
        ("REYES sent PETROV a coded text at 9:05 p.m.", C, "coded"),
        ("After the 9:05 p.m. call, REYES left.", C, "left"),
        ("PETROV texted REYES, who then went quiet.", C, "went"),
        ("The group called PETROV at 9:05 p.m.", C, "group"),
        ("PETROV may have called REYES at 9:05 p.m.", C, "may"),
        ("PETROV called REYES at work at 9:05 p.m.", C, "work"),
        ("PETROV placed an order with REYES by text at 9:05 p.m.", C, "order"),
        ("PETROV called the store at 9:05 p.m.", C, "store"),
        ("PETROV texted REYES at 9:05 p.m. in Cleveland.", C, "Cleveland"),
        ("REYES, who is sixteen, texted PETROV at 9:05 p.m.", C, "who is"),
        ("The package was delivered to REYES at 9:05 p.m., per the messages.", C, "package"),
        ("PETROV called REYES from Newark at 9:05 p.m.", C, "from Newark"),
        ("PETROV sent REYES the text described in paragraph 5 in Trenton.", C, "in Trenton"),
        ("PETROV called REYES in Trenton at 9:05 p.m.", C, "in Trenton"),
        ("PETROV's call to REYES from Newark was placed at 9:05 p.m.", C, "from Newark"),
        ("PETROV sent REYES a text from Newark at 9:05 p.m.", C, "from Newark"),
        ("The Signal chat auto-deleted after one day.", C, "auto-deleted"),
        ("REYES received 12 texts that PETROV later unsent.", N, "unsent"),
        ("PETROV texted REYES in code at 9:05 p.m.", C, "in code"),
        ("A voicemail left at 9:05 p.m. is in the voice of REYES.", C, "voice of"),
        ("PETROV passed the code to REYES in a text at 9:05 p.m.", C, "passed"),
        ("By her own account, REYES received 11 calls on May 4, 2026.", N, "own account"),
        ('REYES texted PETROV "it is done" at 9:05 p.m., but it was not.', C, "but it was not"),
        (
            'PETROV texted REYES "be there" at 9:05 p.m., but REYES was late.',
            C,
            "but REYES was late",
        ),
        ("The two co-conspirators exchanged 12 calls on May 4, 2026.", N, "conspirators"),
    ],
)
def test_any_word_no_record_holds_moves_the_claim(text, kind, word) -> None:
    moved = rests_outside(text, kind)
    assert moved is not None
    assert word in moved[1]


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("REYES left PETROV a voicemail at 9:05 p.m. on May 4, 2026.", C),
        ("PETROV did not answer the 9:05 p.m. call.", C),
        ("PETROV's reply came 40 seconds later.", T),
        ("The call connected at 9:05 p.m. and went unanswered.", C),
        ("Of the 14 messages, nine were outgoing and five were incoming.", N),
        ('REYES forwarded the 9:05 p.m. photo to the group chat "Lot 9".', C),
        ("The longest of the six calls ran 4 minutes and 12 seconds.", T),
        ("No fewer than 20 unread WhatsApp messages from REYES were on Item 1.", N),
        ("At 21:05 UTC (5:05 p.m. local time), Item 1 placed a 41-second call to Item 2.", C),
        ("PETROV sent REYES a private message in Telegram at 9:05 p.m.", C),
        ("The calls were made in Central Daylight Time on Reyes's phone.", T),
        ("After receiving the text, PETROV called REYES at 9:05 p.m.", C),
        ("The message to REYES was marked as delivered but not read.", C),
        ('PETROV added REYES to the WhatsApp group "Lot 9" on May 4, 2026.', C),
        ("PETROV_0417.jpg was created at 21:05 UTC on May 4, 2026.", T),
        ("PETROV's calls to REYES numbered three on Monday and none on Tuesday.", N),
        ("PETROV reacted to REYES's 9:05 p.m. message with a thumbs-up emoji.", C),
        ("PETROV called REYES at 9:05 p.m., but the call was not answered.", C),
        ("The device designated Item 7 received a text from REYES at 9:05 p.m.", C),
        ("Agents identified a WhatsApp call from PETROV to REYES at 9:05 p.m.", C),
        ("A review of the phone showed that PETROV texted REYES at 9:05 p.m.", C),
        ("The seized phone received a text from REYES at 9:05 p.m.", C),
        ("Back-to-back calls from PETROV were logged at 9:05 and 9:06 p.m.", T),
        ("The thread between @reyes.k and @petrov runs from May 1 to May 9, 2026.", T),
    ],
)
def test_a_claim_in_record_words_alone_keeps_its_type(text, kind) -> None:
    assert rests_outside(text, kind) is None


@pytest.mark.parametrize(
    ("text", "kind", "word"),
    [
        # all in capitals: a name cannot be told from an act
        ("REYES PURGED 88 MESSAGES ON MARCH 3, 2026.", N, "REYES PURGED"),
        ("REYES DESTROYED 88 MESSAGES ON MARCH 3, 2026.", N, "REYES DESTROYED"),
        ("REYES HANDED DIAZ THE CASH AT 9:05 P.M. ON MARCH 3, 2026.", C, "REYES HANDED"),
        # an act in capitals beside words in lower case
        ("REYES PURGED 88 messages on March 3, 2026.", N, "PURGED"),
        ("REYES Purged 88 messages on March 3, 2026.", N, "Purged"),
        ("REYES HID the phone after the 9:05 p.m. call.", C, "HID"),
        ("On March 3, 2026, Marc Reyes BURNT his phone and texted DIAZ.", C, "BURNT"),
        ("REYES FLED after the 9:05 p.m. call.", C, "FLED"),
        ("REYES PURGED DIAZ's messages at 9:05 p.m.", C, "PURGED"),
        ("REYES sent DIAZ a message at 9:05 p.m. and Destroyed the phone.", C, "Destroyed"),
        ("REYES sent DIAZ a message at 9:05 p.m. and then FLED.", C, "FLED"),
        ("REYES texted DIAZ at 9:05 p.m., Confirming the deal.", C, "Confirming"),
        ("REYES texted DIAZ at 9:05 p.m. while Driving home.", C, "Driving"),
        ("After he RANSACKED the unit, REYES called DIAZ at 9:05 p.m.", C, "RANSACKED"),
        ("REYES was ARRESTED after the 9:05 p.m. call.", T, "ARRESTED"),
        ("88 messages were SCRUBBED on March 3, 2026.", N, "SCRUBBED"),
        ("SUBJECT-1 DUMPED 88 messages on March 3, 2026.", N, "DUMPED"),
        ("REYES was AWAY during the 9:05 p.m. call.", T, "AWAY"),
        ("REYES was BUSY during the 9:05 p.m. call.", T, "BUSY"),
    ],
)
def test_an_act_in_capitals_moves_the_claim(text, kind, word) -> None:
    moved = rests_outside(text, kind)
    assert moved is not None and word in moved[1] and moved[1] in text


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("ITEM 1 RECEIVED 14 CALLS FROM (555) 555-0122 ON MARCH 3, 2026.", N),
        ("Alfred MANNING called Jared REED 5 times on March 3, 2026.", N),
        ("REYES texted Kevin Manning 4 times on March 3, 2026.", N),
        ("REYES texted DIAZ and Ahmed the next day, March 4, 2026.", C),
        ("Mohammed SAEED called DIAZ at 9:05 p.m. on March 3, 2026.", C),
        ("REYES sent DIAZ and Juan Soto 4 messages on March 3, 2026.", N),
        ("On March 3, 2026, Will Drew texted Dawn Shook 4 times.", N),
        ("Dawn Shook's three texts of March 2 went unanswered.", C),
        ("The text was sent by Fleming at 9:05 p.m. on March 3, 2026.", C),
        ("REYES did NOT answer the 9:05 p.m. call.", C),
        ("The 9:05 p.m. call was placed by the UNIDENTIFIED CALLER to DIAZ.", C),
    ],
)
def test_a_name_in_capitals_is_no_act(text, kind) -> None:
    assert rests_outside(text, kind) is None


@pytest.mark.parametrize(
    ("text", "kind", "word"),
    [
        ("A photo of the cocaine was taken at 9:05 p.m. on March 3, 2026.", T, "cocaine"),
        ("A photo of the pistol was taken at 9:05 p.m. on March 3, 2026.", T, "pistol"),
        ("The video that shows the robbery was taken on March 3, 2026.", T, "robbery"),
        ("A photo of DIAZ was taken at 9:05 p.m. on March 3, 2026.", T, "photo of DIAZ"),
        ("A photo of DIAZ holding cash was taken at 9:05 p.m.", T, "photo of DIAZ"),
        ("REYES sent MORA 4 photos of DIAZ on March 3, 2026.", N, "photos of DIAZ"),
        ("The 9:05 p.m. video shows REYES and DIAZ.", T, "video shows REYES"),
        ("The 9:05 p.m. photo has DIAZ in it.", T, "photo has DIAZ"),
        ("The picture in which DIAZ appears was taken at 9:05 p.m.", T, "in which DIAZ"),
        ("DIAZ appears in the photo sent at 9:05 p.m.", T, "DIAZ appears in the photo"),
        ("DIAZ is in the picture taken at 9:05 p.m.", T, "DIAZ is in the picture"),
        ("A voicemail the dealer left at 9:05 p.m. is on Item 1.", T, "dealer"),
        ("A voicemail threatening DIAZ was left at 9:05 p.m.", T, "threatening"),
        ("A text from his dealer came at 9:05 p.m.", T, "dealer"),
        ("REYES took part in the robbery chat at 9:05 p.m.", C, "robbery"),
    ],
)
def test_what_a_picture_or_a_voicemail_shows_moves_the_claim(text, kind, word) -> None:
    moved = rests_outside(text, kind)
    assert moved is not None and word in moved[1]


@pytest.mark.parametrize(
    "text",
    [
        "The photo was taken at 9:05 p.m. on March 3, 2026.",
        "The photo REYES sent DIAZ was taken at 9:05 p.m. on March 3, 2026.",
        "The three photos in the camera roll were taken on March 3, 2026.",
        "A screenshot of the Signal chat was sent at 9:05 p.m.",
        "The voicemail REYES left at 9:05 p.m. lasted 41 seconds.",
        "A text from REYES came at 9:05 p.m.",
        "REYES sent DIAZ a photo in the video chat at 9:05 p.m.",
    ],
)
def test_the_record_of_a_picture_or_a_voicemail_keeps_its_type(text) -> None:
    assert rests_outside(text, T) is None


@pytest.mark.parametrize(
    "text",
    [
        "REYES was with DIAZ when the call was placed at 9:05 p.m. on March 3.",
        "REYES was present during the call at 9:05 p.m. on March 3.",
        "REYES and DIAZ were together during the 9:05 p.m. call on March 3.",
        "The 9:05 p.m. call was placed to MORA while REYES was with DIAZ.",
        "REYES, who was with DIAZ, called MORA at 9:05 p.m.",
        "The user of Item 1 was with DIAZ during the 9:05 p.m. call.",
        "When he called MORA at 9:05 p.m., REYES was still with him.",
        "After the 9:05 p.m. call REYES was with DIAZ.",
        "REYES at 9:05 p.m. was with DIAZ, the call log shows.",
        "REYES called MORA at 9:05 p.m. with DIAZ present.",
        "REYES called MORA at 9:05 p.m. while with DIAZ.",
        "REYES had DIAZ with him during the 9:05 p.m. call.",
        "REYES had DIAZ there during the 9:05 p.m. call.",
        "The records show REYES with DIAZ at 9:05 p.m.",
        "REYES and DIAZ had been with MORA before the 9:05 p.m. call.",
        "Item 1 was with REYES at 9:05 p.m., when the call was placed.",
        "REYES and DIAZ remained together until the 9:05 p.m. call.",
        "REYES and DIAZ together called MORA at 9:05 p.m.",
        "Together with DIAZ, REYES called MORA at 9:05 p.m.",
        "They were together when the 9:05 p.m. text was sent.",
        "REYES was there when DIAZ sent the 9:05 p.m. text.",
        "REYES was at DIAZ's when the 9:05 p.m. text was sent.",
        "REYES was next to DIAZ during the 9:05 p.m. call.",
        "REYES and DIAZ were in the same place during the 9:05 p.m. call.",
        "REYES and DIAZ were side by side during the 9:05 p.m. call.",
        "REYES accompanied DIAZ during the 9:05 p.m. call.",
        "REYES joined DIAZ before the 9:05 p.m. call.",
        "REYES was out when DIAZ called at 9:05 p.m.",
        "Present during the 9:05 p.m. call were REYES and DIAZ.",
        "REYES went to DIAZ after the 9:05 p.m. call.",
        "REYES arrived at 9:05 p.m., two minutes after the call.",
        "The photo was taken with DIAZ at 9:05 p.m.",
    ],
)
def test_where_or_with_whom_a_person_was_moves_the_claim(text) -> None:
    for kind in (T, C):
        moved = rests_outside(text, kind)
        assert moved is not None and moved[0] in (ClaimType.EVENT, ClaimType.IDENTITY)
        assert moved[1] in text


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("The 9:05 p.m. call was with DIAZ.", C),
        ("Of the 31 calls on Item 1, 22 were with DIAZ.", N),
        ("Nine were calls with DIAZ, and most were with MORA.", N),
        ("The calls between REYES and DIAZ were in March 2026.", T),
        ("REYES's last contact with DIAZ was at 9:05 p.m. on March 3, 2026.", T),
        ("REYES was in contact with DIAZ on March 3, 2026.", C),
        ("REYES was on the phone with DIAZ at 9:05 p.m.", C),
        ("REYES was on a call with DIAZ from 9:05 p.m. to 9:11 p.m.", T),
        ("REYES was in the WhatsApp group on March 3, 2026.", C),
        ("The 88 messages are present in the extraction of Item 1.", N),
        ("The calls together lasted 41 minutes.", T),
        ("Together, REYES and DIAZ exchanged 63 messages.", N),
        ("REYES joined the group chat at 9:05 p.m.", C),
        ("REYES joined Telegram on March 3, 2026.", T),
        ("A photo accompanied the 9:05 p.m. message.", C),
        ("Item 1 was in airplane mode at 9:05 p.m.", C),
        ("The text arrived at 9:05 p.m. on March 3, 2026.", T),
    ],
)
def test_a_record_with_someone_keeps_its_type(text, kind) -> None:
    assert rests_outside(text, kind) is None


@pytest.mark.parametrize(
    ("text", "kind", "word"),
    [
        ('REYES "deleted" 88 messages on March 3, 2026.', N, "deleted"),
        ('REYES "got rid of" 88 messages on March 3, 2026.', N, "got"),
        ("REYES 'wiped' 88 messages on March 3, 2026.", N, "wiped"),
        ("REYES \u201cnuked\u201d 88 messages on March 3, 2026.", N, "nuked"),
        ('Item 1 "deleted" 88 messages on March 3, 2026.', N, "deleted"),
        ('REYES later "deleted" 88 messages on March 3, 2026.', N, "deleted"),
        ('REYES had "deleted" 88 messages by March 3, 2026.', N, "deleted"),
        ('88 messages were "deleted" on March 3, 2026.', N, "deleted"),
        ('88 messages "vanished" on March 3, 2026.', N, "vanished"),
        ('REYES texted DIAZ at 9:05 p.m. and "ditched" the phone.', C, "ditched"),
        ('REYES texted DIAZ at 9:05 p.m. and "disappeared".', C, "disappeared"),
        ("REYES \"'nuked'\" 88 messages on March 3, 2026.", N, "nuked"),
        ('REYES texted DIAZ at 9:05 p.m., then "fled".', C, "fled"),
        ('After the 9:05 p.m. text REYES "ditched" the phone.', C, "ditched"),
        ('REYES sent DIAZ 88 "deleted" messages on March 3, 2026.', N, "deleted"),
        ('Item 1 shows REYES\'s "deletion" of 88 messages.', N, "deletion"),
        ('The report lists 88 messages as "deleted".', N, "deleted"),
        ('88 messages were subsequently "deleted" on March 3, 2026.', N, "deleted"),
        ('88 messages "deleted" by REYES were sent on March 3, 2026.', N, "deleted"),
        ('REYES, "deleting" 88 messages, texted DIAZ on March 3, 2026.', N, "deleting"),
        ('REYES used a "burner" phone to call DIAZ at 9:05 p.m.', C, "burner"),
        ('REYES, who "robbed" DIAZ, called MORA at 9:05 p.m.', C, "robbed"),
    ],
)
def test_the_claims_own_act_in_quote_marks_is_read(text, kind, word) -> None:
    moved = rests_outside(text, kind)
    assert moved is not None and word in moved[1]


@pytest.mark.parametrize(
    "text",
    [
        'REYES wrote "deleted" to DIAZ at 9:05 p.m.',
        'REYES texted DIAZ "deleted" at 9:05 p.m.',
        'REYES texted DIAZ and MORA "wiped it" at 9:05 p.m.',
        'REYES texted DIAZ "wiped" 3 times on March 3, 2026.',
        'At 9:05 p.m., REYES wrote to DIAZ: "robbed him".',
        'REYES replied, "deleted," at 9:05 p.m.',
        '"wiped it," REYES wrote to DIAZ at 9:05 p.m.',
        'REYES wrote "ok" and "deleted" to DIAZ at 9:05 p.m.',
        'The 9:05 p.m. message from REYES read "deleted".',
        'The message "deleted" was sent at 9:05 p.m.',
        'REYES sent a text with the words "got rid of it" at 9:05 p.m.',
        'REYES posted in the "stolen dreams" group at 9:05 p.m.',
        'The 9:05 p.m. text was "wiped it".',
        'REYES told DIAZ that he "got the tickets" at 9:05 p.m.',
        'The group "deleted scenes" had 9 messages on March 3, 2026.',
        'Luis "peanut" REYES called DIAZ at 9:05 p.m.',
        'The photo is in the "Recently Deleted" album with a date of May 4, 2026.',
    ],
)
def test_a_messages_words_in_quote_marks_are_not_the_claims(text) -> None:
    assert rests_outside(text, C) is None
