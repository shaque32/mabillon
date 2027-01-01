"""What a claim calls a party that no record calls so, whom it says the caller was, and a second
call. Made-up names."""

import pytest

from tests.test_claim_search_checks import NOOR, OTTO, Phone, part

DAY = "on March 4, 2026"
SHEP = "+16465550199"


def _phone() -> Phone:
    p = Phone()
    p.person("noor", "Noor Adeyemi")
    p.person("otto", "Otto Lind")
    for app in ("Phone", "SMS"):
        p.account(NOOR, app, tie="noor")
        p.account(OTTO, app, tie="otto")
    p.account("44398", "SMS")
    return p


def _saved(p: Phone, ident: str, name: str) -> None:
    p.n += 1
    p.conn.execute(
        "INSERT INTO contacts VALUES (?, 'p1', 'x', 'dev:p1', ?, ?)",
        (f"contact:p1:{p.n}", name, ident),
    )


def _call(claim: str, way: str = "incoming", far: str | None = NOOR) -> str:
    p = _phone()
    return p.refused(claim, part(claim, "shown", p.call("03-04 10:00", 60, way=way, far=far)))


def _text(claim: str, text: str, out: bool = False, far: str = NOOR) -> str:
    p = _phone()
    m = p.message("03-04 10:00", text, app="SMS", far=far, out=out)
    return p.refused(claim, part(claim, "shown", (m, text)))


@pytest.mark.parametrize(
    ("claim", "way"),
    [
        (f"The supplier called QUILL {DAY}.", "incoming"),
        (f"QUILL called her courier {DAY}.", "outgoing"),
        (f"QUILL received a call from the victim {DAY}.", "incoming"),
        (f"QUILL's brother called her at 10:00 a.m. {DAY}.", "incoming"),
        (f"QUILL placed a call to an alleged co-conspirator {DAY}.", "outgoing"),
        (f"QUILL returned the buyer's call {DAY}.", "outgoing"),
        (f"QUILL was called by a confidential informant {DAY}.", "incoming"),
        (f"The victim and QUILL were in phone contact {DAY}.", "outgoing"),
        (f"QUILL called the driver's cell phone {DAY}.", "outgoing"),
        (f"A supplier in Newark called QUILL {DAY}.", "incoming"),
        (f"The caller {DAY} was the supplier.", "incoming"),
        (f"The detective called QUILL {DAY}.", "incoming"),
        (f"An undercover officer phoned QUILL at 10:00 a.m. {DAY}.", "incoming"),
    ],
)
def test_a_role_that_no_record_holds_is_open(claim: str, way: str) -> None:
    assert "no record says that anybody is" in _call(claim, way)


@pytest.mark.parametrize(
    ("claim", "text", "out"),
    [
        ("The supplier told QUILL to bring the lamp.", "bring the lamp", False),
        ("ADEYEMI, the supplier, told QUILL to bring the lamp.", "bring the lamp", False),
        ("QUILL asked her partner to bring the lamp.", "bring the lamp", True),
        ("QUILL was told by his boss to bring the lamp.", "bring the lamp", False),
        ('Her husband wrote to QUILL, "bring the lamp."', "bring the lamp", False),
        ("In reply, the dealer asked QUILL to bring the lamp.", "bring the lamp", False),
        ("QUILL and the seller exchanged texts about a lamp.", "bring the lamp", True),
    ],
)
def test_a_role_in_a_message_of_the_claim_is_open(claim: str, text: str, out: bool) -> None:
    assert "no record says that anybody is" in _text(claim, text, out)


@pytest.mark.parametrize(
    ("claim", "text", "out"),
    [
        ("ADEYEMI told QUILL that the supplier was late.", "the supplier was late", False),
        ("ADEYEMI told QUILL that her brother called.", "my brother called", False),
        ("ADEYEMI told QUILL the driver called and was late.", "driver called, he is late", False),
        ("ADEYEMI told QUILL that he was late and the driver was late.", "me and driver r late", 0),
        ("ADEYEMI asked QUILL to call the buyer.", "call the buyer", False),
        ("ADEYEMI texted QUILL about his wife.", "about my wife", False),
        ("QUILL asked ADEYEMI for the customer's address.", "send the customer's address", True),
        ("The sender told QUILL to bring the lamp.", "bring the lamp", False),
        ("The other party asked QUILL to bring the lamp.", "bring the lamp", False),
        ("Someone told QUILL to bring the lamp.", "bring the lamp", False),
        ("The other person texted QUILL to bring the lamp.", "bring the lamp", False),
        ("ADEYEMI sent QUILL a text about the driver side door.", "the driver side door", False),
        ("QUILL texted ADEYEMI a picture of her brother.", "my brother", True),
        ("ADEYEMI wrote QUILL that the client wants two lamps.", "client wants two lamps", False),
        (
            'ADEYEMI texted QUILL, "my husband called the seller."',
            "my husband called the seller",
            0,
        ),
    ],
)
def test_a_role_that_is_no_party_or_no_role_is_let_through(
    claim: str, text: str, out: bool
) -> None:
    assert _text(claim, text, bool(out)) == ""


@pytest.mark.parametrize(
    ("claim", "text"),
    [
        ("According to ADEYEMI's text to QUILL, the driver called.", "driver called"),
        ("ADEYEMI wrote QUILL to thank her: the buyer called him.", "ty, buyer called me"),
        ("ADEYEMI's text to QUILL spoke of a call to the seller.", "called the seller"),
        ("The driver texted QUILL that he was outside.", "this is your driver, im outside"),
    ],
)
def test_a_role_in_a_place_for_a_doer_or_a_receiver_is_open(claim: str, text: str) -> None:
    assert "no expert tied it" in _text(claim, text)


def test_a_role_that_a_phone_saved_for_the_account_is_let_through() -> None:
    p = _phone()
    _saved(p, OTTO, "Boss")
    claim = f"QUILL called her boss {DAY}."
    c = p.call("03-04 10:00", 60, way="outgoing", far=OTTO)
    assert p.refused(claim, part(claim, "shown", c)) == ""


def test_a_company_that_writes_to_its_customer() -> None:
    claim = "Short code 44398 texted the customer that the parcel was on its way."
    assert "no record" not in _text(claim, "your parcel is on its way", far="44398")


def test_a_role_in_an_open_part_leaves_the_rest_shown() -> None:
    p = _phone()
    c = p.call("03-04 10:00", 60, way="incoming", far=NOOR)
    role, rest = "Her supplier", f"called QUILL at 10:00 a.m. {DAY}."
    assert p.refused(f"{role} {rest}", part(role, "open", c), part(rest, "shown", c)) == ""
    differs = part(f"{role} {rest}", "differs", c, why="The call is from ADEYEMI.")
    assert "no record says" in p.refused(f"{role} {rest}", differs)


@pytest.mark.parametrize(
    ("claim", "far", "right"),
    [
        (f"The caller at 10:00 a.m. {DAY} was LIND.", NOOR, False),
        (f"The caller at 10:00 a.m. {DAY} was ADEYEMI.", NOOR, True),
        (f"The caller at 10:00 a.m. {DAY} was Marta Voss.", SHEP, False),
        (f"LIND was the person who called QUILL {DAY}.", NOOR, False),
        (f"ADEYEMI was the person who called QUILL {DAY}.", NOOR, True),
        (f"Marta Voss's call to QUILL came at 10:00 a.m. {DAY}.", SHEP, False),
        (f"ADEYEMI's call to QUILL came at 10:00 a.m. {DAY}.", NOOR, True),
        (f"LIND and QUILL were connected by phone {DAY}.", NOOR, False),
        (f"ADEYEMI and QUILL were connected by phone {DAY}.", NOOR, True),
        (f'QUILL received a call from "Shep" (LIND) {DAY}.', SHEP, False),
        (f'QUILL received a call from "Shep", an alias of LIND, {DAY}.', SHEP, False),
        (f"Noor called QUILL {DAY}.", OTTO, False),
        (f"Noor called QUILL {DAY}.", NOOR, True),
        (f'QUILL received a call from the contact saved as "Noor work" {DAY}.', OTTO, False),
        (f"LIND, ADEYEMI and QUILL all made calls {DAY}.", OTTO, False),
    ],
)
def test_whom_the_claim_says_the_caller_was(claim: str, far: str, right: bool) -> None:
    p = _phone()
    p.account(SHEP, "Phone")
    _saved(p, SHEP, "Shep")
    _saved(p, OTTO, "Noor work")
    got = p.refused(claim, part(claim, "shown", p.call("03-04 10:00", 60, way="incoming", far=far)))
    assert (got == "") == right, got


def test_a_message_that_gives_the_name_of_its_writer_ties_nobody_to_the_account() -> None:
    text = "hi this is Marta Voss from the lamp shop"
    claim = "The sender was Marta Voss."
    assert "no expert tied it" in _text(claim, text, far=SHEP)
    assert _text(claim, "hi from the lamp shop", far=SHEP) != ""


@pytest.mark.parametrize(
    "claim",
    [
        f"ADEYEMI called QUILL at 10:00 a.m. and again at 2:15 p.m. {DAY}.",
        f"QUILL and ADEYEMI were on calls at 10:00 a.m. and 2:15 p.m. {DAY}.",
        f"ADEYEMI called QUILL at 10:00 a.m. {DAY}. The same number called again at 2:15 p.m.",
        f"ADEYEMI called QUILL at 10:00 a.m. {DAY}. He called again at 2:15 p.m.",
        f"ADEYEMI called QUILL at 10:00 a.m. {DAY}, and she called back at 2:15 p.m.",
    ],
)
def test_a_second_call_is_between_the_same_two(claim: str) -> None:
    p = _phone()
    back = "outgoing" if "back" in claim else "incoming"
    a = p.call("03-04 10:00", 60, way="incoming", far=NOOR)
    b = p.call("03-04 14:15", 60, way=back, far=NOOR)
    c = p.call("03-04 14:15", 60, way=back, far=OTTO)
    assert p.refused(claim, part(claim, "shown", a, b)) == ""
    assert p.refused(claim, part(claim, "shown", a, c)) != ""
    assert p.refused(claim, part(claim, "shown", a)) != ""


@pytest.mark.parametrize(
    "claim",
    [
        f"ADEYEMI called QUILL at 10:00 a.m. {DAY}, and LIND called at 2:15 p.m.",
        f"ADEYEMI called QUILL at 10:00 a.m. {DAY}. At 2:15 p.m. LIND called her back.",
        f"QUILL got calls at 10:00 a.m. and 2:15 p.m. {DAY}, from ADEYEMI and LIND.",
        f"QUILL's phone took calls at 10:00 a.m. and 2:15 p.m. {DAY}.",
    ],
)
def test_a_second_call_of_somebody_else(claim: str) -> None:
    p = _phone()
    a, c = (
        p.call("03-04 10:00", 60, way="incoming", far=NOOR),
        p.call("03-04 14:15", 60, way="incoming", far=OTTO),
    )
    assert p.refused(claim, part(claim, "shown", a, c)) == ""
