"""What code alone does with a claim of the whole-document reader (core/claims/whole/): which way of
writing a day, a name, a number or a quotation it lets pass, what it refuses, and what it marks for
the next reader. No model runs. All documents here are made up."""

from __future__ import annotations

import itertools

import pytest

from core.claims.whole import checked
from core.claims.whole.claim import Claim, as_dict
from core.claims.whole.dates import days_in
from core.claims.whole.document import Doc
from core.claims.whole.marks import marks, settle


def doc_of(*texts: str) -> Doc:
    return Doc({"paragraphs": [{"i": i, "page": 1, "text": t} for i, t in enumerate(texts, 1)]})


def settled(doc: Doc, p: int, text: str, kind: str = "event") -> tuple[Claim, bool]:
    """The claim after code has completed it, and whether the product's own check keeps it."""
    c = Claim(1, p, (1,), text, kind, [], "w")
    settle(doc, c, [])
    kept, _ = checked.kept([as_dict(c, doc)], doc.texts)
    return c, bool(kept) and not c.fails


WAYS_OF_A_DAY = [
    "March 9, 2026",
    "Mar. 9, 2026",
    "March 9th, 2026",
    "9 March 2026",
    "9th of March 2026",
    "3/9/2026",
    "03/09/2026",
    "3/9/26",
    "03/09/26",
    "03-09-2026",
    "3-9-26",
    "03.09.2026",
    "2026-03-09",
    "2026/03/09",
    "09MAR26",
    "09MAR2026",
    "09-Mar-2026",
    "9-Mar-26",
    "MARCH 9, 2026",
    "March 9",
    "3/9",
    "03/09",
]


@pytest.mark.parametrize(
    "also", ["", "The report is dated 04/01/26.", "The report is dated 2026-04-01."]
)
def test_a_day_stays_the_same_day_however_the_document_and_the_claim_write_it(also):
    wrong = []
    for there, here in itertools.product(WAYS_OF_A_DAY, WAYS_OF_A_DAY):
        doc = doc_of(
            f"On {there} Lena Marsh called 555-0101 from the gray Motorola. {also}".strip(),
            "The gray Motorola was locked.",
        )
        c, passes = settled(doc, 1, f"On {here} Lena Marsh called 555-0101 from the gray Motorola.")
        got = days_in(c.text)
        if (
            not passes
            or len(got) != 1
            or got[0].days != {(3, 9)}
            or got[0].year not in (2026, None)
        ):
            wrong.append((there, here, c.text))
    assert wrong == []


NAMES = [  # what paragraph 1 says, what paragraph 2 says, the claim of paragraph 2
    (
        "DEFENDANT: NÚÑEZ-ORTIZ, JOSÉ Á.",
        "NÚÑEZ-ORTIZ had a Samsung S21.",
        "José Á. Núñez-Ortiz had a Samsung S21.",
    ),
    (
        "Suspect Sean O’Dell was met at the door.",
        "O’DELL gave the passcode of the iPhone.",
        "Sean O'Dell gave the passcode of the iPhone.",
    ),
    (
        "KEVIN MCCARTHY JR. is the subject.",
        "MCCARTHY had the phone.",
        "Kevin McCarthy Jr. had the phone.",
    ),
    (
        "DESHAWN DE LA CRUZ III, DOB 1/1/90.",
        "DE LA CRUZ texted 555-0101.",
        "DeShawn de la Cruz III texted 555-0101.",
    ),
    (
        "Pieter van der Berg lives there.",
        "VAN DER BERG owns the Nokia.",
        "Pieter van der Berg owns the Nokia.",
    ),
    (
        "Witness Mary-Jo St. John was at home.",
        "ST. JOHN saw the text.",
        "Mary-Jo St. John saw the text.",
    ),
    (
        "Ofc. LaToya Mc Neil #88 wrote this.",
        "I called 555-0101.",
        "Ofc. LaToya Mc Neil called 555-0101.",
    ),
    (
        "Det. Sgt. A.J. Brückner-Voß, Unit 4.",
        "I searched the phone.",
        "Det. Sgt. A.J. Brückner-Voß searched the phone.",
    ),
    (
        "Suspect: LI, Xiaoming (Kevin)",
        "LI's WeChat ID is lixm88.",
        "Xiaoming Li's WeChat ID is “lixm88”.",
    ),
    (
        "Suspect 1 - Abdul-Rahman AL-SAYED",
        "S1 texted “ok”.",
        "Abdul-Rahman Al-Sayed (S1) texted “ok”.",
    ),
    (
        "Ms. Ashby’s sister Renée was there.",
        "Renée has an iPhone 11.",
        "Renee, Ms. Ashby's sister, has an iPhone 11.",
    ),
    (
        "SA Tomás Iñíguez (HSI)",
        "SA Iñíguez got the records of 555-0101.",
        "SA Tomas Iniguez got the records of 555-0101.",
    ),
    (
        "I am Deputy U.S. Marshal Ona Whitefeather.",
        "I have the phone.",
        "Deputy U.S. Marshal Ona Whitefeather has the phone.",
    ),
    (
        "The victim is D.R., age 14.",
        "D.R.'s mother found the messages on the iPad.",
        "D.R.'s mother found the messages on the iPad.",
    ),
    (
        "Witness “Smurf” (true name unknown)",
        "Smurf called 555-0101.",
        "“Smurf” (true name unknown) called 555-0101.",
    ),
    (
        "COMPLAINANT: PATEL, NEHA",
        "COMPLT STATES HER IPHONE WAS ON THE BUS.",
        "Neha Patel (Complt) states that her iPhone was on the bus.",
    ),
    (
        "Ryan T. Holloway a/k/a “Rizzo”",
        "HOLLOWAY's phone is 555-0101.",
        "The phone number of Ryan T. Holloway, also known as “Rizzo”, is 555-0101.",
    ),
    (
        "CHARLES “CHUCK” D’ANGELO",
        "D’ANGELO sent the Zelle payment of $40.",
        "Charles “Chuck” D'Angelo sent the Zelle payment of $40.",
    ),
    (
        "Mr. and Mrs. Oyelaran-Whitcombe",
        "Mrs. Oyelaran-Whitcombe has two phones.",
        "Mrs. Oyelaran-Whitcombe has two phones.",
    ),
    (
        "UC-3 is an undercover officer.",
        "UC-3 texted TT#2 at 9:15 p.m.",
        "UC-3 texted TT#2 at 9:15 p.m.",
    ),
    (
        "Target Telephone 1 (“TT1”) is 555-0188.",
        "TT1 called 555-0101 on May 2, 2024.",
        "TT1 (Target Telephone 1, 555-0188) called 555-0101 on May 2, 2024.",
    ),
    (
        "the SUBJECT PHONE, a blue LG",
        "The SUBJECT PHONE was off.",
        "The Subject Phone, a blue LG, was off.",
    ),
    (
        "Agents seized a phone (the “Bedroom Phone”).",
        "The Bedroom Phone has no SIM card.",
        "The Bedroom Phone has no SIM card.",
    ),
    (
        "Exhibit 4-B: a black iPhone XR",
        "4-B was locked.",
        "Exhibit 4-B, a black iPhone XR, was locked.",
    ),
    ("DEVICE-1 through DEVICE-3", "DEVICE-2 holds 14 videos.", "Device-2 holds 14 videos."),
]


@pytest.mark.parametrize(("first", "own", "text"), NAMES)
def test_a_name_may_be_written_as_the_document_introduces_it(first, own, text):
    c, passes = settled(doc_of(first, own, "The weather was cold."), 2, text)
    assert passes, c.fails


WAYS = [
    # own paragraph, other paragraph (or None), claim, should it be kept
    ("A call came from 5550102093 at 2120 hrs.", None, "555-010-2093 called at 2120 hrs.", True),
    ("A call came from +15550102093 at 2120 hrs.", None, "(555) 010-2093 called at 21:20.", True),
    ("A call came from +15550102093.", None, "A call came from +1 555-010-2093.", True),
    (
        "She called him.",
        "Her number is 555.010.2093, by the carrier.",
        "She (555-010-2093) called him.",
        True,
    ),
    (
        "There were 1,904 messages in the thread.",
        None,
        "There were 1904 messages in the thread.",
        True,
    ),
    (
        "There were 1904 messages in the thread.",
        None,
        "There were 1,904 messages in the thread.",
        True,
    ),
    ("The IMEI is 35 693803 564380 9.", None, "The IMEI of the phone is 356938035643809.", True),
    ("The call was at 1015 hrs.", None, "The call was at 10:15 p.m.", False),
    ("The call was at 2215 hrs.", None, "The call was at 10:15 p.m.", False),
    (
        "He used the account @lil_dre.99 that day.",
        None,
        "He used the account “lil_dre.99” that day.",
        True,
    ),
    (
        'He used the account "lil_dre.99" that day.',
        None,
        "He used the account “@lil_dre.99” that day.",
        True,
    ),
    (
        "He used the account $DRE-MONEY5 that day.",
        None,
        "He used the account $DRE-MONEY5 that day.",
        True,
    ),
    (
        "He used the account $DRE-MONEY5 that day.",
        None,
        "The account $DRE-MONEY5's owner used it that day.",
        True,
    ),
    ("He wrote where r u to her.", None, "He wrote “where r u?” to her.", True),
    ("He wrote where r u to her.", None, "He wrote “where r u,” to her.", True),
    ("He wrote where r u to her.", None, "He wrote to her, “where r u.”", True),
    (
        "She did not answer.",
        'He wrote "where r u" to her.',
        "She did not answer “where r u.” that day.",
        True,
    ),
    (
        "She did not answer.",
        "21:15 Dre: where r u 🔑",
        "She did not answer “where r u 🔑,” Dre's message.",
        True,
    ),
    ('He wrote "I\'m out front" to her.', None, "He wrote “im out front” to her.", True),
    ('He wrote "its done" to her.', None, "He wrote “it's done” to her.", True),
    (
        'He wrote "dont tell carla" to her.',
        None,
        "He wrote “never tell carla about the boat” to her.",
        False,
    ),
    ("He sent 5 texts.", "The house is 12 miles away.", "He sent 12 texts.", False),
    ("He sent some texts.", "The house is 12 miles away.", "He sent 12 texts.", False),
    ("He sent some texts.", "The house is 212 miles away.", "He sent 212 texts.", False),
    ("He sent some texts.", "She counted 12 texts from him.", "He sent 12 texts.", True),
    (
        "The Pixel was locked.",
        "Agents took a Google Pixel 6a (Item 3B).",
        "The Google Pixel 6a (Item 3B) was locked.",
        True,
    ),
    (
        "The Pixel was locked.",
        "Agents took a Google Pixel 6a (Item 3B).",
        "The Google Pixel 7 (Item 3B) was locked.",
        False,
    ),
    (
        "SMITH denied it.",
        "Agents met JOHN Q. SMITH-LEE at home.",
        "John Q. Smith-Lee denied it.",
        True,
    ),
    ("The phone hit tower 1127-2.", None, "The phone used tower 1127, sector 2.", True),
    (
        "V told me the phone was off.",
        "V (Dana Hill) called at 0900 hrs.",
        "V (Dana Hill) told the officer that the phone was off.",
        True,
    ),
]


@pytest.mark.parametrize(("own", "other", "text", "kept"), WAYS)
def test_another_way_of_writing_it_passes_and_another_fact_does_not(own, other, text, kept):
    c, passes = settled(doc_of(own, *([other] if other else [])), 1, text)
    assert passes is kept, (c.text, c.fails)


MARKED = doc_of(
    "AFFIDAVIT OF DETECTIVE RUTH SOLE",
    "At 7:07 a.m. Eastern on March 21, 2025, REYES texted MARSH, “bring the keys.” At 9:40 p.m. Eastern on March 23, 2025, MARSH texted REYES, “done with it.”",
    "MARSH told me that she had left the phone in the car all week.",
    "I believe that “the keys” are to the storage unit on Cole Street.",
    "On March 25, 2025 REYES sent MARSH a photo of a padlock, which I believe refers to the same storage unit, and she did not answer.",
    "The man in the photo appears to be Victor Lund.",
    "All times in this section are Pacific. The iPad was unlocked at 14:20 on April 2, 2025.",
    "Table 2. Calls of March 30, 2025",
    "Time (UTC)     To              Length\n14:05          404-555-0140    0:42\n15:10          404-555-0161    1:10",
    "Taken together, the messages show that REYES directed MARSH.",
    "The message of March 24, 2025 at 8:15 a.m. reads “lo tengo” [I have it].",
)
MARKS = [  # what should be marked ("" for nothing), entry, piece, claim
    ("time zone", 2, 1, "At 7:07 a.m. on March 21, 2025, REYES texted MARSH, “bring the keys.”"),
    ("", 2, 1, "At 7:07 a.m. Eastern on March 21, 2025, REYES texted MARSH, “bring the keys.”"),
    ("time zone", 7, 2, "The iPad was unlocked at 14:20 on April 2, 2025."),
    ("", 7, 2, "The iPad was unlocked at 14:20 Pacific on April 2, 2025."),
    ("time zone", 9, 2, "At 14:05 on March 30, 2025 there was a call to 404-555-0140 of 0:42."),
    ("", 9, 2, "At 14:05 UTC on March 30, 2025 there was a call to 404-555-0140 of 0:42."),
    (
        "",
        11,
        1,
        "The message of March 24, 2025 at 8:15 a.m. reads “lo tengo”, which is translated as “I have it.”",
    ),
    (
        "quotation marks",
        3,
        1,
        "MARSH told Det. Sole that she had “left the phone in the car all week.”",
    ),
    ("", 3, 1, "MARSH told Det. Sole that she had left the phone in the car all week."),
    ("another message's", 2, 1, "On March 23, 2025, REYES texted MARSH, “bring the keys.”"),
    (
        "another message's",
        2,
        2,
        "At 7:07 a.m. Eastern on March 23, 2025, MARSH texted REYES, “done with it.”",
    ),
    (
        "another message's",
        4,
        1,
        "Det. Sole believes that “the keys” in the text “bring the keys,” which REYES sent MARSH on March 23, 2025, are to the storage unit on Cole Street.",
    ),
    (
        "",
        4,
        1,
        "Det. Sole believes that “the keys” in the text “bring the keys,” which REYES sent MARSH at 7:07 a.m. Eastern on March 21, 2025, are to the storage unit on Cole Street.",
    ),
    (
        "belief",
        4,
        1,
        "“The keys” in the text “bring the keys” that REYES sent MARSH at 7:07 a.m. Eastern on March 21, 2025 are to the storage unit on Cole Street.",
    ),
    (
        "belief",
        5,
        1,
        "The photo of a padlock that REYES sent MARSH on March 25, 2025 refers to the storage unit on Cole Street.",
    ),
    ("", 5, 1, "On March 25, 2025 REYES sent MARSH a photo of a padlock, and she did not answer."),
    (
        "belief",
        6,
        1,
        "The man in the photo that REYES sent MARSH on March 25, 2025 is Victor Lund.",
    ),
    (
        "",
        6,
        1,
        "The man in the photo that REYES sent MARSH on March 25, 2025 appears to be Victor Lund.",
    ),
    ("which ones", 10, 1, "Taken together, the messages show that REYES directed MARSH."),
    (
        "",
        10,
        1,
        "Taken together, the texts between REYES and MARSH of March 21 to 25, 2025 show Det. Sole that REYES directed MARSH.",
    ),
    (
        "",
        10,
        1,
        "Taken together, the messages show Det. Sole that REYES directed MARSH; the affidavit does not say which it means, and tells of texts of March 21 and 23, 2025.",
    ),
]


@pytest.mark.parametrize(("want", "p", "s", "text"), MARKS)
def test_what_a_claim_loses_or_borrows_wrongly_is_marked(want, p, s, text):
    got = marks(MARKED, Claim(1, p, (s,), text, "event", [], "w"))
    assert len(got) == bool(want) and all(m.startswith(want) for m in got)


@pytest.mark.parametrize(
    ("text", "held"),
    [
        ("The Motorola sent three texts on the night of May 1, 2025.", False),
        ("The Motorola sent three texts on the night before May 2, 2025.", True),
    ],
)
def test_a_day_the_document_never_gives_is_refused(text, held):
    doc = doc_of(
        "On May 2, 2025, I took a Motorola from LENA MARSH. Exhibit 1 is its receipt.",
        "The night before, it had sent three texts.",
    )
    c, _ = settled(doc, 2, text, "count")
    assert (not c.fails) is held
