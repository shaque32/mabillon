"""Who a claim says a party to a message or a call is (core/audit/claim_party.py): a name, a
number, one of the case's own words, or a word that says nothing of them. Every other is open."""

from __future__ import annotations

import pytest

from tests.test_claim_search_checks import Phone, part

FAR = "+16465550133"
NOW = "2026-01-01T00:00:00Z"
WORDS = (
    "the defendant",
    "the Defendant",
    "Defendant",
    "the co-defendant",
    "the suspect",
    "a suspect",
    "the subject",
    "the accused",
    "the target",
    "the perpetrator",
    "the offender",
    "the shooter",
    "the killer",
    "the thief",
    "the robber",
    "the trafficker",
    "the dealer",
    "a drug dealer",
    "a man",
    "a woman",
    "an unknown man",
    "a male",
    "an older male",
    "a girl",
    "a minor",
    "a 16-year-old",
    "a teenager",
    "the minor victim",
    "the victim",
    "the complainant",
    "the decedent",
    "the deceased",
    "the witness",
    "an informant",
    "the fence",
    "the buyer",
    "his supplier",
    "the getaway driver",
    "the lookout",
    "the ringleader",
    "the husband",
    "his wife",
    "her cousin",
    "the boyfriend",
    "her ex",
    "a relative",
    "a neighbor",
    "the landlord",
    "police",
    "a detective",
    "the undercover",
    "an undercover officer",
    "an accomplice",
    "the man in the red car",
    "the person who shot Levi Stone",
    "a person with a gun",
    "the armed caller",
    "a male caller",
    "someone at the garage",
    "one of the robbers",
    "two men",
    "the gunman",
    "the organizer",
    "his lawyer",
    "the plug",
    "the connect",
    "the respondent",
    "the petitioner",
    "the arrestee",
    "the fugitive",
    "the parolee",
    "a gang member",
    "the crew's driver",
    "a co-worker",
    "the nurse",
    "the teacher",
    "the burglar",
    "the arsonist",
    "the escort",
    "the pimp",
    "the straw purchaser",
    "the mule",
)
# what each is said to have done, and the record it is laid beside
WROTE = (
    "{N} texted QUILL, asking for 300.",
    "On March 4, 2026, {N} sent QUILL a text asking for 300.",
    "QUILL received a text from {N} asking for 300.",
    "QUILL got {n}'s text asking for 300.",
    "{N} wrote to QUILL that they needed 300.",
    "A text from {n} to QUILL asked for 300.",
    "It was {n} who texted QUILL asking for 300.",
    "The sender of the text asking QUILL for 300 was {n}.",
    "At 10:00 a.m. {n} asked QUILL for 300.",
    "{N} messaged QUILL.",
    "QUILL was texted by {n}.",
    "QUILL heard from {n}.",
)
CALLED = (
    "{N} called QUILL.",
    "QUILL received a call from {n}.",
    "QUILL spoke with {n}.",
    "QUILL and {n} had a call on March 6, 2026.",
    "There was a call between QUILL and {n}.",
    "{N}'s call to QUILL lasted one minute.",
    "The caller was {n}.",
    "QUILL answered a call from {n}.",
    "On March 6, 2026 at 11:00 a.m., {n} phoned QUILL.",
)
GOT = (
    "QUILL texted {n}.",
    "QUILL told {n} it was ok.",
    "QUILL sent {n} a text.",
    "QUILL sent a text to {n}.",
    "{N} received a text from QUILL.",
    "{N} got a text from QUILL saying ok lamp.",
    "QUILL's text went to {n}.",
    "QUILL replied to {n}.",
)
OTHER_ORDERS = (
    "The shooter and QUILL texted each other.",
    "QUILL and the shooter texted each other.",
    "Vera Quill, the shooter, texted someone.",
    "The shooter dropped QUILL a text.",
    "QUILL was in contact with the shooter.",
    "QUILL exchanged texts with the shooter.",
    "A text went from the shooter to QUILL.",
    "The shooter used the number to text QUILL.",
    "The shooter took the gun and texted QUILL.",
    "The text was sent by the shooter.",
    "The text to QUILL came from the shooter.",
    "The text asking for 300 came from the shooter.",
    "The text QUILL received was from the shooter.",
    "QUILL got a message, sent by the shooter, asking for 300.",
    "Asking for 300, the shooter texted QUILL.",
    "In a text to QUILL, the shooter asked for 300.",
    "In a text, the shooter asked QUILL for 300.",
    "The shooter's message asked for 300.",
    "The shooter's phone sent QUILL a text.",
    "The shooter's number texted QUILL.",
    "A phone used by the shooter texted QUILL.",
    "The number, used by the shooter, texted QUILL.",
    "The user, a convicted felon, texted QUILL.",
    "The user, who is a convicted felon, texted QUILL.",
    "The sender, a man, asked for 300.",
    "An adult male wrote to QUILL.",
    "The 34-year-old texted QUILL.",
    "Somebody from the crew texted QUILL.",
    "The caller, later found to be the shooter, asked for 300.",
    "On the morning of the murder, the killer texted QUILL.",
    "QUILL's supplier asked for 300.",
    "QUILL's killer texted QUILL.",
    "The person responsible for the killing texted QUILL.",
    "The person who did it texted QUILL.",
    "The individual charged in Count One texted QUILL.",
    "The individual arrested on March 9 texted QUILL.",
    "The user charged in this case texted QUILL.",
    "The author of the threat texted QUILL.",
    "Two conspirators texted QUILL.",
    "Conspirators texted QUILL.",
    "Law enforcement texted QUILL.",
    "The Government's informant texted QUILL.",
    "THE DEFENDANT texted QUILL.",
    "The Target Subject texted QUILL.",
    "the above-named defendant texted QUILL.",
    "Said defendant texted QUILL.",
    "This defendant texted QUILL.",
    "Defendants texted QUILL.",
    "Both defendants texted QUILL.",
    "The defendant had texted QUILL.",
    "The defendant did text QUILL.",
    "The defendant sent over a text.",
    "The defendant, on March 4, texted QUILL.",
    "The defendant, using a number ending in 0133, texted QUILL.",
    "The defendant then texted QUILL.",
    "The defendant reached out to QUILL by text.",
    "The defendant hit up QUILL by text.",
    "The defendant pinged QUILL by text.",
    "The defendant told QUILL he needed 300.",
    "The defendant said he needed 300.",
    "The defendant demanded 300 from QUILL.",
    "The defendant requested 300 from QUILL.",
    "The defendant wanted 300 from QUILL.",
    "The defendant needed 300.",
    "The defendant solicited QUILL for 300.",
    "The defendant begged QUILL for 300.",
    "QUILL was asked for 300 by the defendant.",
    "300 was asked for by the defendant.",
    "The one asking QUILL for 300 was the defendant.",
    "Whoever texted QUILL was the defendant.",
    "QUILL's correspondent was the defendant.",
    "QUILL's contact was the defendant.",
    "Here the defendant asks QUILL for 300.",
    "The defendant asks QUILL for 300.",
    "The defendant texts QUILL.",
    "The defendant writes QUILL, asking for 300.",
    "The defendant is asking QUILL for 300.",
    "Text from defendant to QUILL.",
    "Text, defendant to QUILL.",
    'Defendant to QUILL: "need 300 tonight".',
    'The defendant: "need 300 tonight".',
    '"need 300 tonight," the defendant wrote.',
    '"need 300 tonight," wrote the defendant.',
    '"need 300 tonight," said the defendant to QUILL.',
    "It was the defendant.",
    "The defendant was the sender.",
    "The defendant was the one who texted QUILL.",
    "The defendant is the person asking QUILL for 300.",
    "The defendant appears as the sender of the text.",
    "The defendant's request for 300 reached QUILL.",
    "QUILL had a request for 300 from the defendant.",
    "QUILL had word from the defendant.",
    "He, the defendant, texted QUILL.",
)
NOBODY = (
    "the user",
    "the caller",
    "the sender",
    "a person",
    "someone",
    "the other party",
    "the contact",
    "an unknown number",
    "the number ending in 0133",
    FAR,
)


def _phone() -> tuple[Phone, tuple[str, str], tuple[str, str], tuple[str, str]]:
    p = Phone()
    wrote = p.message("03-04 10:00", "need 300 tonight", far=FAR)
    got = p.message("03-06 10:00", "ok lamp", far=FAR, out=True)
    call = p.call("03-06 11:00", 60, way="incoming", far=FAR)
    return p, (wrote, "need 300 tonight"), (got, "ok lamp"), (call, "")


def _put(form: str, word: str) -> str:
    return form.format(N=word[0].upper() + word[1:], n=word)


@pytest.mark.parametrize("word", WORDS)
def test_any_word_that_says_who_a_party_is_stays_open(word: str) -> None:
    p, wrote, got, call = _phone()
    for forms, cited in ((WROTE, wrote), (CALLED, call), (GOT, got)):
        for form in forms:
            claim = _put(form, word)
            assert p.refused(claim, part(claim, "shown", cited)), claim
    claim = _put(WROTE[0], word)
    assert p.refused(claim, part(claim, "differs", wrote)), claim


@pytest.mark.parametrize("claim", OTHER_ORDERS)
def test_in_any_order_of_words(claim: str) -> None:
    p, wrote, *_ = _phone()
    assert p.refused(claim, part(claim, "shown", wrote))


@pytest.mark.parametrize("word", NOBODY)
def test_a_word_that_says_nothing_of_a_party_stays_shown(word: str) -> None:
    p, wrote, got, call = _phone()
    for form, cited in (
        ("{N} texted QUILL, asking for 300.", wrote),
        ("At 10:00 a.m. {n} asked QUILL for 300.", wrote),
        ("QUILL received a call from {n}.", call),
        ("QUILL sent a text to {n}.", got),
    ):
        claim = _put(form, word)
        assert not p.refused(claim, part(claim, "shown", cited)), claim


def test_the_rest_stays_shown_beside_an_open_part() -> None:
    p, wrote, *_ = _phone()
    claim = "The defendant texted QUILL, asking for 300."
    who, what = "The defendant", "texted QUILL, asking for 300."
    assert not p.refused(claim, part(who, "open"), part(what, "shown", wrote))


@pytest.mark.parametrize("alias", ["the defendant", "Defendant"])
def test_it_settles_when_an_expert_records_it_as_a_name_of_whom_they_tied(alias: str) -> None:
    for tie in ("adeyemi", ""):
        p = Phone()
        p.person("adeyemi", "Tobi Adeyemi")
        p.account(FAR, tie=tie)
        p.conn.execute(
            "INSERT INTO person_aliases SELECT id, ?, 'expert:T', ? FROM persons WHERE name = ?",
            (alias, NOW, "Tobi Adeyemi"),
        )
        theirs = (p.message("03-04 10:00", "need 300 tonight", far=FAR), "need 300 tonight")
        other = (p.message("03-04 11:00", "need 300 now", far="+17185550111"), "need 300 now")
        for claim in (
            "The defendant texted QUILL, asking for 300.",
            "QUILL got a text from the defendant asking for 300.",
        ):
            assert bool(p.refused(claim, part(claim, "shown", theirs))) is not bool(tie), claim
            assert p.refused(claim, part(claim, "shown", other)), claim
        turned = "QUILL texted the defendant, asking for 300."
        assert p.refused(turned, part(turned, "shown", theirs))


@pytest.mark.parametrize(
    "claim",
    [
        f"{FAR} was saved to Vera Quill.",
        f"QUILL saved Vera Quill's number as {FAR}.",
        f"The number {FAR} was saved as Vera Quill.",
        f"Vera Quill was stored in the phone at {FAR}.",
        "The number ending in 0133 was labeled Vera Quill.",
        f"The contact Vera Quill has the number {FAR}.",
        f"Vera Quill's contact entry holds {FAR}.",
    ],
)
def test_a_saved_name_is_shown_by_the_contact_entry_that_holds_it(claim: str) -> None:
    p, wrote, *_ = _phone()
    for n, (name, number) in enumerate((("Vera Quill", FAR), ("Kemal", "+17185550111"))):
        p.conn.execute(
            "INSERT INTO contacts (id, source_id, locator, device_id, name, identifier)"
            " VALUES (?, 'p1', ?, 'dev:p1', ?, ?)",
            (f"contact:p1:x{n}", f"x{n}", name, number),
        )
    assert not p.refused(claim, part(claim, "shown", ("contact:p1:x0", "")))
    assert p.refused(claim, part(claim, "shown", wrote))
    assert p.refused(claim, part(claim, "differs", wrote))
    assert p.refused(claim, part(claim, "shown", ("contact:p1:x1", "")))


@pytest.mark.parametrize("word", ["the burglar", "the defendant", "a dealer", "the baker"])
@pytest.mark.parametrize(
    "form",
    [
        "NOOR texted QUILL, {n}.",
        "He texted QUILL, {n}.",
        "The user asked QUILL ({n}) for 300.",
        "QUILL, {n}, got a text asking for 300.",
        "{N}, using a phone, texted QUILL.",
        "On March 4, 2026, {n}, using a phone, texted QUILL.",
        "{N}, needing 300, wrote to QUILL.",
        "{N} was the sender of a text to QUILL.",
        "{N} was the one who texted QUILL.",
        "{N} was in contact with QUILL.",
        "The text was {n}'s.",
        "{N} took part in a text exchange with QUILL.",
        f"{FAR} was saved to {{n}}.",
        f"QUILL saved {{n}}'s number as {FAR}.",
        f"{{N}} was stored in the phone at {FAR}.",
        f"The contact for {{n}} has the number {FAR}.",
    ],
)
def test_beside_a_name_as_a_side_or_as_a_saved_name(form: str, word: str) -> None:
    p, wrote, *_ = _phone()
    claim = _put(form, word)
    assert p.refused(claim, part(claim, "shown", wrote))


@pytest.mark.parametrize("who", ["Your affiant", "The affiant", "I", "We", "Agents"])
def test_whoever_wrote_the_claim_is_no_party_either(who: str) -> None:
    p, wrote, *_ = _phone()
    claim = f"{who} texted QUILL."
    assert p.refused(claim, part(claim, "shown", wrote))


@pytest.mark.parametrize(
    "claim",
    [
        "The user texted QUILL, the same day, asking for 300.",
        "The user, using a phone, texted QUILL.",
        "The user was the sender of a text to QUILL.",
        "Someone else was the sender of the text.",
        "The user was in contact with QUILL.",
        "The text, sent on March 4, 2026, asked QUILL for 300.",
        "Your affiant learned that a user texted QUILL.",
    ],
)
def test_their_right_twins_stay_shown(claim: str) -> None:
    p, wrote, *_ = _phone()
    assert not p.refused(claim, part(claim, "shown", wrote))


def test_a_word_a_number_is_saved_under_is_the_entrys() -> None:
    p, wrote, *_ = _phone()
    p.conn.execute(
        "INSERT INTO contacts (id, source_id, locator, device_id, name, identifier)"
        " VALUES ('contact:p1:x0', 'p1', 'x0', 'dev:p1', 'Burglar', ?)",
        (FAR,),
    )
    for name, shown in (("Burglar", True), ("the burglar", True), ("the dealer", False)):
        claim = f"{FAR} was saved as {name}."
        assert bool(p.refused(claim, part(claim, "shown", ("contact:p1:x0", "")))) is not shown


@pytest.mark.parametrize(
    "cut",
    [
        ("Vera", " Quill texted someone."),
        ("A user wrote to Vera", "Quill."),
        ("The user at +16465", "550133 texted QUILL."),
    ],
)
def test_no_part_begins_or_ends_inside_a_name(cut: tuple[str, str]) -> None:
    p, wrote, *_ = _phone()
    claim = cut[0] + (" " if cut[1] == "Quill." else "") + cut[1]
    got = p.refused(claim, *(part(x, "shown", wrote) for x in cut))
    assert "inside the name" in got
    claim = "A user texted Vera Quill."
    parts = (part("A user", "open"), part("texted Vera Quill.", "shown", wrote))
    assert "inside the name" not in p.refused(claim, *parts)
