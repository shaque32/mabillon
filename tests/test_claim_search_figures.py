"""One rule for a figure: its number, its scale, its unit or currency and its whole written form.
Every kind of figure by every way of getting it wrong, both ways round, and the forms that say the
same, which must pass. Every name, number and text is made up."""

from __future__ import annotations

import pytest

from core.audit.claim_figures import read, whole
from tests.test_claim_search_checks import NOW
from tests.test_claim_search_wrong_details import _phone, _shown

# what a message says, how a claim may say the same, and what is another figure
KINDS: dict[str, tuple[list[str], list[str]]] = {
    "days": (
        ["3 days", "three days"],
        ["30 days", "8 days", "13 days", "3 hours", "3 weeks", "3 months", "2.5 days"],
    ),
    "weeks": (["2 weeks", "two weeks", "14 days"], ["12 days", "20 weeks", "2 days", "2 months"]),
    "hours": (
        ["2 and a half hours", "two and a half hours", "2.5 hours", "150 minutes"],
        ["3 hours", "25 hours", "2 hours", "2.5 days", "half an hour"],
    ),
    "an hour and more": (
        ["an hour and a half", "90 minutes", "1.5 hours", "1 hour and 30 minutes"],
        ["an hour", "2 hours", "30 minutes", "19 minutes"],
    ),
    "years": (["6 years", "six years", "72 months"], ["16 years", "6 months", "60 years"]),
    "dollars": (
        ["$1,200", "1200 dollars", "$1200", "1,200 bucks", "$1.2k", "twelve hundred dollars"],
        ["$1,020", "$2,100", "$120", "$12,000", "€1,200", "1200 pounds", "$1.2 million"],
    ),
    "euros": (["300 euros", "€300"], ["$300", "300 dollars", "£300", "300 pounds", "€30", "€330"]),
    "pounds": (["£40", "40 quid", "40 pounds"], ["$40", "€40", "£14", "£400"]),
    "cents": (["$14.50", "14.50 dollars"], ["$14.05", "$145", "$1,450", "$14"]),
    "millions": (
        ["$1.2 million", "$1.2M", "$1,200,000"],
        ["$1.2 billion", "$1.2 trillion", "$2.1 million", "$1.2", "$1,200", "$12 million"],
    ),
    "spaced": (["$1 000", "$1,000", "$1000", "a thousand dollars"], ["$1", "$100", "$10 000"]),
    "a hundred and": (
        ["$150", "a hundred and fifty dollars", "hundred and fifty dollars"],
        ["$50", "$100", "$115", "150 euros"],
    ),
    "grams": (
        ["5 grams", "5g", "five grams"],
        ["5 ounces", "15 grams", "5 kilos", "5 pounds", "50 grams", "half a gram"],
    ),
    "ounces": (["8 ounces", "8 oz", "half a pound"], ["8 pounds", "18 ounces", "8 grams"]),
    "half a pound": (
        ["1/2 pound", "half a pound", "half pound", "0.5 lbs"],
        ["1 pound", "2 pounds", "12 pounds", "1.5 pounds", "half an ounce", "a quarter pound"],
    ),
    "one and a half": (
        ["1 1/2 pounds", "1½ pounds", "1.5 pounds", "a pound and a half"],
        ["1 pound", "11 pounds", "2 pounds", "15 pounds", "half a pound"],
    ),
    "miles": (["7 miles", "seven miles"], ["17 miles", "7 feet", "7 kilometers", "70 miles"]),
    "percent": (["20%", "20 percent", "twenty percent"], ["2%", "12 percent", "20 dollars"]),
    "room": (
        ["room 214"],
        ["room 241", "room 14", "room 21", "room 2140", "room 421"],
    ),
    "unit": (["apt 12", "unit 12", "apartment 12"], ["unit 21", "apt 2", "suite 120"]),
    "a place with a letter": (
        ["apt 5B", "apartment 5b", "unit 5B"],
        ["apt 6B", "apt 5C", "apt 15B", "#6B", "unit B5"],
    ),
    "a gate": (["gate B12", "gate B-12"], ["gate B13", "gate C12", "gate B2"]),
    "yen": (["300 yen", "¥300", "JPY 300"], ["300 dollars", "$300", "300 pesos", "300 rupees"]),
    "a currency no list knows": (["300 quatloos", "300 Quatloos"], ["300 dollars", "€300"]),
    "naira": (["300 naira"], ["300 dollars", "$300", "300 euros"]),
    "kwacha": (["300 kwacha"], ["300 dollars", "$300"]),
    "birr": (["300 birr"], ["300 dollars", "$300"]),
    "som": (["300 som"], ["300 dollars", "$300"]),
    "taka": (["300 taka"], ["300 dollars", "$300"]),
    "ringgit": (["300 ringgit"], ["300 dollars", "$300"]),
    "dong": (["300 dong"], ["300 dollars", "$300"]),
    "pula": (["300 pula"], ["300 dollars", "$300"]),
    "another dollar": (["HK$300"], ["$300", "300 dollars", "MX$300", "NT$300"]),
    "a peso sign": (["MX$300"], ["$300", "300 dollars"]),
    "a sign no list knows": (["₦300"], ["$300", "300 dollars", "€300"]),
    "a code no list knows": (["KES 300"], ["$300", "300 dollars"]),
    "rubles in other letters": (["300 рублей", "300 rubles", "300 ₽"], ["$300", "300 dollars"]),
    "a floor by its place": (["the 3rd floor", "the third floor"], ["the 4th floor", "floor 4"]),
    "a floor by its number": (["floor 3"], ["the fourth floor", "floor 4"]),
    "a door by its place": (["the 3rd door"], ["the 4th door"]),
    "a row by its place": (["the 3rd row"], ["the 4th row"]),
    "a VIN": (["vin 1HGCM82633A004352"], ["vin 1HGCM82633A004353", "vin 1HGCM82633A00435"]),
    "a code": (["code ab12cd34", "code AB12CD34"], ["code ab12cd35", "code ab12cd3"]),
    "won": (["300 won"], ["300 dollars", "300 yen"]),
    "coins": (["0.5 btc", "0.5 bitcoin"], ["0.5 eth", "0.5 dollars"]),
    "Canadian dollars": (["C$300", "300 CAD", "CAD 300"], ["$300", "300 dollars", "USD 300"]),
    "the currency first": (["EUR 300", "300 euros"], ["$300", "USD 300", "GBP 300"]),
    "a volume": (["5 liters", "five litres"], ["5 gallons", "5 quarts", "15 liters"]),
    "one of a unit": (["a kilo", "one kilo", "1 kilogram"], ["a pound", "1 gram", "5 pounds"]),
    "one of a length": (["a mile", "one mile"], ["a kilometer", "a yard"]),
    "what is counted": (["20 pills", "twenty pills"], ["20 grams", "20 bags", "20 phones"]),
    "of them": (["3 of them", "three of those"], ["30 of them", "13 of them"]),
    "a plate": (["plate ABC 1234", "plate ABC1234"], ["plate ABD 1234", "plate ABC 1243"]),
    "nth": (["the 3rd", "the third"], ["the 23rd", "the 13th", "the 30th"]),
}
FRAMES = (", asking for {}", ", that it was {}", ", regarding {}", ", offering {} at the shed")
SAME = [(k, a, b) for k, (same, _) in KINDS.items() for a in same for b in same]
OTHER = [
    (k, *pair) for k, (same, other) in KINDS.items() for a in same for b in other
    for pair in ((a, b), (b, a))
]  # fmt: skip


def _read(message: str, said: str, frame: str) -> str:
    p = _phone()
    claim = f"ADEYEMI texted QUILL on March 4, 2026{frame.format(said)}."
    return _shown(p, claim, p.message("03-04 10:00", f"ok {message} then"))


@pytest.mark.parametrize("frame", FRAMES)
def test_another_figure_than_the_message_gives_is_refused(frame: str):
    passed = [x for x in OTHER if not _read(x[1], x[2], frame)]
    assert passed == []


@pytest.mark.parametrize("frame", FRAMES)
def test_the_same_figure_in_another_form_passes(frame: str):
    refused = [(x, why) for x in SAME if (why := _read(x[1], x[2], frame))]
    assert refused == []


@pytest.mark.parametrize(
    ("message", "said", "fine"),
    [
        # a day of what is told is one the message names, and never only that of its sending
        ("pickup 3/14", "a pickup on 3/14", True),
        ("pickup 3/14", "a pickup on March 14", True),
        ("pickup march 14", "a pickup on 3/14", True),
        ("pickup sunday", "a pickup on March 8", True),
        ("pickup", "a pickup on March 4", True),
        ("pickup 3/14", "a pickup on 3/15", False),
        ("pickup 3/14", "a pickup on 4/14", False),
        ("pickup 3/14", "a pickup on March 4", False),
        ("pickup march 14", "a pickup on March 4", False),
        ("pickup march 14", "a pickup on March 15", False),
        # two numbers side by side are not one, and a key opens a door
        ("room 4 200 dollars", "$4,200", False),
        ("room 4 200 dollars", "$200", True),
        ("bring the 3 keys", "3000 grams", False),
        ("bring the 3 keys", "3 keys", True),
        # a length of credit is what somebody wrote, and no time between two records
        ("i will pay in 3 days", "30 days of credit", False),
        ("i need 30 days of credit", "30 days of credit", True),
        ("room 214B", "room 214", False),
        ("room 214", "room 214B", False),
        ("4 people", "room 4", False),
        ("$20-30", "$20-300", False),
        # what gives no other kind of figure passes
        ("send 300", "$300", True),
        # a currency, a thing or a length that no message names is not added to its number
        ("send 300", "300 euros", False),
        ("send 300", "300 naira", False),
        ("20 for the lot", "20 pills", False),
        ("bring the lamp", "a pound", False),
        ("a zip", "an ounce", False),
        ("1 key", "a pound", False),
        ("a brick", "a kilo", False),
        ("the package arrives in 3 days", "30 days later", False),
        ("300 tmrw", "$300", True),
        ("300 bro", "$300", True),
        ("send$300", "$300", True),
        ("the 2 outboards", "two outboard motors", True),
        ("20 blue pills", "20 pills", True),
        ("4 ppl", "four people", True),
        ("300 thanks", "$300", True),
        ("300 dollars", "a 300 payment", True),
    ],
)
def test_a_figure_of_something_else(message: str, said: str, fine: bool):
    for frame in (", asking about {}", ", regarding {}"):
        why = _read(message, said, frame)
        assert (why == "") is fine, why


_CODES = [  # a message, what it says, and other things of the same kind that it does not say
    ("send R300 tonight", ["R300"], ["$300", "Q300", "€300"]),
    ("send S/300 tonight", ["S/300"], ["$300"]),
    ("send Bs300 tonight", ["Bs300"], ["$300"]),
    ("send $U300 tonight", ["$U300"], ["$300"]),
    ("send 300 dollars tonight", ["$300"], ["300 shilling", "300 rs", "zł300", "300 lamps"]),
    (
        "ticket 44821",
        ["ticket number 44821", "ticket 44821"],
        ["ticket number 44812", "ticket number 54821", "ticket 44812", "invoice number 44812"],
    ),
    ("ext 4412", ["extension 4412"], ["extension 4421"]),
    ("vin 1HGCM82633A004352", ["a VIN ending in 004352"], ["a VIN ending in 004353"]),
    ("model X-200", ["model X-200", "model X200"], ["model X-300", "model X300", "model X-20"]),
    ("ref 9X7Y5Z", ["the reference 9X7Y5Z"], ["the reference 9X7Y5", "the reference 9X7Y6Z"]),
    ("behind the 2nd dumpster", ["the second dumpster"], ["the third dumpster"]),
    ("the third stall", ["the third stall", "the 3rd stall"], ["the fourth stall"]),
    ("the 3rd booth", ["the third booth"], ["the second booth", "the 13th booth"]),
    ("on the 5th shelf", ["the fifth shelf"], ["the 4th shelf"]),
    ("room 214", ["room 214", "room number 214"], ["room 241", "room number 241"]),
    ("case 12 is done", ["case 12"], ["case 21"]),
    ("locker #77", ["locker #77", "locker 77"], ["locker #76", "locker 76"]),
    ("flight 1187", ["flight 1187"], ["flight 1178", "flight number 1178"]),
    *(
        (f"send {c}300 tonight", [f"{c}300", f"{c.strip()} 300"], ["$300", "€300", "300 dollars"])
        for c in ("R ", "Q ", "K ", "Bs ", "S/ ", "$U ", "Kz ", "L ", "Br ", "Ft ", "lei ", "Rs. ")
    ),
    ("send $300 tonight", ["$300"], ["R 300", "Q 300", "K 300", "L 300", "N 300", "Rs.300"]),
    ("can u add 300", ["$300"], ["R 300"]),
    ("flight XJ-9", ["flight XJ-9", "flight XJ9"], ["flight XJ-8"]),
    ("the code TX-4", ["the code TX-4"], ["the code TX-5"]),
    ("the code CS-1", ["the code CS-1"], ["the code CS-2"]),
    ("model SUBJECT-2", ["model SUBJECT-2"], ["model SUBJECT-3"]),
    ("seat 2A", ["seat 2A"], ["seat 3A", "seat 2B", "seat 2"]),
    ("row 12a", ["row 12A"], ["row 13A"]),
    ("item 2A", ["item 2A"], ["item 3A"]),
    ("bus 4X", ["bus 4X"], ["bus 5X"]),
    ("bin R2D2", ["bin R2D2"], ["bin R2D3"]),
    ("pin 0042", ["pin 0042"], ["pin 42", "pin 0043"]),
    ("pin 42", ["pin 42"], ["pin 0042"]),
    ("9 to 5", ["9 to 5"], ["8 to 5"]),
    ("take half", ["half"], ["a third"]),
    ("a 9mm", ["a 9mm"], ["a 10mm"]),
]


@pytest.mark.parametrize(("message", "same", "others"), _CODES, ids=[x[0] for x in _CODES])
def test_a_number_is_compared_whole_whatever_word_or_sign_stands_by_it(message, same, others):
    for frame in (", saying {}", ", asking about {}"):
        for said in same:
            assert _read(message, said, frame) == "", said
        for said in others:
            assert _read(message, said, frame), said


@pytest.mark.parametrize(
    ("message", "same", "others"),
    [
        ("marco was there", ["Marco"], ["Mario", "Martin", "Martha", "Marcus"]),
        ("daniel was there", ["Daniel"], ["Danielle", "Dan"]),
        ("chris was there", ["Chris"], ["Christine"]),
        ("jose was there", ["Jose"], ["Josh"]),
        ("al was there", ["Al"], ["Alan"]),
        ("at mapleview by noon", ["Maple View"], ["Maplewood", "Maple Grove"]),
        ("the harbor diner at noon", ["Harbor Diner"], ["Harvey"]),
        # names that are also words
        ("marc was there", ["Marc"], ["Mark", "Will", "Summer", "June"]),
        ("mark was there", ["Mark"], ["Marc", "April"]),
        ("will is late", ["Will"], ["Bill", "Mark"]),
        ("june will pay", ["June"], ["May", "August", "Will Smith"]),
        ("merry xmas", ["Christmas"], ["Easter"]),
    ],
)
def test_a_name_is_held_in_full_and_not_by_its_first_letters(
    message: str, same: list[str], others: list[str]
):
    for frame in (", saying that {} was there", ", asking about {}"):
        assert [n for n in same if _read(message, n, frame)] == []
        assert [n for n in others if not _read(message, n, frame)] == []


@pytest.mark.parametrize("message", ["rent due 6/1/26", "rent due june 1"])
@pytest.mark.parametrize("said", ["the rent was due in June 2026", "the rent was due June 1"])
def test_a_month_that_says_when_is_no_name(message: str, said: str):
    assert _read(message, said, ", saying that {}") == ""


@pytest.mark.parametrize(
    ("claim", "fine"),
    [
        ("ADEYEMI texted QUILL about a pickup on March 14, 2026.", True),
        ("ADEYEMI texted QUILL about a pickup on March 4, 2026.", False),
        ("ADEYEMI texted QUILL about the lamp on March 4, 2026.", True),
        ("On March 4, 2026, ADEYEMI texted QUILL about the lamp on March 4.", False),
    ],
)
def test_the_day_of_what_a_message_tells_is_the_one_it_names(claim: str, fine: bool):
    p = _phone()
    got = _shown(p, claim, p.message("03-04 10:00", "pickup march 14, bring the lamp"))
    assert (got == "") is fine, got


def test_a_name_an_expert_entered_for_somebody_is_theirs():
    claim = "ADEYEMI texted QUILL on March 4, 2026, saying that Marco was there."
    for alias, fine in (("Marky", True), ("Marty", False)):
        p = _phone()
        p.person("marco", "Marco Vane")
        p.conn.execute(
            "INSERT INTO person_aliases VALUES ('person:marco', ?, 'expert:T', ?)", (alias, NOW)
        )
        assert (_shown(p, claim, p.message("03-04 10:00", "marky was there")) == "") is fine, alias


@pytest.mark.parametrize(
    ("text", "value", "families"),
    [
        ("hundred and fifty", 150, set()),
        ("two hundred and fifty", 250, set()),
        ("three quarters of an ounce", 0.75, {"ounces"}),
        ("half a million dollars", 500_000, {"dollars"}),
        ("half a dozen", 6, set()),
        ("5k", 5000, set()),
        (".5 grams", 0.5, {"grams"}),
        ("40 pounds", 40, {"pounds sterling", "ounces"}),
        ("5 feet 10 inches", 70, {"inches"}),
    ],
)
def test_a_figure_is_read_whole(text: str, value: float, families: set[str]):
    (f,) = read(whole(text))
    assert f.value == value and {x for x, _ in f.units} == families


def test_a_range_gives_both_its_ends_and_no_other():
    for said, fine in (("2-3 days", True), ("2 to 3 days", True), ("23 days", False),
                       ("5 days", False), ("3 days", False)):  # fmt: skip
        assert (_read("ready in 2-3 days", said, ", offering {}") == "") is fine, said


@pytest.mark.parametrize(
    ("text", "claim"),
    [
        ("hi", "Ten days later, on March 4, 2026, ADEYEMI texted QUILL."),
        ("see u tmrw", "ADEYEMI texted QUILL on March 4, 2026, about meeting on the 5th."),
        ("send 300", "ADEYEMI texted QUILL on March 4, 2026, asking for $300."),
        ("the tall clock, 2,350 flat", "ADEYEMI texted QUILL on March 4, 2026, of a flat 2,350."),
    ],
)
def test_what_no_message_gives_another_figure_for_passes(text: str, claim: str):
    p = _phone()
    got = _shown(p, claim, p.message("03-04 10:00", text))
    assert "stands in no message" not in got


VERBS = (
    "saying that {} was there", "about {}", "naming {} as the buyer", "identifying {}",
    "calling the driver {}", "and named {}", "blaming {}", "in reference to {}", "vouching for {}",
)  # fmt: skip
NAMES = [
    ("marco was there", "Marcos"), ("marcos was there", "Marco"), ("marco was there", "Mario"),
    ("jon was there", "John"), ("gabriel was there", "Gabriela"), ("ivan was there", "Ivana"),
    ("marco diaz was there", "Marco Ruiz"), ("marco was there", "Marco Diaz"),
    ("bring the lamp to the shed", "Mario"), ("bring the lamp to the shed", "MARIO"),
    ("bring the lamp to the shed", "Lind"), ("bring the lamp to the shed", "LIND"),
    ("he was there", "Mario"), ("Марко был там", "Mario"), ("мария была там", "Marina"),
]  # fmt: skip


@pytest.mark.parametrize("words", VERBS)
def test_a_name_is_one_a_message_gives_whatever_verb_carries_it(words: str):
    claim = "ADEYEMI texted QUILL on March 4, 2026, {}."
    for text, name in NAMES:
        p = _phone()
        why = _shown(p, claim.format(words.format(name)), p.message("03-04 10:00", text))
        assert why, (text, name)
    for text, name in (
        ("marco was there", "Marco"), ("marco's truck was there", "Marco"),
        ("marco diaz was there", "Marco Diaz"), ("kim has it", "KIM"),
    ):  # fmt: skip
        p = _phone()
        why = _shown(p, claim.format(words.format(name)), p.message("03-04 10:00", text))
        assert why == "", (text, name)


OF_IT = "A text to the phone on March 4, 2026 gave the {} {}."


@pytest.mark.parametrize(("said", "claim", "ok"), [
    ("your code: 439-895", "The code texted to the phone on March 4, 2026 was {}.",
     {"439-895": True, "439895": True, "439-985": False, "439-89": False}),
    ("your code: 439895", "The code texted to the phone on March 4, 2026 was {}.",
     {"439-895": True, "439-985": False}),
    ("case 25-1187", OF_IT.format("case number", "{}"), {"25-1187": True, "25-1178": False}),
    ("card 4111-1111-1111-1112", OF_IT.format("card number", "{}"),
     {"4111-1111-1111-1112": True, "4111-1111-1111-1121": False}),
    # a date written with hyphens is a date, and a phone number is known by its last ten digits
    ("due 3/4/2025", OF_IT.format("date", "{}"), {"2025-03-04": True, "2025-03-05": False}),
    ("due 2025-03-04", OF_IT.format("date", "{}"), {"3/4/2025": True, "3/5/2025": False}),
    ("call (212) 555-0142", OF_IT.format("number", "{}"),
     {"555-0142": True, "212-555-0142": True, "+1 212 555 0142": True, "555-0124": False}),
    ("between 100 and 200 dollars", OF_IT.format("price", "{}"), {"100-200 dollars": True}),
])  # fmt: skip
def test_digits_joined_by_hyphens_are_compared_whole(said, claim, ok):
    p = _phone()
    text = p.message("03-04 10:00", said)
    for number, right in ok.items():
        assert (_shown(p, claim.format(number), text) == "") is right, number
