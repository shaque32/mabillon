"""Who somebody is, and what a call, a service and a contact entry show, in the claim search's
checks (core/audit/claim_saved.py and its neighbors). Every rule has an answer it refuses and the
nearest one it lets through, on the small made-up case of test_claim_search_checks: Vera Quill's
phone. Dana Brill, Hollis and the shop are made up too.
"""

from __future__ import annotations

import json
import re

from core.audit.claim_answer import AnswerCheck, ClaimAnswer
from tests.test_claim_search_checks import CHOSEN, FULL, NOOR, NOW, OTTO, Phone, part, used

DANA = "+16465550144"
DAY = "on March 4, 2026"


def _saved(p: Phone, name: str, ident: str, n: int = 1) -> str:
    cid = f"contact:p1:{n}"
    p.conn.execute(
        "INSERT INTO contacts VALUES (?, 'p1', ?, 'dev:p1', ?, ?)", (cid, f"k{n}", name, ident)
    )
    return cid


def _refused(p: Phone, claim: str, document: str, *parts: dict) -> str:
    check = AnswerCheck(p.conn)
    check.who.document = document
    return " / ".join(check.problems(claim, ClaimAnswer.model_validate({"parts": list(parts)})))


def _service(p: Phone, mid: str, service: str) -> str:
    p.conn.execute("INSERT INTO message_services VALUES (?, ?, ?)", (mid, service, service))
    return mid


# ---------------------------------------------------------------- a saved name


def test_a_saved_name_alone_waits_for_an_expert_and_the_refusal_names_the_form_that_passes():
    p = Phone()
    c = p.call("03-04 10:00", far=DANA)
    contact = _saved(p, "Dana Brill", DANA)
    claim = f"QUILL called BRILL {DAY}."
    why = p.refused(claim, part(claim, "shown", c))
    assert "no expert tied Phone +16465550144 to anyone" in why and contact in why
    asked = json.loads(re.search(r'"confirm": (\{[^}]*\})', why)[1])
    assert asked["account"] == f"Phone {DANA}" and asked["person"] == "BRILL"
    assert p.refused(claim, part(claim, "confirm", c, confirm=asked)) == ""
    # once an expert has tied the account, it is shown
    p.person("dana", "Dana Brill")
    p.account(DANA, "Phone", tie="dana")
    assert p.refused(claim, part(claim, "shown", c)) == ""


def test_a_claim_that_speaks_of_the_contact_or_of_a_shop_needs_no_expert():
    p = Phone()
    c = p.call("03-04 10:00", far=DANA)
    _saved(p, "Dana Brill", DANA)
    d = p.call("03-05 10:00", far=OTTO)
    _saved(p, "Hollis Garage", OTTO, 2)
    for claim, record in (
        (f"QUILL called the contact Dana Brill {DAY}.", c),
        (f'QUILL called "Dana Brill" {DAY}.', c),
        ("QUILL called Hollis Garage on March 5, 2026.", d),
    ):
        assert p.refused(claim, part(claim, "shown", record)) == "", claim


# ---------------------------------------------------------------- a contact entry


def test_a_contact_entry_does_not_say_what_somebody_is_to_somebody():
    p = Phone()
    contact = _saved(p, "Dana Brill", DANA)
    claim = "QUILL's phone holds the number of her landlord, Dana Brill."
    assert "'landlord'" in p.refused(claim, part(claim, "shown", contact))
    claim = "QUILL's phone holds the number of QUILL's violinist, Dana Brill."  # in no list
    assert "'violinist'" in p.refused(claim, part(claim, "shown", contact))
    claim = "QUILL's phone holds a contact saved as Dana Brill."
    assert p.refused(claim, part(claim, "shown", contact)) == ""


def test_a_contact_entry_does_not_say_that_a_nickname_is_somebody():
    p = Phone()
    contact = _saved(p, "Skeeter", DANA)
    claim = 'The contact "Skeeter" is Dana BRILL.'
    assert p.refused(claim, part(claim, "shown", contact))
    said = 'The contact "Skeeter"'
    parts = part(said, "shown", contact), part("is Dana BRILL.", "open", contact)
    assert p.refused(claim, *parts) == ""


# ---------------------------------------------------------------- a call beside a text


def test_a_call_is_checked_when_a_text_is_cited_beside_it():
    p = Phone()
    m = p.message("03-04 09:58", "ring me", out=True)
    c = p.call("03-04 10:00", 300)
    cited = (m, "ring me"), c
    good = f'QUILL texted NOOR "ring me" {DAY}, and called NOOR two minutes later.'
    assert p.refused(good, part(good, "shown", *cited)) == ""
    for then in (
        "and a missed call to NOOR followed at 10:00 a.m.",
        "and at 10:00 a.m. left NOOR a voicemail.",
        "and called NOOR for 20 seconds at 10:00 a.m.",
        "and called NOOR twice at 10:00 a.m.",
    ):
        wrong = f'QUILL texted NOOR "ring me" {DAY}, {then}'
        assert p.refused(wrong, part(wrong, "shown", *cited)), wrong


def test_a_time_put_before_the_caller_opens_the_call_and_ends_no_sentence():
    p = Phone()
    m = p.message("03-04 09:48", "ring me")
    c = p.call("03-04 10:00", 95)
    claim = (
        f'NOOR texted QUILL {DAY}, "ring me," and at 10:00 a.m. QUILL called NOOR for 95 seconds.'
    )
    assert p.refused(claim, part(claim, "shown", (m, "ring me"), c)) == ""
    claim = claim.replace("95 seconds", "five minutes")
    assert p.refused(claim, part(claim, "shown", (m, "ring me"), c))


# ---------------------------------------------------------------- the minute the claim names


def test_the_call_at_the_claimed_minute_is_the_one_meant():
    p = Phone()
    a = p.call("03-04 10:00", 0)
    b = p.call("03-04 10:02", 65)
    claim = f"QUILL called NOOR at 10:00 a.m. {DAY}, and that call ran 65 seconds."
    assert p.refused(claim, part(claim, "shown", a, b))
    claim = f"QUILL called NOOR at 10:00 a.m. {DAY}, a call that lasted over one minute."
    assert p.refused(claim, part(claim, "shown", b))
    claim = f"QUILL called NOOR at 10:02 a.m. {DAY}, and that call ran 65 seconds."
    assert p.refused(claim, part(claim, "shown", b)) == ""


def test_another_sentence_with_a_clock_does_not_hide_the_record_at_the_claimed_minute():
    p = Phone()
    a = p.call("03-04 10:00", 60)
    b = p.call("03-04 15:00", 60, way="incoming")
    first = f"QUILL called NOOR at 10:00 a.m. {DAY}."
    second = "NOOR called QUILL at 3:00 p.m. that day."
    for extra in ("", " " + second):
        claim = first + extra
        parts = [part(first, "differs", b)] + ([part(second, "shown", b)] if extra else [])
        assert p.refused(claim, *parts), claim
        parts[0] = part(first, "shown", a)
        assert p.refused(claim, *parts) == "", claim


# ---------------------------------------------------------------- the service


def test_the_service_a_message_went_by_is_compared():
    p = Phone()
    i = _service(p, p.message("03-04 10:00", "is it done", out=True), "imessage")
    claim = f'QUILL asked NOOR by SMS {DAY}, "is it done."'
    assert "imessage" in p.refused(claim, part(claim, "shown", (i, "is it done")))
    claim = claim.replace("SMS", "iMessage")
    assert p.refused(claim, part(claim, "shown", (i, "is it done"))) == ""


def test_a_service_the_source_does_not_say_cannot_differ():
    p = Phone()
    m = p.message("03-04 10:00", "is it done", out=True)
    claim = f'QUILL sent NOOR an iMessage {DAY}, "is it done."'
    a, b, c = "QUILL sent NOOR", "an iMessage", f'{DAY}, "is it done."'
    cited = (m, "is it done")
    rest = part(a, "shown", cited), part(c, "shown", cited)
    assert "open" in p.refused(claim, rest[0], part(b, "differs", cited), rest[1])
    assert p.refused(claim, rest[0], part(b, "open", cited), rest[1]) == ""


# ---------------------------------------------------------------- what points to somebody


def test_a_number_that_an_expert_tied_points_to_that_person_in_another_app():
    p = Phone()
    ident = f"{NOOR[1:]}@s.whatsapp.net"
    m = p.message("03-04 10:00", "back soon", app="WhatsApp", far=ident)
    claim = f'NOOR wrote to QUILL {DAY}, "back soon."'
    ask = {"account": f"WhatsApp {ident}", "because": "the same number is tied to her"}
    good = part(claim, "confirm", (m, "back soon"), confirm={**ask, "person": "NOOR"})
    assert p.refused(claim, good) == ""
    claim = claim.replace("NOOR", "HOLLIS")
    bad = part(claim, "confirm", (m, "back soon"), confirm={**ask, "person": "HOLLIS"})
    assert "to somebody else" in p.refused(claim, bad)


def test_a_number_somebody_used_belongs_to_them_and_to_its_label():
    p = Phone()
    c = p.call("03-04 10:00", far=DANA)
    document = 'BRILL used telephone number 646-555-0144 (the "SPARE"). QUILL called her there.'
    claim = f"QUILL called the SPARE {DAY}."
    why = "The document says the SPARE is 646-555-0144."
    assert _refused(p, claim, document, part(claim, "shown", c, why=why)) == ""
    for name, fits in (("BRILL", True), ("HOLLIS", False)):  # a person's name is to be confirmed
        claim = f"QUILL called {name} {DAY}."
        ask = {
            "account": f"Phone {DANA}",
            "person": name,
            "because": f"the document says {name} used 646-555-0144",
        }
        why = _refused(p, claim, document, part(claim, "confirm", c, confirm=ask))
        assert (why == "") is fits, (name, why)


def test_a_zone_is_confirmed_only_when_the_text_gives_the_hour_it_would_be():
    p = Phone(zone=None)
    m = p.message("03-04 15:30", "its 9:30 here in chicago", out=True)
    text = (m, "its 9:30 here in chicago")
    for clock, zone, fits in (
        ("9:30", "America/Chicago", True),
        ("10:30", "America/New_York", False),
    ):
        claim = f"QUILL texted NOOR at {clock} a.m. {DAY}."
        ask = {"phone": "p1", "zone": zone, "because": f"{m} says what hour it is there"}
        why = p.refused(claim, part(claim, "confirm", text, confirm=ask))
        assert (why == "") is fits, (zone, why)


def test_a_phone_the_claim_names_needs_only_its_own_file():
    p = Phone()
    p.conn.execute(  # a second phone, whose file holds no calls at all
        "INSERT INTO sources (id, kind, fidelity, extraction_type, file_name, sha256,"
        " imported_at_utc) VALUES ('p2', 'axiom', ?, 'logical', 'p2.xlsx', 'y', ?)",
        (FULL, NOW),
    )
    p.conn.execute(
        "INSERT INTO devices (id, source_id, locator, label) VALUES ('dev:p2', 'p2', 'd', 'Tab')"
    )
    for day in ("01", "28"):
        p.call(f"03-{day} 12:00")
        p.message(f"03-{day} 12:01", "hi")
    document = 'QUILL used a phone with number 646-555-0111 (the "TARGET PHONE").'
    claim = "From March 10 through March 12, 2026, the TARGET PHONE holds no phone calls."
    why = "The document says the TARGET PHONE is QUILL's."
    s = used(p, "calls", app="Phone", phone="p1", after="2026-03-10", before="2026-03-12")
    assert _refused(p, claim, document, part(claim, "shown", searches=[s], why=why)) == ""
    p = Phone(fidelity=CHOSEN)
    s = used(p, "calls", app="Phone", phone="p1", after="2026-03-10", before="2026-03-12")
    assert _refused(p, claim, document, part(claim, "shown", searches=[s], why=why))
