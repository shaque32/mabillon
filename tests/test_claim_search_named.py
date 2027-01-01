"""Whose phone a part names, the contact it tells of, copies of one record, what "confirm" rests
on, and the document's own names and events (core/audit/claim_named.py and its neighbours). Every
name, number and text is made up."""

from __future__ import annotations

import pytest

from core.audit.claim_answer import AnswerCheck, ClaimAnswer
from core.audit.claim_terms import given
from tests.test_claim_search_checks import NOOR, NOW, OTTO, VERA, Phone, part, used

IDA = "+13125550188"
DOCUMENT = (
    'Vera QUILL is the user of 646-555-0111 (the "TARGET PHONE"). Noor ADEYEMI is the user of the'
    ' telephone assigned call number 646-555-0122 (the "ADEYEMI PHONE"). A source ("CS-1")'
    " communicated with QUILL using 312-555-0188. On March 6, 2026, agents searched a shed (the"
    ' "SEARCH").'
)


class Pair(Phone):
    """Vera Quill's phone p1 and Noor Adeyemi's p2, which holds copies of what the two sent."""

    def __init__(self, zone2: str | None = "America/New_York") -> None:
        super().__init__()
        self.person("noor", "Noor Adeyemi")
        self.person("otto", "Otto Lind")
        for app in ("SMS", "Phone", "Signal", "WhatsApp"):
            self.account(NOOR, app, tie="noor")
        c = self.conn
        c.execute(
            "INSERT INTO sources (id, kind, fidelity, extraction_type, file_name, sha256,"
            " imported_at_utc) SELECT 'p2', kind, fidelity, extraction_type, 'p2.xlsx', 'p2', ?"
            " FROM sources WHERE id = 'p1'",
            (NOW,),
        )
        c.execute(
            "INSERT INTO devices (id, source_id, locator, label, timezone)"
            " VALUES ('dev:p2', 'p2', 'd', 'Phone', ?)",
            (zone2,),
        )
        c.execute(
            "INSERT INTO stipulations VALUES ('stip:p2', 'device_owner', 'dev:p2', 'person:noor',"
            " 's', 'confirmed', 'expert:T', ?)",
            (NOW,),
        )

    def _second(self, ident: str, app: str, own: bool = False) -> str:
        aid = f"acc:p2:{app}:{ident}"
        self.conn.execute(
            "INSERT OR IGNORE INTO accounts (id, source_id, locator, device_id, app, identifier)"
            " VALUES (?, 'p2', ?, ?, ?, ?)",
            (aid, aid, "dev:p2" if own else None, app, ident),
        )
        return aid

    def on_second(self, when: str, text: str, *, out: bool, far: str = VERA) -> str:
        """A text message in Noor's phone."""
        self.n += 1
        mid, thread = f"msg:p2:{self.n}", f"th:p2:{far}"
        mine, theirs = self._second(NOOR, "SMS", own=True), self._second(far, "SMS")
        c = self.conn
        c.execute(
            "INSERT OR IGNORE INTO threads VALUES (?, 'p2', ?, 'dev:p2', 'SMS', NULL)",
            (thread, thread),
        )
        c.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, ts_utc, body) VALUES (?, 'p2', ?, ?, ?, ?, ?, ?)",
            (mid, str(self.n), thread, mine if out else theirs, "outgoing" if out else "incoming",
             self._utc(when), text),
        )  # fmt: skip
        c.execute(
            "INSERT INTO message_recipients VALUES (?, ?, NULL)", (mid, theirs if out else mine)
        )
        return mid

    def saved(self, phone: str, name: str, number: str) -> str:
        n = self.conn.execute("SELECT count(*) FROM contacts").fetchone()[0]
        self.conn.execute(
            "INSERT INTO contacts VALUES (?, ?, ?, ?, ?, ?)",
            (f"contact:{phone}:{n}", phone, f"k{n}", f"dev:{phone}", name, number),
        )
        return f"contact:{phone}:{n}"

    def group(self, when: str, text: str, others: list[str]) -> str:
        """A WhatsApp message of Vera's to a group."""
        self.n += 1
        mid = f"msg:p1:{self.n}"
        self.conn.execute(
            "INSERT OR IGNORE INTO threads VALUES ('th:g', 'p1', 'th:g', 'dev:p1', 'WhatsApp',"
            " 'Pier')"
        )
        self.conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, ts_utc, body) VALUES (?, 'p1', ?, 'th:g', ?, 'outgoing', ?, ?)",
            (mid, str(self.n), self.account(VERA, "WhatsApp", own=True), self._utc(when), text),
        )
        for x in others:
            self.conn.execute(
                "INSERT INTO message_recipients VALUES (?, ?, NULL)",
                (mid, self.account(x, "WhatsApp")),
            )
        return mid

    def asked(self, claim: str, *parts: dict) -> str:
        """Why code refuses an answer with the document at hand."""
        check = AnswerCheck(self.conn)
        check.who.document = DOCUMENT
        answer = ClaimAnswer.model_validate({"parts": list(parts)})
        return " / ".join(check.problems(claim, answer))


# ---------------------------------------------------------------- whose phone


def test_a_record_on_a_phone_is_one_of_that_phone_or_a_copy() -> None:
    p = Pair()
    hers = (p.on_second("03-04 09:00", "the crane is late", out=False, far=IDA), "the crane")
    mine = (p.message("03-04 10:00", "bring rope"), "bring rope")
    copy = (p.on_second("03-04 10:00", "bring rope", out=True), "bring rope")
    claim = 'A message on the TARGET PHONE reads "the crane is late."'
    assert "another phone's file" in p.asked(claim, part(claim, "shown", hers))
    claim = 'A message on the ADEYEMI PHONE reads "the crane is late."'
    assert p.asked(claim, part(claim, "shown", hers)) == ""
    claim = 'A message found on the TARGET PHONE reads "bring rope."'
    assert p.asked(claim, part(claim, "shown", mine)) == ""
    assert p.asked(claim, part(claim, "shown", copy)) == ""  # the target phone holds it too


def test_an_hour_on_a_phone_is_that_of_its_own_copy() -> None:
    p = Pair("America/Denver")
    mine = (p.message("03-04 10:00", "bring rope"), "bring rope")
    copy = (p.on_second("03-04 10:00", "bring rope", out=True), "bring rope")
    claim = 'On the ADEYEMI PHONE, the text "bring rope" stands at 10:00 a.m. on March 4, 2026.'
    assert p.asked(claim, part(claim, "shown", mine, copy))
    claim = claim.replace("10:00", "8:00")
    assert p.asked(claim, part(claim, "shown", mine, copy)) == ""


# ---------------------------------------------------------------- contacts


def test_one_contact_of_the_named_phone_has_the_name_and_the_number() -> None:
    p = Pair()
    dock = p.saved("p1", "Dock Man", IDA)
    ferry = p.saved("p1", "Ferry", "+13125550177")
    pal = p.saved("p2", "Pal", IDA)
    claim = 'The TARGET PHONE saved 312-555-0188 as "Dock Man."'
    assert p.asked(claim, part(claim, "shown", dock)) == ""
    assert p.asked(claim, part(claim, "shown", dock, ferry)) == ""
    claim = 'The TARGET PHONE saved 312-555-0188 as "Ferry."'
    assert "no one contact" in p.asked(claim, part(claim, "shown", dock, ferry))
    claim = 'The TARGET PHONE stored 312-555-0188 under the name "Pal."'
    assert "another phone's file" in p.asked(claim, part(claim, "shown", pal))
    claim = 'The number 312-555-0188 was saved as "Ferry."'
    assert "no one contact" in p.asked(claim, part(claim, "shown", dock, ferry))


# ---------------------------------------------------------------- what does not differ


def test_a_detail_that_a_copy_has_as_claimed_does_not_differ() -> None:
    p = Pair("America/Denver")
    p.message("03-04 10:00", "bring rope")
    copy = (p.on_second("03-04 10:00", "bring rope", out=True), "bring rope")
    head, tail = "At 10:00 a.m.", 'on March 4, 2026, ADEYEMI wrote "bring rope."'
    assert "another entry" in p.asked(
        f"{head} {tail}", part(head, "differs", copy), part(tail, "shown", copy)
    )
    first = "According to the ADEYEMI PHONE,"  # whose own copy has another hour
    assert (
        p.asked(
            f"{first} at 10:00 a.m. {tail}",
            part(first, "shown", copy),
            part("at 10:00 a.m.", "differs", copy),
            part(tail, "shown", copy),
        )
        == ""
    )


def test_an_app_the_record_has_does_not_differ() -> None:
    p = Pair()
    m = (p.message("03-04 10:00", "bring rope", app="Signal"), "bring rope")
    for app, passes in (("over Signal,", False), ("over WhatsApp,", True)):
        why = p.asked(
            f'On March 4, 2026, ADEYEMI wrote to QUILL {app} "bring rope."',
            part("On March 4, 2026, ADEYEMI wrote to QUILL", "shown", m),
            part(app, "differs", m),
            part('"bring rope."', "shown", m),
        )
        assert (why == "") is passes, why


def test_a_missed_call_is_a_call() -> None:
    p = Pair()
    c = p.call("03-04 10:00", 0, way="missed")
    why = p.asked(
        "At 10:00 a.m. on March 4, 2026, ADEYEMI called QUILL.",
        part("At 10:00 a.m. on March 4, 2026,", "shown", c),
        part("ADEYEMI called QUILL.", "differs", c, why="It was missed, so no call was made."),
    )
    assert "does not differ" in why


# ---------------------------------------------------------------- confirm


def _lind(account: str, because: str) -> dict:
    return {"account": account, "person": "LIND", "because": because}


def test_a_part_to_confirm_gets_every_check_but_the_one_it_asks() -> None:
    p = Pair()
    m = (p.message("03-04 10:00", "its otto, new phone", far=OTTO), "its otto")
    asks = _lind(f"SMS {OTTO}", f'in {m[0]} it writes "its otto, new phone"')
    for claim, passes in (
        ("LIND wrote to QUILL on March 4, 2026.", True),
        ("LIND sent QUILL four text messages on March 4, 2026.", False),
        ("LIND wrote to QUILL over Signal on March 4, 2026.", False),
    ):
        why = p.asked(claim, part(claim, "confirm", m, confirm=asks))
        assert (why == "") is passes, why


def test_how_a_call_went_is_checked_in_a_part_to_confirm() -> None:
    p = Pair()
    m = p.message("03-04 09:00", "its otto, new phone", far=OTTO)
    c = p.call("03-04 10:00", 0, way="missed", far=OTTO)
    asks = _lind(f"Phone {OTTO}", f'in {m} it writes "its otto, new phone"')
    for claim, passes in (
        ("QUILL missed a call from LIND on March 4, 2026.", True),
        ("QUILL answered a call from LIND on March 4, 2026.", False),
    ):
        why = p.asked(claim, part(claim, "confirm", c, confirm=asks))
        assert (why == "") is passes, why


def test_a_first_name_that_the_document_gives_points_to_a_person() -> None:
    p = Pair()
    m = (p.message("03-04 10:00", "its remy, new phone", far=IDA), "its remy")
    claim = "SOLBERG wrote to QUILL on March 4, 2026."
    asks = {"account": f"SMS {IDA}", "person": "SOLBERG", "because": f"{m[0]} says its remy"}
    check = AnswerCheck(p.conn)
    answer = ClaimAnswer.model_validate({"parts": [part(claim, "confirm", m, confirm=asks)]})
    for first, passes in (("Remy", True), ("Karl", False)):
        check.who.document = f"{first} SOLBERG is an associate of QUILL."
        assert (check.problems(claim, answer) == []) is passes


def test_a_reason_points_to_the_very_account() -> None:
    p = Pair()
    his = (p.message("03-04 10:00", "its otto, new phone", far=OTTO), "its otto")
    other = (p.message("03-05 10:00", "is the tide in", far=IDA), "is the tide in")
    claim = 'LIND wrote to QUILL on March 5, 2026, "is the tide in."'
    asks = _lind(f"SMS {IDA}", f'in {his[0]} somebody writes "its otto, new phone"')
    parts = [
        part("LIND", "confirm", other, confirm=asks),
        part(claim.removeprefix("LIND "), "shown", other),
    ]
    assert "points to 'LIND'" in p.asked(claim, *parts)
    p.saved("p1", "Otto L", IDA)
    contact = p.saved("p2", "Otto L", IDA)
    parts[0]["confirm"]["because"] = f"{contact} saves the number as Otto L"
    assert p.asked(claim, *parts) == ""


@pytest.mark.parametrize(
    ("zone", "text", "passes"),
    [
        ("America/New_York", "its 9pm here and still light", True),
        ("America/Chicago", "its 9pm here and still light", False),
        ("America/Chicago", "again??", False),
    ],
)
def test_a_reason_for_a_zone_says_where_or_when(zone: str, text: str, passes: bool) -> None:
    p = Pair(None)
    p.zone = "UTC"
    says = (p.on_second("03-05 02:00", text, out=True, far=IDA), text)
    m = (p.on_second("03-05 15:00", "is the tide in", out=False, far=IDA), "is the tide in")
    hour = "10:00 a.m." if zone == "America/New_York" else "9:00 a.m."
    head, tail = f"At {hour} on March 5, 2026,", 'ADEYEMI received "is the tide in."'
    asks = {"phone": "p2", "zone": zone, "because": f"{says[0]} was sent from there"}
    why = p.asked(f"{head} {tail}", part(head, "confirm", m, confirm=asks), part(tail, "shown", m))
    assert (why == "") is passes, why


# ---------------------------------------------------------------- the document


@pytest.mark.parametrize(
    ("text", "label", "value"),
    [
        ('A source ("CS-1") communicated with QUILL using 312-555-0188.', "CS-1", "312-555-0188"),
        ('Agents refer to 312-555-0188 as the "BURNER".', "BURNER", "312-555-0188"),
        ('A man who bought from QUILL (the "BUYER") used 312-555-0188.', "BUYER", "312-555-0188"),
        ('Vera QUILL (the "BUYER") used 312-555-0188.', "BUYER", "Vera QUILL"),
        ("CS-1 told QUILL to call from 312-555-0188.", "CS-1", None),
        ("Otto LIND is an associate of QUILL.", "LIND", None),
    ],
)
def test_what_a_document_gives_a_label(text: str, label: str, value: str | None) -> None:
    assert given(text, label, {"quill", "vera quill", "lind"}) == ([value] if value else [])


@pytest.mark.parametrize(
    ("words", "when", "passes"),
    [
        ("On the day of the SEARCH,", "03-06 09:00", True),
        ("The day before the SEARCH,", "03-05 09:00", True),
        ("The night before the SEARCH,", "03-05 21:00", True),
        ("The night before the SEARCH,", "03-06 07:00", False),
        ("Two hours after the SEARCH,", "03-06 09:00", False),
        ("Minutes before the SEARCH,", "03-06 09:00", False),
        ("During the SEARCH,", "03-06 09:00", False),
        ("Within an hour of the SEARCH,", "03-06 09:00", False),
    ],
)
def test_an_event_that_the_document_gives_no_hour(words: str, when: str, passes: bool) -> None:
    p = Pair()
    m = (p.message(when, "bring rope"), "bring rope")
    claim = f'{words} ADEYEMI texted QUILL "bring rope."'
    why = p.asked(claim, part(claim, "shown", m, why="The SEARCH was on March 6, 2026."))
    assert (why == "") is passes, why


def test_the_day_before_an_event_sets_no_two_records_in_order() -> None:
    p = Pair()
    a = (p.message("03-05 09:00", "bring rope"), "bring rope")
    b = (p.message("03-05 09:04", "how much", out=True), "how much")
    head = 'The day before the SEARCH, ADEYEMI texted QUILL "bring rope,"'
    tail = 'to which QUILL replied "how much."'
    assert p.asked(f"{head} {tail}", part(head, "shown", a), part(tail, "shown", b)) == ""


# ---------------------------------------------------------------- each, order, one of a group


def test_each_answer_came_within_the_time() -> None:
    p = Pair()
    ids = []
    for day, minutes in (("04", 3), ("05", 11)):
        p.message(f"03-{day} 09:00", "are you up", out=True)
        ids.append((p.message(f"03-{day} 09:{minutes:02}", f"yes {day}"), f"yes {day}"))
    claim = "ADEYEMI answered both of the texts that QUILL sent within {} minutes."
    late = claim.format("five")
    assert "minutes after what it answers" in p.asked(late, part(late, "shown", *ids))
    late = claim.format("fifteen")
    assert "minutes" not in p.asked(late, part(late, "shown", *ids)).replace(late[:60], "")


@pytest.mark.parametrize(("word", "passes"), [("before which", False), ("after which", True)])
def test_before_which_is_an_order(word: str, passes: bool) -> None:
    p = Pair()
    a = (p.message("03-05 09:00", "bring rope"), "bring rope")
    b = (p.message("03-05 09:04", "or a net"), "or a net")
    head = 'On March 5, 2026, ADEYEMI wrote "bring rope,"'
    tail = f'{word} she wrote "or a net."'
    why = p.asked(f"{head} {tail}", part(head, "shown", a), part(tail, "shown", b))
    assert (why == "") is passes, why


def test_a_price_is_named_by_the_side_that_wrote_it() -> None:
    p = Pair()
    m = (p.message("03-05 09:00", "240 each", out=True), "240 each")
    claim = 'On March 5, 2026, {} named a price of "240 each."'
    assert p.asked(claim.format("QUILL"), part(claim.format("QUILL"), "shown", m)) == ""
    assert p.asked(claim.format("ADEYEMI"), part(claim.format("ADEYEMI"), "shown", m))


def test_a_message_to_a_group_is_not_one_to_a_single_person() -> None:
    p = Pair()
    m = (p.group("03-05 09:00", "bring rope", [NOOR, OTTO, IDA]), "bring rope")
    claim = 'On March 5, 2026, QUILL wrote to ADEYEMI over WhatsApp, "bring rope."'
    assert "went to a group" in p.asked(claim, part(claim, "shown", m))
    claim = 'On March 5, 2026, QUILL wrote to a WhatsApp group with ADEYEMI, "bring rope."'
    assert "went to a group" not in p.asked(claim, part(claim, "shown", m))


# ---------------------------------------------------------------- right answers let through


def test_the_side_a_person_answers_from_is_the_next_parts() -> None:
    p = Pair()
    a = (p.message("03-05 09:00", "bring rope", out=True), "bring rope")
    b = (p.message("03-05 09:04", "how much"), "how much")
    head, tail = "On March 5, 2026, QUILL texted ADEYEMI,", 'who answered "how much."'
    claim = f"{head} {tail}"
    assert p.asked(claim, part(head, "shown", a), part(tail, "shown", b)) == ""
    c = (p.message("03-05 09:10", "ten feet", out=True), "ten feet")
    turned = f'{head} who answered "ten feet."'
    assert p.asked(turned, part(head, "shown", a), part('who answered "ten feet."', "shown", c))


def test_a_label_with_a_number_is_no_word_a_log_lacks() -> None:
    p = Pair()
    c = p.call("03-05 09:00", 0, way="missed", far=IDA)
    claim = "On March 5, 2026, at 9:00 a.m., QUILL missed a call from CS-1."
    why = "The document says CS-1 used 312-555-0188."
    assert "no expert tied it" in p.asked(claim, part(claim, "shown", c, why=why))


@pytest.mark.parametrize(
    "words", ["arranged a time of 3 p.m. on Monday, March 9.", "settled on Monday, March 9."]
)
def test_a_time_that_two_settle_on_is_none_of_a_record(words: str) -> None:
    p = Pair()
    a = (p.message("03-05 09:00", "monday 3pm?"), "monday 3pm?")
    b = (p.message("03-05 09:04", "ok monday 3pm", out=True), "ok monday 3pm")
    claim = f"On March 5, 2026, ADEYEMI and QUILL {words}"
    assert p.asked(claim, part(claim, "shown", a, b)) == ""


def test_minutes_after_an_answer_belong_to_the_call_told_of_next() -> None:
    p = Pair()
    a = (p.message("03-05 09:00", "bring rope", out=True), "bring rope")
    b = (p.message("03-05 09:04", "on it"), "on it")
    c = p.call("03-05 09:07", 90)
    head = 'On March 5, 2026, QUILL texted ADEYEMI "bring rope"'
    mid, tail = 'and, three minutes after she answered "on it,"', "called her."
    parts = [part(head, "shown", a), part(mid, "shown", b, c), part(tail, "shown", c)]
    assert p.asked(f"{head} {mid} {tail}", *parts) == ""


def test_a_count_of_a_search_still_holds() -> None:
    p = Pair()
    m = [(p.message(f"03-05 09:0{n}", f"rope {n}"), f"rope {n}") for n in range(3)]
    claim = "On March 5, 2026, the TARGET PHONE received three text messages from ADEYEMI."
    found = used(p, "messages", **{"from": "ADEYEMI", "after": "2026-03-05",
                                   "before": "2026-03-05"})  # fmt: skip
    assert p.asked(claim, part(claim, "shown", *m, searches=[found])) == ""


@pytest.mark.parametrize(
    ("where", "copied", "finding", "refused"),
    [
        ("the logs of the TARGET PHONE and the ADEYEMI PHONE show", False, "differs", True),
        ("the logs of the TARGET PHONE and the ADEYEMI PHONE show", False, "open", False),
        ("the logs of the TARGET PHONE and the ADEYEMI PHONE show", True, "shown", False),
    ],
)
def test_what_is_missing_from_one_file_does_not_differ(where, copied, finding, refused) -> None:
    p = Pair()
    p.message("03-02 10:00", "hello"), p.message("03-06 10:00", "hello")
    cited = [(p.message("03-04 10:00", "bring rope", out=True), "bring rope")]
    if copied:
        cited.append((p.on_second("03-04 10:00", "bring rope", out=False), "bring rope"))
    said = 'QUILL texted ADEYEMI "bring rope" on March 4, 2026,'
    got = p.asked(f"{said} as {where}.", part(said, "shown", *cited),
                  part(f"as {where}", finding, *cited))  # fmt: skip
    assert ("missing from a file" in got) is refused, got
