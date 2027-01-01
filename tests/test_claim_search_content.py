"""How many there are, and what a record holds: counts over the whole of what is counted, what is
said of each call, sums, figures, files, saved names, and parts that never differ from the record
that fits them. Each table pairs what code refuses with what it must let through. Every name,
number and text is made up."""

from __future__ import annotations

import pytest

from core.audit.claim_content import figure_not_held, figures_in
from tests.test_claim_search_checks import NOOR, OTTO, Phone, part, used

FROM, WITH = {"from": "ADEYEMI"}, {"with": "ADEYEMI"}


def _phone(**kw: str) -> Phone:
    p = Phone(**kw)
    p.person("noor", "Noor Adeyemi")
    p.person("otto", "Otto Lind")
    p.account(NOOR, tie="noor")
    p.account(OTTO, tie="otto")
    for app in ("Phone", "WhatsApp"):
        p.account(NOOR, app, tie="noor")
        p.account(OTTO, app, tie="otto")
    return p


def _part(p: Phone, words: str, finding: str, *ids: str, **kw: object) -> dict:
    texts = {i: p.conn.execute("SELECT body FROM messages WHERE id = ?", (i,)) for i in ids}
    cited = [(i, (rows.fetchone() or ("",))[0] or "") for i, rows in texts.items()]
    return part(words, finding, *cited, **kw)


def _judged(p: Phone, claim: str, *ids: str, finding: str = "shown", **kw: object) -> str:
    return p.refused(claim, _part(p, claim, finding, *ids, **kw))


def _check(got: str, why: str) -> None:
    assert (why in got) if why else got == ""


# ---------------------------------------------------------------- how many


def _busy() -> tuple[Phone, dict[str, str]]:
    p = _phone()
    r = {
        "a": p.message("03-02 09:00", "is the lamp ready"),
        "b": p.message("03-02 12:00", "bring the shade too"),
        "c": p.message("03-04 09:00", "ok see you there"),
        "d": p.message("03-05 09:00", "running late"),
        "e": p.message("03-05 10:00", "no worries", out=True),
        "w": p.message("03-06 10:00", "try me here", app="WhatsApp"),
        "x": p.call("03-02 15:00", 300),
        "y": p.call("03-03 15:00", 60),
        "z": p.call("03-04 15:00", 0, way="missed"),
    }
    return p, r


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        ("Between March 2 and March 5, 2026, ADEYEMI sent QUILL four text messages.", ""),
        ("Between March 2 and March 5, 2026, ADEYEMI sent QUILL three text messages.", "counts"),
        ("Between March 2 and March 5, 2026, ADEYEMI sent QUILL nine SMS.", "counts"),
        ("Between March 2 and March 5, 2026, ADEYEMI sent QUILL several text messages.", ""),
        ("On March 2, 2026, ADEYEMI sent QUILL several text messages.", "counts"),
        ("On March 2, 2026, ADEYEMI sent QUILL a couple of text messages.", ""),
        ("Between March 2 and March 5, 2026, ADEYEMI sent QUILL at least four messages.", ""),
        ("Between March 2 and March 5, 2026, ADEYEMI sent QUILL more than four texts.", "counts"),
        ("ADEYEMI texted QUILL on three separate days between March 2 and March 5, 2026.", ""),
        ("ADEYEMI texted QUILL on four separate days between March 2 and March 5, 2026.", "counts"),
        ("Half of the text messages between March 2 and March 5, 2026 came from ADEYEMI.", "open"),
    ],
)
def test_a_count_is_of_every_record_that_fits_its_words(claim: str, why: str):
    p, r = _busy()
    days = {"after": "2026-03-02", "before": "2026-03-05"}
    if "On March 2, 2026" in claim:
        days["before"] = "2026-03-02"
    s = used(p, "messages", **FROM, app="SMS", **days)
    _check(_judged(p, claim, r["a"], searches=[s]), why)


def test_a_search_narrower_than_the_claim_is_no_excuse():
    p, r = _busy()
    claim = "Between March 2 and March 5, 2026, ADEYEMI sent QUILL three text messages."
    s = used(p, "messages", **FROM, after="2026-03-02", before="2026-03-04")
    assert s["found"] == 3
    assert "counts" in _judged(p, claim, r["a"], r["b"], r["c"], searches=[s])


def test_a_wider_search_does_no_harm():
    p, r = _busy()
    claim = "On March 2, 2026, ADEYEMI sent QUILL two text messages."
    s = used(p, "messages", **WITH)
    assert _judged(p, claim, r["a"], r["b"], searches=[s]) == ""


def test_a_period_is_no_two_people():
    """ "Between March 2 and March 5" does not say that both of them wrote."""
    p, r = _busy()
    claim = "Between March 2 and March 5, 2026, ADEYEMI sent QUILL five text messages."
    s = used(p, "messages", **WITH, app="SMS", after="2026-03-02", before="2026-03-05")
    assert s["found"] == 5
    assert "counts" in _judged(p, claim, r["a"], searches=[s])


def test_more_than_at_least_so_many_never_differs():
    p, r = _busy()
    claim = "Between March 2 and March 5, 2026, ADEYEMI sent QUILL at least three text messages."
    s = used(p, "messages", **FROM, app="SMS", after="2026-03-02", before="2026-03-05")
    assert "as the claim counts it" in _judged(p, claim, r["a"], finding="differs", searches=[s])


# ---------------------------------------------------------------- each of them, and their sum


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ("Each call lasted more than two minutes.", "not every call"),
        ("Each call lasted at least one minute.", ""),
        ("Both calls were missed.", "or not each"),
        ("The calls totaled six minutes.", ""),
        ("The calls lasted a combined five minutes.", "do not add up"),
        ("The calls lasted a total of nine minutes.", "do not add up"),
    ],
)
def test_what_is_said_of_each_call_is_so_of_each(said: str, why: str):
    p, r = _busy()
    first = "QUILL called ADEYEMI on March 2, 2026, and on March 3, 2026."
    got = p.refused(
        f"{first} {said}",
        part(first, "shown", r["x"], r["y"]),
        part(said, "shown", r["x"], r["y"]),
    )
    _check(got, why)


# ---------------------------------------------------------------- what a message or a file holds


@pytest.mark.parametrize(
    ("text", "holds"),
    [
        ("got 1,200 left", 1200),
        ("1.2k for both", 1200),
        ("twelve hundred", 1200),
        ("a dozen", 12),
        ("two and a half", 2.5),
    ],
)
def test_figures_are_read_in_digits_and_in_words(text: str, holds: float):
    assert holds in figures_in(text)


@pytest.mark.parametrize(
    ("text", "claim", "why"),
    [
        ("can do 180 for the lamp", "ADEYEMI told QUILL the lamp was $180.", ""),
        ("can do 180 for the lamp", "ADEYEMI told QUILL the lamp was $108.", "figure"),
        ("one eighty, or 1.2k for all", "ADEYEMI wrote QUILL that all would be $1,200.", ""),
        ("its 41 dover st", "ADEYEMI gave QUILL an address of 14 Dover Street.", "figure"),
        ("its 41 dover st", "ADEYEMI gave QUILL an address of 41 Dover Street.", ""),
        ("the ten pound box", "ADEYEMI told QUILL of a 10-pound box.", ""),
        ("the ten pound box", "ADEYEMI told QUILL of a 15-pound box.", "figure"),
        ("the ten pound box", "ADEYEMI told QUILL of a box on March 14 and 15, 2026.", None),
    ],
)
def test_a_figure_in_the_claims_own_words_stands_in_the_message(
    text: str, claim: str, why: str | None
):
    p = _phone()
    got = _judged(p, claim, p.message("03-14 10:00", text))
    if why is None:
        assert "figure" not in got
    else:
        _check(got, why)


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        ("ADEYEMI met QUILL and wrote about a lamp.", "not read here with certainty"),
        ("ADEYEMI paid QUILL and wrote about a lamp.", "no message it cites has a word of it"),
        ("ADEYEMI typed QUILL a note about a lamp.", ""),
        ("ADEYEMI wrote QUILL about a lamp.", ""),
    ],
)
def test_what_no_message_contradicts_is_let_through(claim: str, why: str):
    p = _phone()
    m = p.message("03-14 10:00", "the lamp is by the back door")
    got = _judged(p, claim, m)
    _check(got, why)


def _file(p: Phone, mid: str, name: str, kind: str) -> None:
    p.conn.execute(
        "INSERT INTO attachments (id, message_id, source_id, locator, file_name, mime_type)"
        " VALUES (?, ?, 'p1', ?, ?, ?)",
        (f"att:{mid}", mid, mid, name, kind),
    )


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        ("On March 14, 2026, ADEYEMI sent QUILL a photo.", ""),
        ("On March 14, 2026, ADEYEMI sent QUILL a picture message.", ""),
        ("On March 14, 2026, ADEYEMI sent QUILL a video.", "said to be a video"),
        ("On March 14, 2026, ADEYEMI sent QUILL a voice note.", "said to be a voice note"),
        ("On March 14, 2026, ADEYEMI sent QUILL a PDF.", "said to be a PDF"),
        ("On March 14, 2026, ADEYEMI sent QUILL a photo of a brass lamp.", "stands in no record"),
    ],
)
def test_a_file_is_of_the_kind_the_record_says(claim: str, why: str):
    p = _phone()
    m = p.message("03-14 10:00", "look")
    _file(p, m, "IMG_1.jpg", "image/jpeg")
    _check(_judged(p, claim, m), why)


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        ('The number (646) 555-0122 was saved in the phone as "Noor."', ""),
        ("The number (646) 555-0122 was saved in the phone as Noor.", ""),
        ('The number (646) 555-0122 was saved in the phone as "Big Norah."', "Big Norah"),
        ("The number (646) 555-0122 was saved in the phone as Otto Lind.", "Otto Lind"),
        ("The number (646) 555-0122 was stored under the name Big Norah.", "Big Norah"),
    ],
)
def test_a_saved_name_is_the_one_the_phone_saves(claim: str, why: str):
    p = _phone()
    _check(p.refused(claim, part(claim, "shown", "contact:p1:0")), why)


@pytest.mark.parametrize("both", ["Both telephones hold", "Both handsets hold", "Both phones hold"])
def test_both_telephones_are_two_files(both: str):
    p = _phone()
    m = p.message("03-14 10:00", "the lamp is ready")
    claim = f"{both} the text of March 14, 2026, from ADEYEMI to QUILL."
    assert "file of one phone" in _judged(p, claim, m)


def test_found_on_two_phones_is_two_files():
    p = _phone()
    m = p.message("03-14 10:00", "the lamp is ready")
    claim = "The message was found on QUILL's phone and on ADEYEMI's phone."
    assert "file of one phone" in _judged(p, claim, m)


# ---------------------------------------------------------------- lengths as people round them


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ("lasted twelve minutes", ""),
        ("lasted thirteen minutes", ""),
        ("lasted about fifteen minutes", ""),
        ("lasted fifteen minutes", "lasted fifteen minutes"),
        ("lasted sixteen minutes", "lasted sixteen minutes"),
        ("lasted exactly thirteen minutes", "lasted"),
    ],
)
def test_a_length_is_as_near_as_people_round_it(said: str, why: str):
    p = _phone()
    c = p.call("03-14 10:00", 754)
    _check(_judged(p, f"QUILL's call to ADEYEMI on March 14, 2026 {said}.", c), why)


# ---------------------------------------------------------------- what fits never differs


@pytest.mark.parametrize(
    ("said", "right"),
    [
        ("The call lasted longer than ten minutes.", True),
        ("The call lasted about twelve and a half minutes.", True),
        ("The call lasted fifteen minutes.", False),
        ("The call lasted ten minutes.", False),
        ("ADEYEMI received a call from QUILL.", True),
        ("QUILL received a call from ADEYEMI.", False),
    ],
)
def test_a_part_the_record_fits_does_not_differ(said: str, right: bool):
    p = _phone()
    c = p.call("03-14 10:00", 754)
    first = "The phone logged a call at 10:00 a.m. on March 14, 2026."
    got = p.refused(f"{first} {said}", part(first, "shown", c), part(said, "differs", c))
    assert ("does not differ" in got) if right else got == ""


def test_a_missed_mark_does_not_differ_from_missed():
    p = _phone()
    c = p.call("03-14 10:00", 0, way="missed")
    first, then = (
        "ADEYEMI called QUILL at 10:00 a.m. on March 14, 2026,",
        "but QUILL missed the call.",
    )
    got = p.refused(f"{first} {then}", part(first, "shown", c), part(then, "differs", c))
    assert "does not differ" in got


@pytest.mark.parametrize(("app", "why"), [("WhatsApp", "never differs"), ("SMS", "not differ")])
def test_a_text_message_never_differs_for_a_message(app: str, why: str):
    p = _phone()
    m = p.message("03-14 10:00", "the lamp is ready", app=app)
    claim = 'On March 14, 2026, ADEYEMI sent QUILL a text message reading "the lamp is ready."'
    first, then = claim[: claim.index("a text")], "a text message"
    rest = claim[len(first) + len(then) :].strip()
    got = p.refused(
        claim,
        _part(p, first.strip(), "shown", m),
        _part(p, then, "differs", m),
        _part(p, rest, "shown", m),
    )
    assert why in got


# ---------------------------------------------------------------- round numbers and ranges


@pytest.mark.parametrize(
    ("text", "claimed", "wrong"),
    [
        ("i need a hundred for the tires", "that he needed $1,000 for the tires", "$1,000"),
        ("i need a hundred for the tires", "that he needed $12 for the tires", "$12"),
        ("i need a hundred for the tires", "that he needed $100 for the tires", ""),
        ("i need 500 for the tires", "that he needed a hundred dollars for the tires", "a hundred"),
        ("i need 500 for the tires", "that he needed a grand for the tires", "a grand"),
        ("i need 1k for the tires", "that he needed a grand for the tires", ""),
        ("i need a hundred and fifty for the tires", "that he needed $150 for the tires", ""),
        ("i need a hundred and fifty for the tires", "that he needed $100 for the tires", "$100"),
        ("bring half a dozen boxes", "to bring 12 boxes", "12"),
        ("bring half a dozen boxes", "to bring 6 boxes", ""),
        ("40-50 bucks each", "that they were $4,050 each", "$4,050"),
        ("40-50 bucks each", "that they were $50 each", ""),
        ("the code is 553-988", "that the code was 553988", ""),
        ("the code is 41-90-81", "that the code was 419081", ""),
    ],
)
def test_a_round_number_and_a_range_are_read_as_themselves(text, claimed, wrong):
    assert figure_not_held(claimed, [text], [text], False) == wrong
