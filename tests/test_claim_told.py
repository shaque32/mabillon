"""What a claim says that somebody wrote: every number in it, whatever its kind, stands in the
message. "I was locked up in 2019" is no 2018, "meet at 8" no 9 o'clock, "60/40" no 50/50. Each
message with what a claim may say of it, where code reads that, and what it does not say. Every
name, number and text is made up."""

from __future__ import annotations

import pytest

from tests.test_claim_search_wrong_details import _phone, _shown

# what a message says: how a claim may put it ("" where code leaves even that open), and what is
# another number
SAID: dict[str, tuple[str, list[str]]] = {
    "i was locked up in 2019": (
        "saying that he was locked up in 2019",
        [
            "saying that he was locked up in 2018",
            "writing that he had been in jail in 2017",
            "telling QUILL that he was arrested in 2009",
        ],
    ),
    "bought it back in 2021": (
        "saying that he bought it in 2021",
        ["saying that he bought it in 2020", "stating that he bought it in 2012"],
    ),
    "its a 2019 honda accord": (
        "about a 2019 Honda Accord",
        [
            "about a 2018 Honda Accord",
            "describing the car as a 2018 Honda",
            "saying that it was a 2016 Honda Accord",
            "describing the car as a 2009 Honda Accord",
            "offering a 2018 Honda Accord",
        ],
    ),
    "meet me at 8": (
        "asking to meet at 8 o'clock",
        [
            "asking to meet at 9 o'clock",
            "asking to meet at nine o'clock",
            "telling QUILL to meet at 9 o'clock",
            "arranging to meet at 6 o'clock that evening",
            "arranging to meet at 9",
        ],
    ),
    "be there at 8pm": (
        "saying that he would be there at 8 p.m.",
        [
            "saying that he would be there at 9 o'clock",
            "saying that he would be there at nine o'clock",
            "saying he would be there at ten o'clock that night",
        ],
    ),
    "meet at quarter to 5": (
        "asking to meet at quarter to 5",
        [
            "asking to meet at a quarter past 5",
            "asking to meet at a quarter to 6",
            "asking to meet at half past 5",
            "asking to meet at quarter after 5",
        ],
    ),
    "meet at half past 6": (
        "asking to meet at half past 6",
        [
            "asking to meet at half past 7",
            "asking to meet at half past five",
            "asking to meet at quarter past 6",
        ],
    ),
    "we split it 60/40": (
        "proposing a 60/40 split",
        [
            "proposing a 50/50 split",
            "proposing a 70/30 split",
            "saying that they would split it 50/50",
            "agreeing to a 50-50 split",
            "agreeing to a 50/50 split",
            "saying they would split it 40/60",
        ],
    ),
    "send it to kris44@mail.test": (
        "giving the email address kris44@mail.test",
        [
            "giving the email address kris45@mail.test",
            "giving the email address kris44@gmail.test",
            "telling QUILL to send it to kris54@mail.test",
            "giving the address chris44@mail.test",
            "giving the email address kris4@mail.test",
            "giving the email address kris@mail.test",
        ],
    ),
    "send it to krisdoe@mail.test": (
        "giving the email address krisdoe@mail.test",
        [
            "giving the email address krisroe@mail.test",
            "giving the email address chrisdoe@mail.test",
            "giving the email address krisdoe@other.test",
        ],
    ),
    "cashapp me at $jaydee22": (
        "giving the Cash App name $jaydee22",
        [
            "giving the Cash App name $jaydee23",
            "giving the Cash App handle $jaydee2",
            "asking for payment to the Cash App account $jaydee222",
            "giving the Cash App tag $kaydee22",
        ],
    ),
    "my ig is @jaydee22": (
        "",
        [
            "giving the Instagram handle @jaydee23",
            "giving the username jaydee23",
            "giving the handle @jaydee",
        ],
    ),
    "go to acme77.test": (
        "giving the website acme77.test",
        ["giving the website acme78.test", "giving the website acme77.example"],
    ),
    "i get paid every 2 weeks": (
        "saying that he was paid every two weeks",
        [
            "saying that he was paid every week",
            "saying that he was paid every three weeks",
            "saying that he was paid every month",
            "saying that he was paid weekly",
            "saying that he was paid monthly",
        ],
    ),
    "i see her every 3 days": (
        "saying that he saw her every three days",
        [
            "saying that he saw her every day",
            "saying that he saw her daily",
            "saying he saw her every other day",
            "saying that he saw her every four days",
        ],
    ),
    "theres 2 of us": (
        "saying there were two of them",
        ["saying there were three of them", "saying that there were four of them"],
    ),
    "both of them came": (
        "saying that both of them came",
        [
            "saying that all three of them came",
            "saying that three of them came",
            "saying that one of them came",
            "saying that neither of them came",
        ],
    ),
    "me and 3 others": (
        "",
        ["saying that he and four others came", "saying that he and two others came"],
    ),
    "bring a couple hundred": (
        "asking for a couple hundred dollars",
        [
            "asking for a couple thousand dollars",
            "asking for several hundred dollars",
            "asking for a few thousand dollars",
        ],
    ),
    "i got a few hundred": (
        "saying he had a few hundred dollars",
        ["saying he had a few thousand dollars", "saying he had several thousand dollars"],
    ),
    "i need two zips": (
        "asking for two zips",
        ["asking for one zip", "asking for an ounce", "asking for three zips"],
    ),
    "got the 30s": (
        "saying that he had the 30s",
        ["saying that he had the 10s", "saying that he had 15s", "saying he had the 20s"],
    ),
    "the percs are 30s": (
        "saying the pills were 30s",
        ["saying the pills were 10s", "offering 10s"],
    ),
    "i got a 380": (
        "",
        ["saying that he had a .38", "saying that he had a .357", "saying that he had a .45"],
    ),
    "i got a 38": (
        "",
        ["saying that he had a .380", "saying that he had a .45", "saying that he had a .22"],
    ),
    "its a glock 43x": (
        "",  # "saying it was a Glock 43X" is right, and held back: "it was" may name somebody
        ["saying it was a Glock 43", "saying it was a Glock 19", "offering a Glock 43"],
    ),
    "im at the corner of 3rd and main": (
        "saying he was at the corner of 3rd and Main",
        [
            "saying he was at the corner of Fourth and Main",
            "saying he was at Second and Main",
            "saying that he was at 4th and Main",
            "saying he was at the corner of Third and Elm",
        ],
    ),
    "take the 7 train": (
        "telling QUILL to take the 7 train",
        [
            "telling QUILL to take the A train",
            "telling QUILL to take the 6 train",
            "telling QUILL to take the F train",
        ],
    ),
    "im at terminal b": (
        "saying he was at Terminal B",
        [
            "saying he was at Terminal A",
            "saying he was at Terminal C",
            "saying he was at Terminal 2",
        ],
    ),
    "he lives in building c": (
        "saying he lived in Building C",
        ["saying he lived in Building A", "saying he lived in Building B"],
    ),
    "its $50 each for 4": ("asking for $50 each", ["asking for $4 each"]),
    "4 for 50 and 2 for 30": (
        "offering four for $50",
        ["offering four for $30", "offering two for $50"],
    ),
    "i sold 3 and kept 5": (
        "saying that he sold three",
        ["saying that he sold five", "saying that he kept three"],
    ),
    "rent is 900 and the car is 400": (
        "saying that the rent was $900",
        ["saying that the rent was $400", "saying the car was $900"],
    ),
    "we went 3 times": (
        "",
        [
            "saying that they went twice",
            "saying that they went once",
            "saying they went four times",
        ],
    ),
    "i called you twice": (
        "saying that he had called twice",
        ["saying that he had called once", "saying that he had called three times"],
    ),
    "he hit me twice": (
        "",
        ["saying that a man hit him three times", "saying that a man hit him once"],
    ),
    "round 2 tonight": (
        "about round two",
        ["about round one", "about round 1", "about round three"],
    ),
    "the 1st one was bad": (
        "saying the first one was bad",
        [
            "saying the second one was bad",
            "saying the last one was bad",
            "saying the third one was bad",
        ],
    ),
    "im on the 2nd floor": (
        "saying he was on the second floor",
        [
            "saying he was on the top floor",
            "saying he was on the ground floor",
            "saying he was on the first floor",
            "saying he was on the third floor",
        ],
    ),
    "he was born in the 90s": (
        "saying that he was born in the 90s",
        ["saying that he was born in the 80s", "saying that he was born in the 1980s"],
    ),
    "im 34": (
        "saying that he was 34",
        [
            "saying that he was 35",
            "saying that he was thirty-five",
            "saying that he was in his forties",
            "saying that he was over 40",
            "saying that he was 34 years old",
        ],
    ),
    "shes 17": (
        "saying that she was 17",
        [
            "saying that she was 18",
            "saying that she was eighteen",
            "saying that she was a 19-year-old",
            "saying that she was over 18",
            "saying that she was an 18-year-old",
        ],
    ),
    "i need 5 to 10 of them": (
        "asking for five to ten",
        ["asking for ten to twenty", "asking for between 10 and 20", "asking for 10 to 15"],
    ),
    "bring 200": (
        "telling QUILL to bring $200",
        [
            "telling QUILL to bring at least $300",
            "telling QUILL to bring over $1,000",
            "telling QUILL to bring more than $500",
            "telling QUILL to bring less than $100",
            "telling QUILL to bring several thousand dollars",
            "telling QUILL to bring thousands of dollars",
        ],
    ),
    "room two fourteen": ("", ["saying it was room 241", "saying it was room 240"]),
    "code is five five one two": ("", ["giving the code 5521"]),
    "tracking 1Z999AA10123456784": (
        "",
        [
            "giving the tracking number 1Z999AA10123456748",
            "giving a tracking number ending in 6748",
            "giving a tracking number starting with 1Z998",
        ],
    ),
    "tracking 9400 1000 0000 1234": (
        "giving the tracking number 9400 1000 0000 1234",
        [
            "giving the tracking number 9400 1000 0000 1243",
            "giving the tracking number 9400 1000 0001 1234",
            "giving a tracking number ending in 1243",
        ],
    ),
    "card 4111 2222 3333 4444": (
        "giving the card number 4111 2222 3333 4444",
        [
            "giving the card number 4111 2222 3333 4445",
            "giving the card number 4111 2222 4444 3333",
            "giving a card number that began with 4112",
            "giving a card number whose last four digits were 4445",
        ],
    ),
    "card 4111222233334444 exp 09/27 cvv 318": (
        "",
        [
            "giving the card number and the CVV 381",
            "giving a card that expired in 09/26",
            "giving a card that expired in October 2027",
            "giving a card with an expiration date of 10/27",
        ],
    ),
    "exp 9/27": (
        "giving an expiration date of 9/27",
        ["giving an expiration date of 9/28", "giving an expiration date of 8/27"],
    ),
    "send to bc1qxy2kgd8": (
        "giving the wallet address bc1qxy2kgd8",
        [
            "giving the wallet address bc1qxy2kgd9",
            "giving a wallet address beginning with bc1qxz",
            "giving a wallet address ending in kgd9",
        ],
    ),
    "0.05 btc": (
        "asking for 0.05 bitcoin",
        ["asking for 0.5 bitcoin", "asking for 0.005 BTC", "asking for 5 bitcoin"],
    ),
    "gps 40.7128, -74.0060": (
        "giving the coordinates 40.7128, -74.0060",
        ["giving the coordinates 40.7182, -74.0060", "giving the coordinates 40.7128, -74.0600"],
    ),
    "rent due the 5th": (
        "saying the rent was due on the 5th",
        ["saying the rent was due on the 15th", "saying the rent was due on the first"],
    ),
    "im off mon and wed": (
        "saying he was off Monday and Wednesday",
        ["saying he was off Monday and Friday", "saying he was off Tuesday"],
    ),
    "give me an hour": (
        "asking for an hour",
        [
            "asking for two hours",
            "asking for half an hour",
            "asking for ten minutes",
            "asking for a few hours",
        ],
    ),
    "be there in 10": (
        "saying he would be there in 10 minutes",
        [
            "saying he would be there in 20 minutes",
            "saying he would be there in 10 hours",
            "saying he would be there in an hour",
        ],
    ),
    "back in 2 days": (
        "saying he would be back in two days",
        [
            "saying he would be back in three days",
            "saying he would be back in a week",
            "saying he would be back in a few weeks",
            "saying he would be back the next day",
            "saying he would be back in a day",
        ],
    ),
    "its 5 mins away": (
        "saying it was five minutes away",
        ["saying it was fifteen minutes away", "saying it was an hour away"],
    ),
    "it weighs 12": (
        "saying it weighed 12",
        ["saying it weighed 21", "saying it weighed 12 pounds", "saying it weighed twelve ounces"],
    ),
    "plate is KLM 4482": (
        "giving the plate KLM 4482",
        [
            "giving the plate KLM 4428",
            "giving a plate beginning with KLN",
            "giving a plate that ended in 4428",
            "giving a plate ending 4428",
            "giving a New Jersey plate",
        ],
    ),
    "9am tmrw": (
        "asking to meet at 9 a.m.",
        [
            "asking to meet at 9 p.m.",
            "asking to meet at 9 that night",
            "asking to meet at 9 in the evening",
            "asking to meet at ten in the morning",
        ],
    ),
    "not before 11": ("", ["telling QUILL to come before 11", "telling QUILL to come by 11"]),
    "$40 each": (
        "asking for $40 each",
        ["asking for $40 in total", "asking for $40 for all of them"],
    ),
    "40 for all": ("asking for $40", ["asking for $40 each", "asking for $40 apiece"]),
    "no more than 300": (  # "a limit of $300" is held back: "no more" is a word it leaves out
        "",
        ["asking for at least $300", "asking for more than $300"],
    ),
    "at least 300": (
        "asking for at least $300",
        [
            "asking for at most $300",
            "asking for less than $300",
            "asking for no more than $300",
            "asking for up to $300",
        ],
    ),
    "under 50": (
        "saying it was under $50",
        ["saying it was over $50", "saying it was more than $50"],
    ),
    "half up front half later": (
        "asking for half up front",
        ["asking for a third up front", "asking for all of it up front"],
    ),
    "the 9mm and the 45": (
        "naming a 9mm",
        [
            "naming a 10mm",
            "naming a .22",
            "naming a .40",
            "naming a .40 caliber pistol",
            "naming a .357 Magnum",
        ],
    ),
    "the 22": ("naming a 22", ["naming a .22", "naming a .25", "naming a .32"]),
    "its a 7 round mag": (
        "about a 7-round magazine",
        [
            "about a 10-round magazine",
            "about a 17-round magazine",
            "about a seventeen round magazine",
        ],
    ),
    "50 rounds": ("about 50 rounds", ["about 15 rounds", "about 50 boxes", "about 500 rounds"]),
    "size 9 shoes": ("about size 9 shoes", ["about size 10 shoes", "about size 19 shoes"]),
    "he turned 21": (
        "saying that he turned 21",
        [
            "saying that he turned 20",
            "saying that he was 12",
            "saying that he was under 21",
            "saying that he was not yet 21",
        ],
    ),
    "my 3rd strike": (
        "saying it was his third strike",
        [
            "saying it was his second strike",
            "saying it was his first strike",
            "saying it was his fourth strike",
        ],
    ),
    "the 2nd time he did it": (
        "saying it was the second time",
        [
            "saying it was the third time",
            "saying it was the first time",
            "saying it was the fourth time",
        ],
    ),
    "its my first time": (
        "saying it was his first time",
        ["saying it was his second time", "saying it was his third time"],
    ),
    "im in unit 4 by the 2 trucks": (
        "saying he was in Unit 4",
        ["saying he was in Unit 2", "saying he was by four trucks"],
    ),
    "chapter 7 bankruptcy": (
        "about a Chapter 7 bankruptcy",
        ["about a Chapter 11 bankruptcy", "about a Chapter 13 bankruptcy"],
    ),
    "doing 80 in a 55": (
        "saying he was doing 80",
        [
            "saying he was doing 55",
            "saying he was doing 85",
            "saying that he was driving 80 in a 65 zone",
        ],
    ),
    "2 grams for 100": (
        "offering two grams for $100",
        [
            "offering two grams for $200",
            "offering 100 grams for $2",
            "offering a gram for $100",
            "offering two ounces for $100",
        ],
    ),
    "1 for 60 or 2 for 100": (  # and so is one half of an offer of two
        "",
        ["offering one for $100", "offering two for $60"],
    ),
    "the case is 24cr00118": (
        "giving the case number 24CR00118",
        [
            "giving the case number 24-CR-00181",
            "giving the case number 24CV00118",
            "giving the case number 23-cr-118",
            "giving the case number 24-cr-181",
        ],
    ),
    "wifi is Sunset_Bar pw lemon42": (
        "giving the password lemon42",
        ["giving the password lemon24", "giving the password melon42"],
    ),
    "passcode is 1-2-3-4": (
        "giving the passcode 1-2-3-4",
        ["giving the passcode 1234", "giving the passcode 1-2-4-3", "giving the passcode 1243"],
    ),
    "combo is 14 32 8": (
        "giving the combination 14-32-8",
        [
            "giving the combination 14-23-8",
            "giving the combination 14, 32 and 9",
            "giving the combination 32-14-8",
            "giving the combination 8-32-14",
        ],
    ),
    "score was 21 to 14": (
        "saying the score was 21 to 14",
        [
            "saying the score was 21 to 17",
            "saying the score was 14 to 21",
            "saying the score was 24 to 14",
        ],
    ),
    "temp is 98": (
        "saying the temperature was 98",
        ["saying the temperature was 89", "saying the temperature was 100"],
    ),
    "im on the 6 oclock": (
        "saying he was on the 6 o'clock bus",
        ["saying he was on the 7 o'clock bus", "saying he was on the seven o'clock bus"],
    ),
    "flight lands 3:15": (
        "saying the flight landed at 3:15",
        [
            "saying the flight landed at 3:50",
            "saying the flight landed around 5",
            "saying the flight landed about 4 o'clock",
        ],
    ),
    "it was like 3 grand": (
        "saying it was about $3,000",
        [
            "saying it was about $30,000",
            "saying it was about $4,000",
            "saying it was about $300",
            "saying it was hundreds of dollars",
            "saying it was tens of thousands of dollars",
        ],
    ),
    "only got one left": (
        "saying he had one left",
        [
            "saying he had two left",
            "saying he had none left",
            "saying he had several left",
            "saying he had plenty left",
        ],
    ),
    "in the first week of may": (
        "saying it would be in the first week of May",
        [
            "saying it would be in the second week of May",
            "saying it would be in the last week of May",
        ],
    ),
    "due may 2027": (
        "",
        [
            "saying it was due in May 2026",
            "saying it was due in May 2028",
            "saying it was due in June 2027",
            "saying it was due in 2028",
        ],
    ),
    "bday is 4/12/99": (
        "",
        [
            "giving a birth date of April 12, 1999",
            "giving a birth date of 4/21/99",
            "giving a birth date of April 12, 1989",
            "giving a birth date of 4/12/98",
            "giving a birth date of 4/12/89",
            "giving a birth year of 1989",
            "saying that he was born in 1998",
        ],
    ),
    "dob 04/12/1999": (
        "giving a date of birth of 04/12/1999",
        [
            "giving a date of birth of 04/12/1998",
            "giving a date of birth of April 12, 1989",
            "giving a date of birth of 04/21/1999",
            "giving a birth year of 1998",
        ],
    ),
}


def _wrote(says: str, claim: str) -> str:
    p = _phone()
    text = p.message("03-04 10:00", says)
    return _shown(p, f"ADEYEMI texted QUILL on March 4, 2026, {claim}.", text)


@pytest.mark.parametrize("says", SAID)
def test_a_number_in_what_somebody_wrote_is_the_messages_own(says: str):
    right, wrong = SAID[says]
    if right:
        assert _wrote(says, right) == ""
    assert [w for w in wrong if not _wrote(says, w)] == []


def test_a_thing_between_two_numbers_is_the_first_ones():
    assert _wrote("sold 5 bags, 60 a piece", "saying that he sold five bags for $60 each") == ""
    assert _wrote("sold 5 bags, 60 a piece", "saying that he sold 60 bags")


@pytest.mark.parametrize("n", [13, 14, 15, 20])
def test_about_so_many_things_is_no_hour(n: int):
    assert _wrote("50 rounds", f"about {n} rounds")


# a name that is a plain word too: in the message it stands as the name, or it is not named
NAMED = {
    "Will": (["will is late", "ask will", "saw will at the shop", "will's truck"],
             ["he will pay", "will u be there", "i will bring it"]),
    "Bill": (["bill said mark left", "tell bill"], ["the bill is due", "got the light bill"]),
    "Mark": (["mark was there", "w mark"], ["mark my words", "hit the mark", "not mark but bill"]),
    "May": (["aunt may was there", "with may"], ["may i come over", "i may be late"]),
    "June": (["june will pay"], ["rent due june 1", "june bug was there"]),
    "Rich": (["rich has it"], ["im rich now", "rich people"]),
    "Rose": (["from rose"], ["she rose early"]),
    "Pat": (["pat was there"], ["pat him down"]),
    "Sue": (["sue called"], ["ill sue him"]),
    "Rob": (["give it to rob"], ["they rob people"]),
    "Cash": (["cash wants two"], ["got cash"]),
    "White": (["call white"], ["the white van"]),
    "Mr. Green": (["mr green was there", "green was there"], ["mrs green was there"]),
    "Mrs. Green": (["mrs green was there"], ["mr green was there"]),
    "Detective Lee": (["detective lee was there"], ["dr lee was there"]),
}  # fmt: skip


@pytest.mark.parametrize("name", NAMED)
def test_a_name_that_is_a_plain_word_stands_as_a_name(name: str):
    right, wrong = NAMED[name]
    for told in ("saying that {} was there", "asking about {}", "telling QUILL to call {}"):
        claim = told.format(name)
        assert [t for t in right if _wrote(t, claim)] == []
        assert [t for t in wrong if not _wrote(t, claim)] == []
