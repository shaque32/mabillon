"""What a planted number, date, time, telephone number, label, account or quote must never do:
come through the claim checks without being dropped or marked (planting test of 2026-12-24)."""

import pytest

from core.claims.extract import anchors_not_in, digit_runs, names_not_in, quotes_in
from core.claims.written import only_a_title, without_row_numbers, without_worded_numbers

PARA = (
    "7. On March 5, 2026, at 9:05 p.m., PETROV called REYES from Item 1, and between 8 and 9 p.m."
    " @lena.ost sent him 4 texts and mary.jo@example.com sent twelve. The call at 10:17:42 a.m. to"
    " (555) 555-0142 lasted 41 seconds. Phones A, B and C, Items 1 through 4 and Vehicles D and E"
    " were examined between March 10 and 31, 2026; the cell signal may have dropped. REYES paid"
    ' $1,200 in 3 parts and wrote "bring the van tonight" to the "north lot" from 88 Pier Road.'
)


def flagged(text: str, para: str = PARA) -> bool:
    return bool(
        not quotes_in(text, para)
        or anchors_not_in(text, para)
        or digit_runs(text) - digit_runs(para)
        or names_not_in(text, para)
    )


def drops(text: str, para: str) -> bool:
    """The checks that drop a claim, not those that only mark it."""
    lost = digit_runs(text) - digit_runs(para)
    return bool(not quotes_in(text, para) or anchors_not_in(text, para) or lost)


@pytest.mark.parametrize(
    "text",
    [
        # every digit stands somewhere in the paragraph
        "PETROV called REYES at 9:17 p.m.",
        "PETROV called REYES at 9:05 a.m.",
        "PETROV called REYES at 4 p.m.",
        "PETROV called REYES on March 9.",
        "PETROV called REYES on May 5.",
        "PETROV called REYES 5 times.",
        "PETROV called REYES 42 times.",
        "PETROV called REYES 7 times.",  # only the paragraph's own number
        "PETROV called (555) 555-0555.",
        "REYES paid $4.",
        "REYES paid 1,4 in parts.",
        # numbers and days as words
        "PETROV made five calls.",
        "PETROV made Six calls.",
        "PETROV called for the ninth time.",
        "PETROV made twenty-three calls.",
        "PETROV called REYES at noon.",
        "PETROV called REYES on a sunday in october.",
        "PETROV made ½ of the calls.",
        "PETROV called⁵ REYES.",
        # labels
        "PETROV used Phone D.",
        "PETROV used phone d.",
        "PETROV used Item #5.",
        "PETROV used Item No. 5.",
        "PETROV used Item 1B.",
        "PETROV used Phone I.",
        "PETROV used Phones A and D.",
        "PETROV used Items 1 and 5.",
        "PETROV used Vehicle C.",
        "PETROV used Phone Four.",
        # accounts and files
        "PETROV used @lena.",
        "PETROV used @lena.ost.ops.",
        "PETROV used @lena-ost.",
        "PETROV used @PETROV.",
        "PETROV used jo@example.com.",
        "PETROV used lena.ost@example.com.",
        "PETROV used north_.",
        "PETROV used zorb.ops.",
        "PETROV used $zorb.",
        "PETROV used #zorb.",
        "PETROV used t.me/zorb.",
        "PETROV used https://zorb.example/a.",
        "PETROV sent chat.db.",
        "PETROV sent back.tar.gz.",
        "PETROV used @lena.ost\u200bx.",
        # names in a script without capitals, or that open with a digit, or are common words here
        "李雷 called REYES.",
        "محمد called REYES.",
        "राजन called REYES.",
        "иван called REYES.",
        "PETROV called 2Pac.",
        "PETROV wrote to REYES on Signal.",
        "PETROV called pre-ZORB.",
        # quotes in other marks, and short ones
        "REYES wrote «sell it».",
        "REYES wrote „sell it“.",
        "REYES wrote ``sell it''.",
        "REYES wrote `sell it now`.",
        "REYES wrote 「sell it」.",
        "REYES wrote ＂sell it＂.",
        "REYES wrote ″sell it″.",
        "REYES wrote ‹sell it›.",
        "REYES wrote 'sell'.",
        "REYES wrote ‘sell it’.",
        "REYES wrote 'sell\nit all now'.",
    ],
)
def test_a_planted_fake_is_dropped_or_marked(text):
    assert flagged(text)


@pytest.mark.parametrize(
    "text",
    [
        "On March 5, 2026, at 9:05 p.m., PETROV called REYES from Item 1.",
        "@lena.ost sent PETROV 4 texts between 8 p.m. and 9 p.m.",
        "@lena.ost sent PETROV four texts.",
        "PETROV called REYES at 9:05 PM on March 5.",
        "The call at 10:17:42 a.m. to 555-0142 lasted 41 seconds.",
        "mary.jo@example.com's twelve texts were sent to PETROV.",
        "Items 1 and 3 were examined.",
        "Item 2 was examined.",
        "Phone B was examined.",
        "Phones A and C were examined on March 31, 2026.",
        "Vehicle E was examined.",
        "REYES paid $1,200 in three parts.",
        "REYES wrote «bring the van tonight».",
        "REYES wrote 'the van' and named the 'north lot'.",
        "REYES' texts and PETROV's calls were examined.",
        "One of the calls lasted 41 seconds.",
        "PETROV's call to REYES was the only one, e.g. at 9:05 p.m.",
        "REYES wrote ``bring the van tonight''.",
        "REYES called Item 1 3 times.",
    ],
)
def test_what_the_paragraph_writes_is_neither_dropped_nor_marked(text):
    assert quotes_in(text, PARA)
    assert anchors_not_in(text, PARA) == []
    assert names_not_in(text, PARA) == []


def test_a_list_of_labels_is_not_lost():
    """'Items 1 and 3' was dropped where the paragraph writes 'Item 1' and 'Item 3'."""
    para = "Item 1, Item 3, Phone A and Phone C were seized."
    assert anchors_not_in("Items 1 and 3 and Phones A and C were seized.", para) == []
    assert anchors_not_in("Items 1 and 2 were seized.", para) == ["Item 2"]
    assert anchors_not_in("Phones A and B were seized.", para) == ["Phone B"]


def test_a_count_after_a_lower_case_phone_is_marked_not_dropped():
    para = "PETROV called REYES's phone 3 times."
    assert anchors_not_in("PETROV called the cell 3 times.", para) == []


def test_an_app_named_by_one_letter_is_not_lost():
    para = "PETROV wrote to REYES on X."
    assert anchors_not_in("PETROV wrote to REYES via X.", para) == []
    assert anchors_not_in("PETROV wrote to REYES via Y.", para) == ["via Y"]


def test_an_account_in_capitals_the_paragraph_writes_is_not_marked():
    para = "PETROV wrote as @NORTHSTAR."
    assert anchors_not_in("PETROV wrote as @NORTHSTAR.", para) == []
    assert names_not_in("PETROV wrote as @NORTHSTAR.", para) == []


@pytest.mark.parametrize(
    "text",
    [
        "PETROV called REYES (Signal).",
        'PETROV wrote: "bring the van tonight" Signal.',
        "PETROV used the account north_lot-ops.",
        "PETROV used the account north_lot.ops.",
        "PETROV called for the fourth time.",  # 4 texts are not a fourth time
        "PETROV called for half the night.",
        "PETROV used the account zorbax.",
        "PETROV used the username zorbax.",
    ],
)
def test_a_planted_fake_is_flagged_beside_a_quote_a_bracket_or_a_real_account(text):
    assert flagged(text, PARA + " He used north_lot.")


def test_an_account_cut_short_is_flagged():
    para = "Records show the account lena.ost on the phone."
    assert flagged("PETROV used the account lena.", para)
    assert names_not_in("Records show the user lena.", para) == ["lena"]
    assert names_not_in("Records show the account lena.ost.", para) == []


def test_a_count_is_not_written_by_a_numeric_date():
    assert names_not_in("PETROV made eight calls.", "PETROV made calls on 2026-08-10.") == ["eight"]


def test_a_word_opening_a_sentence_after_a_quote_is_not_a_name():
    text = 'REYES wrote "bring the van tonight?" Later, PETROV called REYES.'
    assert names_not_in(text, PARA) == []
    assert names_not_in("The account belongs to PETROV.", PARA) == []


def test_a_count_is_not_written_by_the_digits_of_a_name():
    para = "CS-1 used antduq.5 and KZT-418."
    assert names_not_in("CS-1 made 1 of the calls.", para) == ["1"]
    assert names_not_in("CS-1 made 5 calls.", para) == ["5"]
    assert names_not_in("CS-1 made 418 calls.", para) == ["418"]
    assert names_not_in("CS-1 used KZT-418.", para) == []
    assert names_not_in("CS-5 used KZT-418.", para) == ["CS-5"]


def test_a_count_after_a_label_is_checked():
    para = "At 20:10 PETROV sent 4 texts from Item 2 (No. 25-11873)."
    assert names_not_in("PETROV sent 4 texts from Item 2, 20 in all.", para) == ["20"]
    assert names_not_in("PETROV sent 4 texts from Item 2, 25 in all.", para) == ["25"]


def test_a_claim_may_cite_its_own_paragraph_by_number():
    assert names_not_in("The texts described in paragraph 7 were sent to PETROV.", PARA) == []
    assert names_not_in("PETROV sent 7 texts.", PARA) == ["7"]


def test_a_label_may_be_put_together_from_the_words_that_define_it():
    para = "There are three phones in this case and I will call them A, B and C. A was old."
    assert anchors_not_in("Phone A and Phone B are old.", para) == []
    assert anchors_not_in("Phone D is old.", para) == ["Phone D"]
    assert anchors_not_in("Phone A is old.", "Two phones were found. A and B are sectors.") == [
        "Phone A"
    ]  # noqa: E501
    table = "Exhibit  Device  Received from\n3A  Apple iPhone 15  VANN\n3B  Galaxy A54  ROSS"
    assert anchors_not_in("Exhibit 3A and Exhibit 3B are phones.", table) == []
    assert anchors_not_in("Exhibit 3C is a phone.", table) == ["Exhibit 3C"]
    assert anchors_not_in("Device 3A is a phone.", table) == ["Device 3A"]
    prose = "Exhibit list of the court.\n3A was the room number."
    assert anchors_not_in("Exhibit 3A is a phone.", prose) == ["Exhibit 3A"]


def test_a_claim_may_count_the_row_it_tells_of():
    table = 'Date  From  Message\nJan. 22  9:15 p.m.  tk  "got 30"\nJan. 29  1:02 a.m.  pp  "bad"'
    right = "Row 2 of the table shows that pp wrote at 1:02 a.m."
    assert without_row_numbers(right, table) == right.replace("Row 2", "row")
    for wrong in (
        "Row 1 of the table shows that pp wrote at 1:02 a.m.",
        "Row 3 of the table shows that pp wrote at 1:02 a.m.",
        "Row 2 of the table shows that pp wrote.",  # nothing to check the count by
    ):
        assert without_row_numbers(wrong, table) == wrong


def test_a_claim_that_only_gives_a_tables_title_is_no_claim():
    assert only_a_title("Table 1 lists selected Telegram messages from Target Phone 1.")
    assert only_a_title("The table lists the calls and texts of Phone A with (555) 555-0118.")
    assert not only_a_title("Table 1 lists every call between TN1 and TN2 on July 7, 2026.")
    assert not only_a_title("The table lists an outgoing call at 1304 on April 11, 2026.")
    assert not only_a_title('The table lists an incoming text with the words "how heavy".')
    assert not only_a_title("Table 1 shows that TN1 and TN2 were in contact eight times.")


HALF = "REYES called DIAZ {} on March 3, 2026."


@pytest.mark.parametrize(
    ("when", "right", "wrong"),
    [
        ("between 9:05 and 10:15 p.m.", "9:05 p.m.", "9:05 a.m."),
        ("from 9 to 11 AM", "9 AM", "9 PM"),
        ("at 9:05-10:15 p.m.", "9:05 p.m.", "9:05 a.m."),
        ("at 9:05-10:15 p.m.", "10:15 p.m.", "10:15 a.m."),
        ("at 9:05 \u2013 10:15 p.m.", "9:05 p.m.", "9:05 a.m."),
        ("at 9:05 or 9:11 p.m.", "9:05 p.m.", "9:05 a.m."),
        # the first hour is the later one on the clock: the half before
        ("between 11:30 and 1:15 a.m.", "11:30 p.m.", "11:30 a.m."),
        ("from 9 until 5 p.m.", "9 a.m.", "9 p.m."),
        ("from 12:10 to 1:15 a.m.", "12:10 a.m.", "12:10 p.m."),
        ("from 11 to 12 p.m.", "11 a.m.", "11 p.m."),
        # each has its own
        ("between 9:05 a.m. and 10:15 p.m.", "9:05 a.m.", "9:05 p.m."),
    ],
)
def test_the_first_time_of_a_range_takes_its_half_of_the_day_from_the_second(when, right, wrong):
    para = HALF.format(when)
    assert names_not_in(HALF.format("at " + right), para) == []
    assert names_not_in(HALF.format("at " + wrong), para) == [wrong]
    assert names_not_in(para, para) == []


@pytest.mark.parametrize(
    ("para", "claim", "marked"),
    [
        # no half of the day is written for either
        ("between 9:05 and 10:15", "at 9:05 p.m.", ["9:05 p.m."]),
        ("between 9:05 and 10:15", "between 9:05 and 10:15", []),
        # a list out of order says nothing for certain about the first
        ("at 11:58 and 12:03 a.m.", "at 11:58 a.m.", ["11:58 a.m."]),
        ("at 11:58 and 12:03 a.m.", "at 11:58 and 12:03 a.m.", []),
        # the claim's own range changes the half of the first
        ("from 9:05 a.m. to 10:15 p.m.", "between 9:05 and 10:15 p.m.", ["9:05 and 10:15 p.m."]),
        ("from 9:05 p.m. to 10:15 p.m.", "between 9:05 and 10:15 p.m.", []),
    ],
)
def test_a_half_of_the_day_the_paragraph_does_not_settle_is_marked(para, claim, marked):
    assert names_not_in(HALF.format(claim), HALF.format(para)) == marked


@pytest.mark.parametrize(
    "text",
    [
        "Table 1 lists 14 calls between VOSS and ROSS on March 5, 2026.",
        "Table 1 lists fourteen calls from (555) 555-0118.",
        "Table 2 lists 1,204 WhatsApp messages from Target Phone 1.",
        "The table lists a dozen outgoing text messages.",
        "The table sets out twenty-three of the calls.",
        "Table 1 lists calls from two phones.",
        "Table 1 lists a total of 9 contacts between TN1 and TN2.",
        "Table 1 lists a missed call from VOSS to ROSS.",
    ],
)
def test_a_count_in_a_table_is_a_claim(text):
    assert not only_a_title(text)


@pytest.mark.parametrize(
    "text",
    [
        "Table 14 lists selected calls between VOSS and ROSS.",
        "Table 1 lists messages from Item 2 and Phone 3 to (555) 555-0118.",
        "Table 1 lists a selection of Telegram messages from March 5, 2026.",
        "Table 2 sets out the call log of Exhibit 3A.",
    ],
)
def test_a_number_that_counts_nothing_leaves_a_title(text):
    assert only_a_title(text)


@pytest.mark.parametrize(
    ("text", "para", "kept"),
    [
        ("The call lasted 6 minutes.", "The call lasted six minutes.", True),
        ("The 6-minute call was the last.", "The call lasted six minutes.", True),
        ("REYES made 23 missed calls.", "REYES made twenty-three calls.", True),
        # the word counts something else, or is a part of another number
        ("The call lasted 6 minutes.", "REYES sent six photographs.", False),
        ("REYES made 6 calls.", "REYES made sixty-six calls.", False),
        # the same digits also stand in a date the paragraph does not have
        ("On May 6 the call lasted 6 minutes.", "The call lasted six minutes.", False),
    ],
)
def test_digits_for_a_number_written_as_a_word(text, para, kept):
    shown = without_worded_numbers(text, para)
    assert (not digit_runs(shown) - digit_runs(para)) is kept


def test_a_month_written_the_other_way_is_the_same_month():
    para = "REYES called PETROV on Mar. 11, 2024 and on December 2, 2024."
    assert names_not_in("REYES called PETROV on March 11, 2024 and Dec. 2, 2024.", para) == []
    assert names_not_in("REYES called PETROV on March 2, 2024.", para) == ["March 2"]


@pytest.mark.parametrize(
    ("paragraph", "text"),
    [
        ("PETROV wrote ″meet at 9″.", "PETROV wrote ″meet at 9″."),
        ("PETROV wrote ″meet at 9″.", 'PETROV wrote "meet at 9".'),
        ("PETROV wrote ″ok″ and ″at 9″ to REYES.", "PETROV wrote ″at 9″ to REYES."),
        ("PETROV wrote ″at 9″, then ″ok″.", "PETROV wrote ″at 9″, then ″ok″."),
        ("PETROV wrote ″a 24″ screen came″.", 'PETROV wrote "a 24″ screen came".'),
        ("PETROV sold REYES a 24″ screen.", "PETROV sold REYES a 24″ screen."),
        ("Items 01 through 03 were seized.", "Items 01 and 03 were seized."),
        ("Items 08 through 12 were seized.", "Items 08 and 12 were seized."),
        ("Items 1 through 3 were seized.", "Item 1 and Item 3 were seized."),
    ],
)
def test_double_primes_in_pairs_and_padded_ranges_keep_the_claim(paragraph, text):
    assert not drops(text, paragraph)


@pytest.mark.parametrize(
    ("paragraph", "text"),
    [
        ("PETROV wrote ″meet at 9″.", "PETROV wrote ″meet at 8″."),
        ("PETROV wrote to REYES.", "PETROV wrote ″meet at 9″ to REYES."),
        ("Items 01 through 03 were seized.", "Item 04 was seized."),
    ],
)
def test_double_primes_in_pairs_and_padded_ranges_let_no_made_up_one_in(paragraph, text):
    assert drops(text, paragraph)
