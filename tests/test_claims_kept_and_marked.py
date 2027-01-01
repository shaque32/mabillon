"""Claims in the document's words are kept, and what the paragraph does not tie together is marked:
app names broken at a line end, a table's title, call-log rows, words found only inside a quote,
and a count of one."""

import json
import re
import time

import pytest

from core.audit._llm_json import CloudPaused
from core.claims import extract, guard, left_out, limits, places, written
from core.claims.extract import names_not_in, quotes_in, whole_words
from core.claims.places import Place, stray_days
from core.claims.propose import load_paragraphs, propose_claims
from core.claims.safe_type import rests_outside
from core.contracts import ClaimStatus, ClaimType
from core.llm.runtime import FakeModel
from core.review import actions
from tests.test_claim_days import _kept
from tests.test_claim_days_paused import DOWN
from tests.test_claims_left_out import NOW, _case, _claim
from tests.test_claims_propose import _db
from tests.test_cloud import FakeCloud
from ui import setup_claims


def _proposed(tmp_path, paragraph: str, text: str, kind: str = "communication", span: str = ""):
    """The one claim stored from the paragraph and why it waits, or None when it was dropped."""
    conn, ex = _case(tmp_path, [_claim(text, span or paragraph[:30], kind)], [])
    conn.execute("UPDATE govdoc_paragraphs SET text = ? WHERE id = 'para:gd1:1'", (paragraph,))
    conn.commit()
    got = propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW).claims
    if not got:
        return None
    (c,) = got
    return left_out.why_alone(conn, c.paragraph_id, c.text, c.claim_type)


def _marks(paragraph: str, text: str, kind: str = "communication", span: str = "") -> list[str]:
    return [x.words for x in limits.lost_limits(text, paragraph, ClaimType(kind), span)]


AT = "On May 5, 2026, at 9:05 p.m., REYES "


@pytest.mark.parametrize(
    ("paragraph", "claim", "names"),
    [
        ("called DIAZ on Whats-\nApp.", "called DIAZ on WhatsApp.", ()),
        ("sent DIAZ a Tele\x02\ngram message.", "sent DIAZ a Telegram message.", ()),
        ("sent DIAZ a Snap-\nchat message.", "sent DIAZ a Snapchat message.", ()),
        # another spelling of the same app: kept, and marked
        ("placed a Face Time call to DIAZ.", "placed a FaceTime call to DIAZ.", ("FaceTime",)),
        ("called DIAZ on What's App.", "called DIAZ on WhatsApp.", ("WhatsApp",)),
        ("sent DIAZ an i-Message.", "sent DIAZ an iMessage.", ("iMessage",)),
        ("wrote DIAZ on FB Messenger.", "wrote DIAZ on Facebook Messenger.", ("Facebook",)),
    ],
)
def test_an_app_name_broken_or_spelled_another_way_is_kept(tmp_path, paragraph, claim, names):
    why = _proposed(tmp_path, AT + paragraph, AT + claim)
    assert why is not None and why.names == names


def test_an_app_the_paragraph_never_names_is_still_dropped(tmp_path):
    assert _proposed(tmp_path, AT + "called DIAZ.", AT + "called DIAZ on WhatsApp.") is None


@pytest.mark.parametrize(
    "title",
    [
        "Table 2 lists the calls between REYES and DIAZ on May 4, 2026.",
        "Table 2 sets out the calls that DIAZ made to PETROV on the night of the robbery.",
        "Table 2 lists missed calls from DIAZ.",
        "The table lists selected messages of REYES.",
    ],
)
def test_a_claim_that_opens_like_a_tables_title_is_kept_and_waits(tmp_path, title):
    why = _proposed(tmp_path, title, title)
    assert why is not None and why.unclear


LOG = (
    "Date  Time  From  To  Duration\n"
    "05/04/2026  9:05 p.m.  REYES  DIAZ  0:45\n"
    "05/04/2026  9:10 p.m.  DIAZ  PETROV  62:10\n"
    "05/06/2026  9:20 p.m.  REYES  PETROV  1:10"
)


@pytest.mark.parametrize(
    "claim",
    [
        "On 05/04/2026, at 9:05 p.m., REYES called DIAZ for 45 seconds.",
        "On May 4, 2026, at 9:05 p.m., REYES called DIAZ for 0:45.",
        "On May 4, 2026, at 9:10 p.m., DIAZ called PETROV for 62 minutes and 10 seconds.",
        "On May 4, 2026, REYES called DIAZ at 9:05 p.m., and DIAZ called PETROV at 9:10 p.m.",
    ],
)
def test_a_claim_that_stands_in_one_row_is_not_marked(claim):
    assert _marks(LOG, claim) == []


@pytest.mark.parametrize(
    "claim",
    [
        "On May 4, 2026, at 9:10 p.m., DIAZ called PETROV for 0:45.",
        "On May 4, 2026, at 9:10 p.m., DIAZ called PETROV for 45 seconds.",
        "On May 6, 2026, at 9:05 p.m., REYES called DIAZ.",
        "On May 6, 2026, REYES called DIAZ for 45 seconds.",
        "On May 4, 2026, at 9:05 p.m., REYES called PETROV.",
        "At 9:20 p.m., REYES called DIAZ.",
    ],
)
@pytest.mark.parametrize("gap", ["  ", " ", "\t", " | "])
def test_a_claim_made_of_two_rows_is_marked(claim, gap):
    assert _marks(LOG.replace("  ", gap), claim)


SAID = "On May 4, 2026, at 9:05 p.m., REYES texted DIAZ, "


@pytest.mark.parametrize(
    ("said", "claim"),
    [
        ('"meet at 5:30"', 'On May 4, 2026, at 5:30, REYES texted DIAZ "meet at 5:30".'),
        ("'it took 40 minutes to come'", "On May 4, 2026, REYES called DIAZ for 40 minutes."),
        ('"three of them"', "On May 4, 2026, REYES sent DIAZ three texts."),
        ('"it was in May 2025"', "In May 2025, REYES texted DIAZ."),
        ("\u201csee you May 9, 2026\u201d", "On May 9, 2026, at 9:05 p.m., REYES texted DIAZ."),
    ],
)
def test_a_figure_the_paragraph_gives_only_inside_a_quote_is_marked(said, claim):
    assert "quoted" in [x.kind for x in limits.lost_limits(claim, SAID + said, "communication", "")]


@pytest.mark.parametrize(
    ("said", "claim"),
    [
        ('"meet at 5:30"', 'On May 4, 2026, at 9:05 p.m., REYES texted DIAZ "meet at 5:30".'),
        ('"see you May 4"', "On May 4, 2026, at 9:05 p.m., REYES texted DIAZ."),
        ('"bring one"', "On May 4, 2026, at 9:05 p.m., REYES sent DIAZ one text."),
    ],
)
def test_a_figure_given_as_the_paragraph_gives_it_is_not(said, claim):
    assert _marks(SAID + said, claim) == []


@pytest.mark.parametrize(
    "claim",
    [
        "REYES called DIAZ once on May 4, 2026.",
        "REYES made one call to DIAZ on May 4, 2026.",
        "REYES made a single call to DIAZ on May 4, 2026.",
        "REYES called DIAZ one time on May 4, 2026.",
    ],
)
def test_one_is_a_count_when_the_paragraph_gives_another(claim):
    assert _marks("REYES called DIAZ three times on May 4, 2026.", claim, "count")


@pytest.mark.parametrize(
    ("paragraph", "claim"),
    [
        ("REYES called DIAZ once on May 4, 2026, and PETROV three times.",
         "REYES called DIAZ once on May 4, 2026."),
        ("REYES made two calls, one to DIAZ and one to PETROV, on May 4, 2026.",
         "REYES made one call to DIAZ on May 4, 2026."),
        ("On May 4, 2026, REYES sent DIAZ a text, and DIAZ sent six back.",
         "On May 4, 2026, REYES sent DIAZ one text."),
    ],
)  # fmt: skip
def test_a_one_the_paragraph_gives_is_not_marked(paragraph, claim):
    assert _marks(paragraph, claim, "count") == []


def test_a_word_parted_inside_single_quotes_is_joined():
    para = AT + "wrote 'bring the counter-\nfeit' to DIAZ."
    assert quotes_in(AT + 'wrote "bring the counterfeit" to DIAZ.', para)


PHONE = " on May 4, 2026, at 9:05 p.m."


@pytest.mark.parametrize(
    "act",
    [
        "REYES reset the phone",
        "REYES locked the phone",
        "REYES changed the number of his phone",
        "REYES changed the passcode",
        "The phone was powered off by REYES",
        "REYES shared the account with DIAZ",
        "REYES recorded DIAZ on video",
        "REYES restored the device",
    ],
)
def test_what_somebody_did_to_the_phone_is_an_event(act):
    got = rests_outside(act + PHONE + " after the call to DIAZ.", ClaimType.COMMUNICATION)
    assert got is not None and got[0] is ClaimType.EVENT


@pytest.mark.parametrize(
    "act",
    [
        "REYES called the phone",
        "DIAZ messaged the account",
        "REYES used the phone to call DIAZ",
        "The phone recorded a call from DIAZ",
        "The device recorded DIAZ as the caller",
        "The phone was contacted by DIAZ",
        "REYES left the phone a voicemail",
        "REYES redialed the phone",
        "The phone was powered off",
    ],
)
def test_a_call_to_the_phone_and_its_own_record_keep_their_type(act):
    assert rests_outside(act + PHONE + ".", ClaimType.COMMUNICATION) is None


CALLED = "On May 5, 2026, at 3:05 p.m., REYES called DIAZ."


@pytest.mark.parametrize(
    ("between", "own", "day"),
    [
        ("On May 6, 2026, REYES phoned DIAZ.", "After that call, DIAZ sent a photo.", None),
        ("On May 6, 2026, DIAZ left a voicemail.", "After that call, DIAZ sent a photo.", None),
        ("On May 6, 2026, he was arrested.", "After that call, DIAZ sent a photo.", "May 5, 2026"),
        ("REYES was a customer there.", "After that call, DIAZ sent a photo.", "May 5, 2026"),
    ],
)  # fmt: skip
def test_the_day_of_a_nearer_record_of_the_same_kind_wins(between, own, day):
    assert _kept(CALLED, own, "May 5, 2026", between) == day


def test_a_number_of_many_digits_never_stops_the_checks():
    digits = "9" * 5000
    para = f"{CALLED} The hash is {digits}. On May {digits}, 2026, the {digits}th call."
    assert names_not_in(CALLED, para) == []
    names_not_in(f"REYES called DIAZ {digits} times on May {digits}, 2026.", para)
    limits.lost_limits(f"REYES called DIAZ {digits} times.", para, ClaimType.COUNT, "")


@pytest.mark.parametrize(
    "unit",
    [
        "a",
        "a-",
        "5 and ",
        "not ",
        "not not ",
        "did not call, ",
        "the night of ",
        "n't ",
        "May 5 ",
        "5/7 ",
    ],
)
def test_a_long_run_of_the_same_words_is_read_in_time(unit):
    """Four times the text takes about four times as long, not sixteen."""
    claim = "REYES called DIAZ for 5 minutes on May 5, 2026."

    def seconds(size: int) -> float:
        """The fastest of three reads: a pause of the machine slows one of them. Each text ends in
        its own letter, because a second read of the same text is answered from a cache."""
        reads = []
        for last in "bcd":
            para = (unit * (size // len(unit) + 1))[: size - 1] + last
            start = time.process_time()
            names_not_in(claim, para)
            limits.lost_limits(claim, para, ClaimType.COMMUNICATION, "")
            reads.append(time.process_time() - start)
        return min(reads)

    seconds(500)
    assert seconds(24_000) < 9 * seconds(6_000) + 0.3


def test_a_page_reads_the_log_once(tmp_path):
    conn, ex = _case(tmp_path, [_claim("REYES called PETROV at 9:05 p.m.", "REYES called")], [])
    propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW)
    (c,) = conn.execute("SELECT paragraph_id, text, claim_type FROM claims").fetchall()
    log = left_out.Proposals(conn)
    want = left_out.why_alone(conn, *c)
    seen: list[str] = []
    conn.set_trace_callback(seen.append)
    assert all(left_out.why_alone(conn, *c, log=log) == want for _ in range(5))
    conn.set_trace_callback(None)
    assert not [q for q in seen if "audit_log" in q]


def test_a_date_repeated_from_a_quotation_does_not_drop_the_claim():
    para = 'At 3:40 p.m. ROSS wrote VANN, "I will be there May 9, 2026."'
    words = "On May 4, 2026, at 3:10 p.m., VANN texted ROSS."
    sent = [Place("date", "para:gd1:1", "paragraph 1", ((0, len(words)),), words, "May 4, 2026")]
    told = "ROSS told VANN at 3:40 p.m. on May 4, 2026, that he would be there May 9, 2026."
    assert stray_days(told, para, sent) == []
    assert stray_days(told.replace("May 9", "May 8"), para, sent)


FIVE = "On May 4, 2026, at 9:05 p.m., REYES called DIAZ for five minutes"
NEXT = "On May 5, 2026, REYES texted DIAZ."


@pytest.mark.parametrize(
    ("first", "label", "second", "sent"),
    [
        (FIVE, "2", NEXT, True),
        (FIVE + " (Exhibit 3)", "2", NEXT, True),
        # something may be missing
        (FIVE, "3", NEXT, False),
        (FIVE + " and", "2", NEXT, False),
        (FIVE + " in the", "2", NEXT, False),
        (FIVE + ",", "2", NEXT, False),
        (FIVE + ' and said "stay', "2", NEXT, False),
        (FIVE, "2", "and texted DIAZ.", False),
    ],
)
def test_a_paragraph_that_lacks_only_its_full_stop_is_sent(tmp_path, first, label, second, sent):
    conn = _db(tmp_path)
    for i, (n, t) in enumerate((("1", first), (label, second)), start=1):
        conn.execute(
            "UPDATE govdoc_paragraphs SET label = ?, text = ?, char_end = ? WHERE para_no = ?",
            (n, t, len(t), i),
        )
    conn.commit()
    ex = extract.create(conn, model=FakeModel(respond=lambda _p: '{"claims": []}'), reuse=False)
    cut = propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW).cut
    assert ("para:gd1:1" not in {c.paragraph_id for c in cut}) == sent


class _Api(FakeCloud):
    """Answers with nothing found, but stops at the claims calls numbered in `down`."""

    def __init__(self, *down: int) -> None:
        super().__init__([])
        self.down, self.asked = down, 0

    def generate_json(self, prompt, schema, params=None):  # noqa: ANN001, ANN201
        key = schema["required"][0]
        self.asked += key == "claims"
        stop = key == "claims" and self.asked in self.down
        self.replies = [DOWN if stop else json.dumps({key: []})]
        return super().generate_json(prompt, schema, params)


def test_each_paid_answer_is_stored_as_it_comes(tmp_path):
    """One call for every paragraph: a stop at the last one lost the answers paid before it."""
    conn = _db(tmp_path)
    api = _Api(2)
    with pytest.raises(CloudPaused):
        propose_claims(conn, extract.create(conn, cloud_model=api), load_paragraphs(conn))
    count = (
        "SELECT COUNT(*) FROM model_calls c JOIN model_runs r ON r.id = c.model_run_id"
        " WHERE r.purpose = 'claims' AND c.outcome = 'ok'"
    )
    assert conn.execute(count).fetchone() == (1,)
    again = _Api()
    propose_claims(conn, extract.create(conn, cloud_model=again), load_paragraphs(conn))
    assert again.asked == 1  # only the paragraph that was not answered


def test_the_note_on_a_claims_type_is_true_after_an_edit(tmp_path):
    from core import pipeline

    text = "REYES called PETROV at 9:05 p.m. from the garage."
    conn, ex = _case(tmp_path, [_claim(text, "REYES called PETROV")], [])
    conn.execute(
        "UPDATE govdoc_paragraphs SET text = ? WHERE id = 'para:gd1:1'",
        (text + " Neither of them wrote again.",),
    )
    conn.commit()
    (c,) = propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW).claims
    moved = left_out.retyped(conn)[c.id]

    def note() -> str:
        now = next(x for x in pipeline.load_claims(conn) if x.id == c.id)
        return re.sub("<[^>]+>", "", setup_claims._type_note(now, moved, ""))

    assert "It says \u201cfrom the garage\u201d" in note()
    edited = "REYES called PETROV at 9:05 p.m."
    actions.set_claim_status(conn, c.id, ClaimStatus.EDITED, "expert:X", edited)
    assert "Before you reworded it, it said \u201cfrom the garage\u201d" in note()


@pytest.mark.parametrize(
    ("paragraph", "claim", "kept"),
    [
        ("wrote to the account @lena-\nost on Signal.", "wrote to @lena-ost on Signal.", True),
        # the page can't say whether the hyphen is the name's own, so the form without it is
        # another account
        ("wrote to the account @lena-\nost on Signal.", "wrote to @lenaost on Signal.", False),
        ("wrote to mary-\njones@mail.com.", "wrote to maryjones@mail.com.", False),
        ("sent DIAZ the file chat-\nlog.db.", "sent DIAZ the file chatlog.db.", False),
        ("sent DIAZ a counter-\nfeit bill.", "sent DIAZ a counterfeit bill.", True),
    ],
)
def test_an_account_parted_at_a_line_end_keeps_its_hyphen(paragraph, claim, kept):
    assert (not extract.anchors_not_in(AT + claim, AT + paragraph)) is kept


def test_a_bare_account_name_parted_at_a_line_end_is_marked_without_its_hyphen():
    para = AT + "wrote to the account lena-\nost, a friend."
    assert names_not_in(AT + "wrote to the account lena-ost, a friend.", para) == []
    assert names_not_in(AT + "wrote to the account lenaost, a friend.", para) == ["lenaost"]


@pytest.mark.parametrize(
    "text",
    [
        "The call connected the phone to 555-0142 for 45 seconds.",
        "555-0142 forwarded the phone a photo.",
        "REYES rejected the phone's call from DIAZ.",
    ],
)
def test_a_record_that_reaches_the_phone_is_no_act_done_to_it(text):
    assert rests_outside(text, ClaimType.COMMUNICATION) is None


def test_an_apostrophe_that_never_closes_is_read_fast():
    para = "REYES called DIAZ in the '90s" + " and they talked about work" * 700
    start = time.perf_counter()
    limits._spoken(para)
    assert time.perf_counter() - start < 2


def test_a_stopped_proposal_does_not_hide_what_has_no_claim(tmp_path):
    """Its paid answers are stored, its claims are not."""
    conn = _db(tmp_path)
    paras = load_paragraphs(conn)
    none = extract.create(conn, model=FakeModel(respond=lambda _: '{"claims": []}'), reuse=False)
    propose_claims(conn, none, paras, lambda: NOW)
    before = left_out.left_out(conn).unclaimed
    assert len(before) == len(paras)
    n = []

    def respond(_prompt: str) -> str:
        n.append(1)
        if len(n) == len(paras):
            raise CloudPaused("down")
        return json.dumps({"claims": [_claim(paras[len(n) - 1].text, paras[len(n) - 1].text[:30])]})

    ex = extract.create(conn, model=FakeModel(respond=respond), reuse=False)
    with pytest.raises(CloudPaused):
        propose_claims(conn, ex, paras, lambda: NOW)
    assert left_out.left_out(conn).unclaimed == before


def _sent(words: str, day: str) -> Place:
    return Place("date", "para:gd1:1", "paragraph 1", ((0, len(words)),), words, day)


def test_only_the_day_comes_from_a_sentence_sent_for_its_day(monkeypatch, tmp_path):
    """Review of #385: the rest of that sentence is another record's."""
    words = "On March 5, 2026, Det. Smith read Phone B (@smith_ops) and 14 WhatsApp messages."
    para = "At 9:14 p.m., ROSS texted VANCE."
    monkeypatch.setattr(left_out, "places_sent", lambda *_a, **_k: (_sent(words, "March 5, 2026"),))
    monkeypatch.setattr(left_out, "whole_text", lambda *_a: para)
    text = (
        "On March 5, 2026, at 9:14 p.m., ROSS sent 14 WhatsApp messages to @smith_ops on Phone B."
    )
    conn = _db(tmp_path)
    names = left_out.unwritten_names(conn, "para:gd1:2", text)
    assert {"14", "WhatsApp", "@smith_ops", "Phone B"} <= set(names)
    right = "On March 5, 2026, at 9:14 p.m., ROSS texted VANCE."
    assert left_out.unwritten_names(conn, "para:gd1:2", right) == []


def test_a_day_that_also_stands_in_the_message_is_still_taken_from_the_earlier_paragraph():
    sent = _sent("On March 5, 2026, ROSS met VANCE.", "March 5, 2026")
    para = 'At 9:14 p.m., ROSS texted VANCE: "See you March 5, 2026."'
    assert extract.takes_from("On March 5, 2026, at 9:14 p.m., " + para[14:], para, [sent]) == (
        sent,
    )
    assert extract.takes_from(para, para, [sent]) == ()


@pytest.mark.parametrize(
    ("paragraph", "claim", "marked"),
    [
        ("On March 5, ROSS texted SMITH from the phone he bought in 2020.", "March 5, 2020", True),
        ("On March 5, ROSS wrote SMITH of the arrest of May 1, 2019.", "March 5, 2019", True),
        ("On March 5, 2026, ROSS texted SMITH, and on March 5 he called.", "March 5, 2026", False),
        ("From March 5 through March 9, 2026, ROSS texted SMITH.", "March 5, 2026", False),
        ("In March 2026 ROSS texted SMITH. On March 5 he called.", "March 5, 2026", True),
        ("On March 5, 2026, ROSS texted SMITH.", "March 5", False),
        (
            "Between on or about March 5 and on or about April 9, 2026, ROSS texted SMITH.",
            "March 5, 2026",
            False,
        ),
        ("ROSS texted SMITH March 5\u2014April 9, 2026.", "March 5, 2026", False),
        ("ROSS texted SMITH on March 5 and again on March 6, 2026.", "March 5, 2026", False),
        ("From March 5, 2026, through April 9, ROSS texted SMITH.", "April 9, 2026", False),
        ("On March 5 at 2130 hours, ROSS texted SMITH.", "March 5, 2130 hours", False),
        (
            "Monday, March 2, through Friday, March 6, 2026, ROSS texted SMITH.",
            "March 2, 2026",
            False,
        ),
        ("On March 5, 2015-2030 hours, ROSS texted SMITH.", "March 5, 2015", True),
        ("On March 5 continuing through April 7, 2026, ROSS texted SMITH.", "March 5, 2026", False),
        ("On March 5 up to and including April 7, 2026, ROSS wrote SMITH.", "March 5, 2026", False),
        ("On March 5,2026, ROSS texted SMITH.", "March 5, 2026", False),
        ("From December 30 through January 2, 2026, he called.", "December 30, 2026", True),
        ("From December 30, 2025 through January 2, he called.", "January 2, 2025", True),
        ("On March 5, April 6 and May 7, 2026, ROSS texted SMITH.", "March 5, 2026", False),
    ],
)
def test_a_year_the_document_does_not_give_the_day_is_marked(paragraph, claim, marked):
    assert bool(names_not_in(f"On {claim}, ROSS texted SMITH.", paragraph)) is marked


def test_a_number_before_may_is_no_date():
    para = "Item 2 may have called ROSS. Calls 3 and 4 may have been missed."
    assert names_not_in("On May 2, ROSS was called.", para)
    assert not list(written._days(para))
    assert names_not_in("On March 45, 2026, ROSS was called.", "On March 5, 2026, he sent 45.")
    assert [d[2] for d in written._days("On 2 May 2026 and 3 MAY 2026")] == [2, 3]


@pytest.mark.parametrize("hour", ["2400", "2430", "2959"])
def test_an_hour_no_clock_shows_is_not_read(hour):
    assert places._clocks(f"At {hour} hours ROSS called VANN.") is None


def test_a_row_holds_a_time_only_whole():
    table = "Row  Time\nA  11:14 p.m.\nB  1:14 p.m."
    said = "Row 1 shows a call at 1:14 p.m."
    assert written.without_row_numbers(said, table) == said


BROKEN = "wrote to lena-\nost, an account on Signal, and to DIAZ."


@pytest.mark.parametrize(
    ("paragraph", "claim", "marked"),
    [
        (BROKEN, "wrote to lenaost.", ["lenaost"]),
        (BROKEN, "wrote to lena-ost.", ["lena-ost"]),
        (BROKEN, 'wrote to the handle "lenaost".', ["lenaost"]),
        (BROKEN, "wrote to the account ost.", ["ost"]),
        (BROKEN, "wrote to DIAZ.", []),
        ("wrote to @lena-\nost.", "wrote to @lena.", ["@lena"]),
        ("wrote to an account whose name was lena-\nost.", "wrote to lenaost.", ["lenaost"]),
        ("saw the profile lena-\nost.", "saw the profile lenaost.", ["lenaost"]),
        ("saw the page lena-\nost.", "saw the page lena-ost.", ["lena-ost"]),
        ("wrote to lena-\nost on Signal.", "wrote to lenaost on Signal.", ["lenaost"]),
        # the part is a person's name here, and no account's
        ("told Lena of the account lena-\nost.", "told Lena.", []),
        ("told Lena of the account Lena-\nost.", "wrote to the account Lena.", ["Lena"]),
        ("sent DIAZ a counter-\nfeit bill.", "sent DIAZ a counterfeit bill.", []),
        ("called DIAZ, a co-\nconspirator.", "called DIAZ, a co-conspirator.", []),
        ("called 555-\n0142.", "called 555-0142.", []),
        ("saw lena-\nost's account.", "saw lenaost's account.", ["lenaost"]),
        ("saw @lena-\nost's account.", "wrote to @lena-ost.", ["@lena-ost"]),
        ("wrote to lena-\nost\u2014an account.", "wrote to lenaost.", ["lenaost"]),
        ("wrote to lena-\nost/ros2 on Signal.", "wrote to lenaost.", ["lenaost"]),
        ("used Mar-\nVell's phone.", "used MarVell's phone.", ["MarVell"]),
        ("wrote to Signal/lena-\nost.", "wrote to lenaost.", ["lenaost"]),
        ("wrote to the user lena-\nost[3].", "wrote to lenaost.", ["lenaost"]),
        ("wrote to the user lena-\nost.\u00b3", "wrote to lenaost.", ["lenaost"]),
        ("wrote to the user lena-\nost-\nops.", "wrote to lenaostops.", ["lenaostops"]),
        ("wrote to the user lena-\u200b\nost.", "wrote to lenaost.", ["lenaost"]),
        ("wrote to lena-\nost via Signal.", "wrote to lenaost via Signal.", ["lenaost"]),
        ("sent a WhatsApp message to lena-\nost.", "wrote to lenaost.", ["lenaost"]),
        ("wrote to lena-\nost through an encrypted service.", "wrote to lenaost.", ["lenaost"]),
        ("wrote to lena-\nost--an account.", "wrote to lenaost.", ["lenaost"]),
        ("wrote to lena-\nost.He called.", "wrote to lenaost.", ["lenaost"]),
        ("wrote to lena-\nost.3 He called.", "wrote to lena-ost.", ["lena-ost"]),
        ("MET MARKO-\nVICH'S BROTHER.", "met MARKOVICH.", ["MARKOVICH"]),
        ("saw the account lena-\nost. He met lena.", "saw the profile lena.", ["lena"]),
        ("saw the account lena-\nost. He met lena.", "saw lena's account.", ["lena"]),
        ("saw the account lena-\nost. He met lena.", "met lena.", []),
        ("sent infor-\nmation on Signal.", "sent information on Signal.", ["information"]),
        ("messaged dark-\nking again.", "messaged darkking again.", ["darkking"]),
        ("messaged big-\nred again.", "messaged bigred again.", ["bigred"]),
        ("met DIAZ, who was sha-\nking.", "met DIAZ, who was shaking.", ["shaking"]),
        ("was work-\ning with DIAZ.", "was working with DIAZ.", []),
        ("messaged trap-\nking on Venmo.", "messaged trapking on Venmo.", ["trapking"]),
        ("messaged conrad-\nbell on X.", "messaged conradbell.", ["conradbell"]),
        ("messaged dark-\nking via Google Voice.", "messaged dark.", ["dark"]),
        ("saw the lena-\nost-registered phone.", "saw lenaost's phone.", ["lenaost"]),
        ("saw the phone, MARTI-\nNEZ-controlled.", "met MARTINEZ.", ["MARTINEZ"]),
        ("wrote to lena-\nost3 again.", "wrote to lena-ost again.", ["lena-ost"]),
        ("sent in-\nformation on Signal.", "met DIAZ in the park.", []),
        ("sent a text-\nmessage on Signal.", "sent a message on Signal.", []),
    ],
)
def test_a_word_broken_across_a_line_is_marked(paragraph, claim, marked):
    assert extract.broken_words(AT + claim, [AT + paragraph], frozenset) == marked


def test_a_broken_word_that_stands_whole_elsewhere_in_just_that_form_is_not_marked():
    para = AT + BROKEN
    for form, other in (("lena-ost", "lenaost"), ("lenaost", "lena-ost")):
        words = whole_words(f"DIAZ used the account {form}.\n{para}")
        assert extract.broken_words(AT + f"wrote to {form}.", [para], lambda w=words: w) == []
        assert extract.broken_words(AT + f"wrote to {other}.", [para], lambda w=words: w) == [other]


def test_a_claim_with_a_broken_word_waits_and_the_page_says_why(tmp_path):
    why = _proposed(tmp_path, AT + BROKEN, AT + "wrote to lena-ost.")
    assert why.broken == ("lena-ost",)
    said = re.sub("<[^>]+>", "", setup_claims._claim_marks(why))
    assert "The document breaks \u201clena-ost\u201d across a line" in said


def test_a_tables_numbered_title_is_no_row():
    table = "Table 1: Calls of March 5, 2026\nFrom  Time\nREYES  9:14 p.m.\nDIAZ  9:20 p.m."
    assert written.without_row_numbers("Row 1 shows a call at 9:14 p.m.", table).startswith("row ")
    said = "Row 2 shows a call at 9:14 p.m."
    assert written.without_row_numbers(said, table) == said


def test_a_page_of_claims_that_use_broken_words_is_drawn_fast(tmp_path):
    text = AT + "wrote to lena-\nost on Signal."
    conn, _ = _case(tmp_path, [_claim(AT + "wrote to lena-ost on Signal.", AT[:20])], [])
    pid = conn.execute("SELECT id FROM govdoc_paragraphs").fetchone()[0]
    filler = "The phone was read on that day and nothing else was seen in it. " * 40_000
    with conn:
        conn.execute("UPDATE govdoc_paragraphs SET text = ? WHERE id = ?", (text, pid))
        conn.execute(
            "INSERT INTO govdoc_paragraphs (id, govdoc_id, page, para_no, char_start, char_end,"
            " text) SELECT 'para:more', govdoc_id, 9, 9999, 0, ?, ? FROM govdoc_paragraphs"
            " WHERE id = ?",
            (len(filler), filler, pid),
        )
    log = left_out.Proposals(conn)
    start = time.perf_counter()
    for _ in range(200):
        assert left_out.why_alone(conn, pid, AT + "wrote to lena-ost.", "communication", log).broken
    assert time.perf_counter() - start < 10


def test_a_long_table_that_breaks_the_same_name_in_each_row_is_read_fast():
    table = "REYES  lena-\nost  9:14 p.m.\n" * 7_000
    start = time.perf_counter()
    assert not extract.broken_words(
        AT + "wrote to lena-ost.", [table], lambda: frozenset({"lena-ost"})
    )
    assert extract.broken_words(AT + "wrote to lenaost.", [table], frozenset) == ["lenaost"]
    calls = "REYES  out-\ngoing on Signal  9:14 p.m.\n" * 6_000
    said = AT + "made outgoing calls." + " It was outgoing." * 10
    assert not extract.broken_words(said, [calls], lambda: whole_words("outgoing " * 50_000))
    assert time.perf_counter() - start < 5


SENT = 'On March 3, 2026, ROSS wrote VANN: "I did not send the money."'
IF = 'On March 3, 2026, ROSS wrote VANN: "If you pay I will bring the car."'


@pytest.mark.parametrize(
    ("paragraph", "claim", "marks"),
    [
        (SENT, "ROSS wrote VANN on March 3, 2026 that he sent the money.", ["reworded", "lost"]),
        (SENT, "ROSS admitted to VANN on March 3, 2026 that he did.", ["reworded", "lost"]),
        (SENT, "ROSS wrote VANN on March 3, 2026 that he did not send the money.", ["reworded"]),
        (SENT, "ROSS wrote VANN on March 3, 2026 that he never sent the money.", ["reworded"]),
        (SENT, 'ROSS wrote VANN on March 3, 2026: "I did not send the money."', []),
        (SENT, "ROSS wrote VANN on March 3, 2026.", []),
        (SENT, "ROSS sent VANN a message on March 3, 2026.", []),
        (SENT, "ROSS replied to VANN on March 3, 2026.", []),
        (SENT, "ROSS paid VANN on March 3, 2026.", ["reworded", "lost"]),
        (SENT, "ROSS pays VANN on March 3, 2026.", ["reworded", "lost"]),
        (SENT, "ROSS made a payment to VANN on March 3, 2026.", ["reworded", "lost"]),
        (SENT, "The communication from ROSS to VANN occurred on March 3, 2026.", []),
        (SENT, "The recipient of ROSS's message of March 3, 2026 was VANN.", []),
        (
            'On March 3, 2026, ROSS wrote VANN: "I did not send the money and did not meet DIAZ."',
            "ROSS wrote VANN on March 3, 2026 that he did not send money and did not meet DIAZ.",
            ["reworded"],
        ),
        (
            SENT,
            "ROSS wrote VANN on March 3, 2026 that he did not send it and did not meet DIAZ.",
            ["reworded", "added"],
        ),
        (IF, "ROSS told VANN on March 3, 2026 that he would bring the car.", ["reworded", "lost"]),
        (
            'On March 3, 2026, ROSS wrote VANN: "I sent the money."',
            "ROSS wrote VANN on March 3, 2026 that he did not send the money.",
            ["reworded", "added"],
        ),
    ],
)
def test_a_message_told_in_the_claims_own_words_is_marked(paragraph, claim, marks):
    """Review of #396: the claim that he sent the money passed, and the true one was marked."""
    assert [x.kind for x in limits.lost_limits(claim, paragraph, "event")] == marks


@pytest.mark.parametrize(
    ("said", "lost"),
    [
        ("planned to send money to VANN", "planned to"),
        ("tried to send money to VANN", "tried to"),
        ("allegedly sent money to VANN", "allegedly"),
        ("would have sent money to VANN", "would"),
        ("sent money to VANN if DIAZ agreed", "if"),
        ("sent money to VANN unless DIAZ paid", "unless"),
        ("asked if VANN was home and sent money to VANN", None),
    ],
)
def test_a_lost_plan_or_condition_is_marked(said, lost):
    claim = "ROSS sent money to VANN on March 3, 2026."
    found = limits.lost_limits(claim, f"On March 3, 2026, ROSS {said}.", "event")
    assert [x.words for x in found] == ([lost] if lost else [])


def test_the_page_names_a_message_told_in_other_words(tmp_path):
    why = _proposed(tmp_path, SENT, "ROSS wrote VANN on March 3, 2026 that he did not send it.")
    assert "in its own words. Check that it says the same." in setup_claims._claim_marks(why)


def test_a_word_that_only_looks_like_a_condition_does_not_hide_a_lost_one():
    claim = "ROSS in any case sent money to VANN on March 3, 2026."
    found = limits.lost_limits(
        claim, "On March 3, 2026, ROSS sent money to VANN if DIAZ paid.", "event"
    )
    assert [x.words for x in found] == ["if"]


HANDED = """REYES and DIAZ exchanged 14 messages and phones on March 5, 2026.
REYES sent DIAZ 14 messages and phones on March 5, 2026.
REYES received phones from DIAZ on March 5, 2026.
REYES and DIAZ exchanged two phones on March 5, 2026.
REYES sent DIAZ a phone on March 5, 2026.
REYES sent to DIAZ two phones on March 5, 2026.
REYES sent messages to DIAZ and a phone on March 5, 2026.
REYES sent DIAZ a SIM card on March 5, 2026.
REYES changed phones on March 5, 2026.
14 messages and two phones were exchanged on March 5, 2026.
A phone was sent to DIAZ on March 5, 2026."""
BETWEEN_PHONES = """REYES and DIAZ exchanged 14 messages between their phones on March 5, 2026.
The two phones exchanged 14 messages on March 5, 2026.
REYES received a phone call from DIAZ on March 5, 2026.
Item 1 sent the second device two texts on March 5, 2026.
Item 1 received calls from two phones on March 5, 2026.
The phone was sent 14 messages on March 5, 2026.
Item 1 received 14 messages, and the other phone received nine on March 5, 2026."""


@pytest.mark.parametrize("kind", ["count", "communication"])
def test_a_phone_that_changed_hands_is_no_record(kind):
    """The phones went with the messages, and checks alone could settle the whole claim."""
    for claim in HANDED.splitlines():
        moved = rests_outside(claim, kind)
        assert moved is not None and moved[0] is ClaimType.EVENT, claim
    for claim in BETWEEN_PHONES.splitlines():
        assert rests_outside(claim, kind) is None, claim


@pytest.mark.parametrize(
    ("claim", "paragraph", "kind", "lost"),
    [
        ("Item 1 shows 14 calls to DIAZ.", "Item 1 shows 14 calls to DIAZ on March 5, 2026.",
         "count", ["March 5, 2026"]),
        ("No calls to DIAZ appear on Item 1.",
         "No calls to DIAZ appear on Item 1 in March 2026.", "absence", ["March 2026"]),
        ("No calls to DIAZ appear on Item 1.",
         "That night, no calls to DIAZ appear on Item 1.", "absence", ["That night"]),
        ("Item 1 shows 14 calls to DIAZ in March 2026.",
         "Item 1 shows 14 calls to DIAZ on March 5, 2026.", "count", []),
        ("Item 1 shows 14 calls to DIAZ.", "Item 1 shows 14 calls to DIAZ.", "count", []),
    ],
)  # fmt: skip
def test_a_count_or_an_absence_that_lost_its_day_is_marked(claim, paragraph, kind, lost):
    """ "Accept all" took it, and the audit tested it against every day on the phone."""
    assert [x.words for x in limits.lost_limits(claim, paragraph, kind)] == lost


def test_a_condition_that_opens_the_sentence_is_marked_too():
    claim = "REYES called DIAZ at 9:05 p.m. on March 5, 2026."
    for lead in ("If", "Unless"):
        said = f"{lead} {claim[:-1]}, the log is wrong."
        assert [x.words for x in limits.lost_limits(claim, said, "communication")] == [lead]
    assert not limits.lost_limits(claim, f"In Case No. 26-cr-1, {claim}", "communication")


def test_a_range_of_hours_is_no_date():
    assert guard.names_no_record("REYES called DIAZ between 2130-2245 hours.", "communication")
    assert guard.names_no_record("REYES called DIAZ from 2130-2245.", "communication")
    assert not guard.names_no_record("REYES called DIAZ at 21:30 on 2026-03-05.", "communication")


@pytest.mark.parametrize(
    ("source", "claim"),
    [
        ("Item 1 shows 14 calls to DIAZ on that date.", "Item 1 shows 14 calls to DIAZ."),
        ("Item 1 shows 14 calls to DIAZ that same day.", "Item 1 shows 14 calls to DIAZ."),
        ("Item 1 shows 14 calls to DIAZ on 3/5.", "Item 1 shows 14 calls to DIAZ."),
        ("Item 1 shows 14 calls to DIAZ during 2026.", "Item 1 shows 14 calls to DIAZ."),
        ("Item 1 shows 14 calls to DIAZ over the weekend.", "Item 1 shows 14 calls to DIAZ."),
        ("Item 1 shows 14 calls to DIAZ in March.", "Item 1 shows 14 calls to DIAZ."),
        ("On March 5, 2026, REYES made 14 calls to DIAZ after 9 p.m.",
         "REYES made 14 calls to DIAZ after 9 p.m."),
        ("Item 1 shows 14 calls to DIAZ on March 5 and March 7, 2026.",
         "Item 1 shows 14 calls to DIAZ on March 5, 2026."),
        ("Item 1 shows 14 calls to DIAZ on March 5, 6 and 7, 2026.",
         "Item 1 shows 14 calls to DIAZ on March 5, 2026."),
        ("Item 1 shows 14 calls to DIAZ on March 5th and 7th, 2026.",
         "Item 1 shows 14 calls to DIAZ on March 5, 2026."),
        ("Item 1 shows 14 calls to DIAZ on March 5, 2026 and on March 7, 2026.",
         "Item 1 shows 14 calls to DIAZ on March 7, 2026."),
        ("Item 1 shows 14 calls to DIAZ on Friday and Saturday.",
         "Item 1 shows 14 calls to DIAZ on Friday."),
        ("Item 1 shows 14 calls to DIAZ in March and April.",
         "Item 1 shows 14 calls to DIAZ in March."),
        ("Item 1 shows 14 calls to DIAZ over three days in March 2026.",
         "Item 1 shows 14 calls to DIAZ over three days."),
        ("REYES made 14 calls to DIAZ on March 5, 2026, and agents arrested him.",
         "REYES made 14 calls to DIAZ."),
        ("On March 5, 2026, the day he was arrested, REYES made 14 calls to DIAZ.",
         "REYES made 14 calls to DIAZ."),
        ("I examined the phone for March 5, 2026 and found 14 calls to DIAZ.",
         "The phone has 14 calls to DIAZ."),
        ("Item 1 shows 14 calls to DIAZ on March 5 and April 5, 2026.",
         "Item 1 shows 14 calls to DIAZ on April 5, 2026."),
        ("Item 1 shows 14 calls to DIAZ in March 2025 and March 2026.",
         "Item 1 shows 14 calls to DIAZ in March 2026."),
        ("Item 1 shows 14 calls to DIAZ on 5 March and 7 March 2026.",
         "Item 1 shows 14 calls to DIAZ on 5 March 2026."),
        ("Item 1 shows 14 calls to DIAZ on March 5, 2026 as well as March 7, 2026.",
         "Item 1 shows 14 calls to DIAZ on March 5, 2026."),
        ("Item 1 shows 14 calls to DIAZ the day before.", "Item 1 shows 14 calls to DIAZ."),
        ("Item 1 shows 14 calls to DIAZ a week later.", "Item 1 shows 14 calls to DIAZ."),
        ("Item 1 shows 14 calls to DIAZ on March 5, 2026.",
         "Item 1 shows 14 calls to DIAZ during the period."),
        ("In early March REYES made 14 calls to DIAZ.", "REYES made 14 calls to DIAZ."),
        ("In late April REYES made 14 calls to DIAZ.", "REYES made 14 calls to DIAZ."),
        ("Between March and May REYES made 14 calls to DIAZ.", "REYES made 14 calls to DIAZ."),
        ("Last March REYES made 14 calls to DIAZ.", "REYES made 14 calls to DIAZ."),
    ],
)  # fmt: skip
def test_a_count_that_lost_its_day_is_marked(source, claim) -> None:
    assert _marks(source, claim, "count")
    none = source.replace("14 calls", "no calls"), claim.replace("14 calls", "no calls")
    assert _marks(*none, "absence")
    assert not _marks(source, source, "count")


@pytest.mark.parametrize(
    ("source", "claim"),
    [
        ("Item 1, seized on March 5, 2026, contains 14 calls to DIAZ.",
         "Item 1 contains 14 calls to DIAZ."),
        ("On March 5, 2026, I reviewed Item 1, which contains 14 calls to DIAZ.",
         "Item 1 contains 14 calls to DIAZ."),
        ("Item 1 contains 14 calls to April JONES.", "Item 1 contains 14 calls to JONES."),
        ("Item 1 contains 14 calls between DIAZ and April JONES.",
         "Item 1 contains 14 calls between DIAZ and JONES."),
        ("On March 5, 2026, pursuant to a search warrant, I reviewed Item 1, which contains 14"
         " calls to DIAZ.", "Item 1 contains 14 calls to DIAZ."),
        ("I reviewed Item 1 on March 5, 2026 and found 14 calls to DIAZ.",
         "Item 1 contains 14 calls to DIAZ."),
        ("On March 5, 2026, Detective DOE examined Item 1, which contains 14 calls to DIAZ.",
         "Item 1 contains 14 calls to DIAZ."),
        ("Item 1 shows 14 calls to DIAZ on 3/5 and 3/7.",
         "Item 1 shows 14 calls to DIAZ on March 5 and March 7."),
        ("Item 1 shows 14 calls on March 5, 2026 and nine texts on March 7, 2026.",
         "Item 1 shows nine texts on March 7, 2026."),
        ("Item 1 contains 14 calls that may be to DIAZ on March 5, 2026.",
         "Item 1 contains 14 calls that may be to DIAZ on March 5, 2026."),
    ],
)  # fmt: skip
def test_the_day_a_phone_was_seized_or_read_is_not_the_day_of_its_calls(source, claim) -> None:
    assert _marks(source, claim, "count") == []


def test_the_day_of_the_calls_reviewed_is_kept() -> None:
    source = "I reviewed 14 calls to DIAZ on March 5, 2026."
    assert _marks(source, "Item 1 shows 14 calls to DIAZ.", "count") == ["March 5, 2026"]


@pytest.mark.parametrize(
    ("message", "claim"),
    [
        ("I was not there", "ROSS was there"),
        ("I never had it", "ROSS had it"),
        ("I did not do it", "ROSS did it"),
        ("Never send it", "ROSS requested it from VANN on March 3, 2026"),
    ],
)
def test_the_opposite_of_a_quoted_message_is_marked(message, claim) -> None:
    source = f'On March 3, 2026, ROSS texted VANN, "{message}."'
    marks = {x.kind for x in limits.lost_limits(f"{claim}.", source, ClaimType.EVENT, source)}
    assert "reworded" in marks


@pytest.mark.parametrize(
    "claim",
    [
        "The first message from ROSS to VANN was on March 3, 2026.",
        "ROSS authored a message to VANN on March 3, 2026.",
        "ROSS texted VANN on March 3, 2026.",
        "VANN heard from ROSS on March 3, 2026.",
    ],
)
def test_a_claim_that_only_a_message_was_sent_tells_nothing_of_it(claim) -> None:
    source = 'On March 3, 2026, ROSS texted VANN for the first time, "Never send it."'
    assert _marks(source, claim, "communication", source) == []


@pytest.mark.parametrize(
    ("opening", "marked"),
    [
        ("IF", True), ("UNLESS", True), ("Assuming", True), ("Assuming that", True), ("Had", True),
        ("In case", True), ("In case file 12,", False), ("In Case No. 12,", False),
    ],
)  # fmt: skip
def test_a_condition_that_opens_a_sentence(opening, marked) -> None:
    source = f"{opening} REYES called DIAZ on March 5, 2026, the meeting took place."
    assert bool(_marks(source, "REYES called DIAZ on March 5, 2026.")) is marked


@pytest.mark.parametrize(
    "act",
    [
        "REYES and DIAZ exchanged 14 messages and iPhones",
        "REYES sent DIAZ an iPhone",
        "REYES sent DIAZ the SUBJECT PHONE",
        "REYES and DIAZ exchanged 14 messages and the phones",
        "REYES and DIAZ exchanged 14 messages and the SIM card",
        "REYES sent messages to DIAZ and a second phone",
        "REYES sent messages to DIAZ and four phones",
        "REYES and DIAZ exchanged phones twice",
        "There was an exchange of phones between REYES and DIAZ",
        "Phones and 14 messages were exchanged by REYES and DIAZ",
        "REYES called DIAZ twice, and the phone had been returned to him",
        "The SUBJECT PHONE was later returned to REYES",
        "The phones were exchanged after two calls",
        "REYES sent DIAZ a phone after the call",
        "REYES sent one of his phones to DIAZ",
        "REYES sent 14 messages to DIAZ and the phone to PETROV",
        "REYES called DIAZ from the phone he received from PETROV",
        "REYES sent to DIAZ the phone",
        "REYES received a call from DIAZ, and the phone was returned to DIAZ",
        "14 messages were exchanged between REYES and DIAZ, and two phones were exchanged",
        "After two calls from DIAZ, the phone was returned to him",
        "REYES called DIAZ 14 times on the phone sent to him by PETROV",
        "REYES texted DIAZ nine times using a phone received from PETROV",
        "REYES sent 14 messages from Item 1, and Item 1 was returned to DIAZ",
    ],
)
def test_a_phone_that_changed_hands_however_it_is_said(act) -> None:
    assert rests_outside(f"{act} on March 5, 2026.", ClaimType.COUNT)


@pytest.mark.parametrize(
    "act",
    [
        "REYES sent DIAZ a message and then called his phone at 9:05 p.m.",
        "REYES texted DIAZ, received no reply and called DIAZ's phone",
        "Item 1 sent DIAZ a message and called two phones",
        "Item 1 received 14 messages from Item 2 and the SUBJECT PHONE",
        "Item 1 received 14 messages and the SUBJECT PHONE received nine",
        "Item 1 sent nine texts and the phone of DIAZ sent two",
        "Item 1 received a call from the phone and a text from the tablet",
        "14 messages were sent to the phone and received by the tablet",
        "The phone received a call and messages were exchanged",
        "The SUBJECT PHONE was sent two texts",
        "Item 1 was sent two texts",
        "Item 1 and Item 2 exchanged 14 messages",
        "Item 1 shows 14 messages on the phone sent to DIAZ",
        "Item 1 received 14 calls from DIAZ, and Item 2 received nine",
        "REYES sent DIAZ 14 texts from one of his phones",
        "Messages between Item 1 and the SUBJECT PHONE were exchanged",
    ],
)
def test_a_phone_that_a_message_went_to_did_not_change_hands(act) -> None:
    assert rests_outside(f"{act} on March 5, 2026.", ClaimType.COMMUNICATION) is None


@pytest.mark.parametrize(
    ("source", "claim"),
    [
        ("In March 2026, REYES sent an average of 45 messages a day to DIAZ.",
         "REYES sent 45 messages to DIAZ in March 2026."),
        ("In March 2026, REYES sent 45 messages per day to DIAZ.",
         "REYES sent 45 messages to DIAZ in March 2026."),
        ("In March 2026, REYES averaged 45 messages to DIAZ.",
         "REYES sent 45 messages to DIAZ in March 2026."),
        ("In March 2026, REYES sent DIAZ 45 messages, excluding deleted messages.",
         "REYES sent DIAZ 45 messages in March 2026."),
        ("In March 2026, REYES sent DIAZ 45 messages, not counting group chats.",
         "REYES sent DIAZ 45 messages in March 2026."),
        ("REYES sent DIAZ 14 messages on May 2-4, 2026.",
         "REYES sent DIAZ 14 messages on May 2, 2026."),
        ("REYES sent DIAZ 14 messages over the holiday weekend.", "REYES sent DIAZ 14 messages."),
    ],
)  # fmt: skip
def test_a_rate_an_exclusion_or_a_run_of_days_lost_from_a_count_is_marked(source, claim) -> None:
    assert _marks(source, claim, "count")
    assert not _marks(source, source, "count")


@pytest.mark.parametrize(
    ("source", "claim"),
    [
        ("On March 5, 2026, REYES sent DIAZ 45 messages in a day.",
         "On March 5, 2026, REYES sent DIAZ 45 messages."),
        ("On March 5, 2026, REYES sent DIAZ 45 messages, and each was read.",
         "On March 5, 2026, REYES sent DIAZ 45 messages."),
    ],
)  # fmt: skip
def test_a_count_that_is_no_rate_is_not_marked(source, claim) -> None:
    assert _marks(source, claim, "count") == []


@pytest.mark.parametrize(
    ("source", "marked"),
    [
        ("It is unclear whether REYES called DIAZ at 9:05 p.m. on March 5, 2026.", True),
        ("Agents are looking into whether REYES called DIAZ at 9:05 p.m. on March 5, 2026.", True),
        ("Presumably REYES called DIAZ at 9:05 p.m. on March 5, 2026.", True),
        ("REYES presumably called DIAZ at 9:05 p.m. on March 5, 2026.", True),
        ("REYES is believed to have called DIAZ at 9:05 p.m. on March 5, 2026.", True),
        ("REYES or LUNA called DIAZ at 9:05 p.m. on March 5, 2026.", True),
        ("REYES called DIAZ or LUNA at 9:05 p.m. on March 5, 2026.", True),
        ("REYES called DIAZ at 9:05 p.m. on March 5, 2026.", False),
    ],
)
def test_what_the_document_leaves_open_is_not_told_as_a_fact(source, marked) -> None:
    claim = "REYES called DIAZ at 9:05 p.m. on March 5, 2026."
    assert bool(_marks(source, claim)) is marked


def test_two_names_of_one_person_are_not_two_people() -> None:
    source = 'Item 1 was seized from PAVEL ORLOV ("ORLOV" or "SUBJECT-1"), also known as "PASHA".'
    assert _marks(source, 'PAVEL ORLOV is also known as "PASHA".', "event") == []


def test_a_denial_of_either_is_a_denial_of_each() -> None:
    source = "On March 5, 2026, REYES did not call DIAZ or LUNA."
    assert _marks(source, "On March 5, 2026, REYES did not call DIAZ.", "absence") == []


@pytest.mark.parametrize(
    ("source", "claim"),
    [
        ("On March 5, 2026, ROSS called VANN two or three times.",
         "On March 5, 2026, ROSS called VANN 3 times."),
        ("On March 5, 2026, ROSS called VANN 2 to 3 times.",
         "On March 5, 2026, ROSS called VANN two times."),
        ("On March 5, 2026, ROSS called VANN between 2 and 3 times.",
         "On March 5, 2026, ROSS called VANN 2 times."),
        ("On March 5, 2026, ROSS sent VANN no messages after 9:05 p.m.",
         "On March 5, 2026, ROSS sent VANN no messages."),
        ("Between March 1 and March 5, 2026, ROSS sent VANN 45 messages between 11 p.m. and 5 a.m.",
         "Between March 1 and March 5, 2026, ROSS sent VANN 45 messages."),
        ("On March 5, 2026, there were no Signal calls between ROSS and VANN.",
         "On March 5, 2026, there were no calls between ROSS and VANN."),
        ("On March 5, 2026, there were 45 calls between ROSS and VANN over Signal.",
         "On March 5, 2026, there were 45 calls between ROSS and VANN."),
        ("On March 5, 2026, there were 45 unanswered calls between ROSS and VANN.",
         "On March 5, 2026, there were 45 calls between ROSS and VANN."),
        ("On March 5, 2026, ROSS sent VANN 45 messages a night.",
         "On March 5, 2026, ROSS sent VANN 45 messages."),
        ("On March 5, 2026, ROSS sent VANN 45 messages an hour.",
         "On March 5, 2026, ROSS sent VANN 45 messages."),
        ("In 2026, ROSS sent VANN 45 messages a month.", "In 2026, ROSS sent VANN 45 messages."),
        ("On average, in March 2026 ROSS sent VANN 45 messages.",
         "In March 2026 ROSS sent VANN 45 messages."),
        ("Excluding group chats, in March 2026 ROSS sent VANN 45 messages.",
         "In March 2026 ROSS sent VANN 45 messages."),
    ],
)  # fmt: skip
def test_a_range_an_hour_an_app_or_a_rate_lost_from_a_set_is_marked(source, claim) -> None:
    kind = "absence" if " no " in claim else "count"
    assert _marks(source, claim, kind)
    assert not _marks(source, source, kind)


@pytest.mark.parametrize(
    ("source", "marked"),
    [
        ("On March 5, 2026, ROSS called VANN before 9:05 p.m.", True),
        ("On March 5, 2026, ROSS called VANN after 9:05 p.m.", True),
        ("On March 5, 2026, ROSS called VANN no later than 9:05 p.m.", True),
        ("On March 5, 2026, ROSS called VANN prior to 9:05 p.m.", True),
        ("On March 5, 2026, ROSS called VANN between 9:05 p.m. and 9:20 p.m.", True),
        ("On March 5, 2026, ROSS called VANN for 10 to 15 minutes at 9:05 p.m.", False),
        ("On March 5, 2026, either ROSS or LUNA called VANN at 9:05 p.m.", True),
        ("On March 5, 2026, ROSS called VANN at 9:05 p.m.", False),
        ("On March 5, 2026, ROSS called VANN at 9:05 p.m., a day later than planned.", False),
    ],
)
def test_a_time_given_only_as_a_limit_is_not_told_as_the_time(source, marked) -> None:
    assert bool(_marks(source, "On March 5, 2026, ROSS called VANN at 9:05 p.m.")) is marked


def test_a_length_given_as_a_range_is_not_told_as_one_end() -> None:
    source = "The call on March 5, 2026 lasted 10 to 15 minutes."
    assert _marks(source, "The call on March 5, 2026 lasted 15 minutes.") == ["10 to 15 minutes"]
    assert _marks(source, "The call on March 5, 2026 lasted 10 minutes.")[-1:] == [
        "10 to 15 minutes"
    ]
    assert _marks(source, "The call on March 5, 2026 lasted between 10 and 15 minutes.") == []


def test_a_rate_in_other_words_is_the_same_rate() -> None:
    a, b = ("ROSS sent VANN 45 messages per day.", "ROSS sent VANN 45 messages a day.")
    assert _marks(a, b, "count") == [] and _marks(b, a, "count") == []


NINE = "On March 5, 2026, at 9:20 p.m., ROSS called VANN."


@pytest.mark.parametrize(
    "own",
    [
        "At 11:50 p.m. ROSS called VANN again, and thirty minutes later VANN texted ROSS.",
        "At 11:50 p.m. ROSS called VANN again. 30 minutes later VANN texted ROSS.",
        "At 11:50 p.m. ROSS called VANN again, and later VANN texted ROSS.",
        "At 10:45 p.m. ROSS called VANN again. Eighty minutes after that call, VANN texted ROSS.",
        "At 10:45 p.m. ROSS called VANN again. Seventy-five minutes later VANN texted ROSS.",
        "At 10:45 p.m. ROSS called VANN again. One hundred minutes later VANN texted ROSS.",
        "At 10:45 p.m. ROSS called VANN again. Several dozen minutes later VANN texted ROSS.",
        "At 9:40 p.m. ROSS called VANN again, and three hours later VANN texted ROSS.",
    ],
)
def test_no_day_past_midnight_by_a_length_or_a_later(own) -> None:
    assert _kept(NINE, own, "March 5, 2026") is None


@pytest.mark.parametrize(
    "own",
    [
        "Five minutes later, at 9:25 p.m., ROSS called VANN again.",
        "At 9:40 p.m. ROSS called VANN again, and ten minutes later VANN texted ROSS.",
        "At 9:50 p.m. ROSS called VANN again.",
    ],
)
def test_a_length_told_in_the_paragraph_leaves_no_day(own) -> None:
    alone = "minutes" not in own
    for hour in ("9:", "3:"):
        source, text = NINE.replace("9:", hour), own.replace("9:", hour)
        assert (_kept(source, text, "March 5, 2026") is not None) == alone


def test_a_length_told_between_the_two_paragraphs_counts() -> None:
    own = "During that meeting, VANN texted ROSS."
    between = "Three hours after that call, VANN met ROSS at the lot."
    assert _kept(NINE, own, "March 5, 2026", between) is None


@pytest.mark.parametrize(
    ("source", "claim"),
    [
        ("There were 45 calls and 12 were missed.", "There were 45 calls."),
        (
            "ROSS called VANN 5 times on March 5, 2026, and calls lasted 12 minutes on average.",
            "ROSS called VANN 5 times on March 5, 2026.",
        ),
        (
            "On March 5, 2026, ROSS sent VANN 45 messages, and after 9:05 p.m. VANN called ROSS.",
            "On March 5, 2026, ROSS sent VANN 45 messages.",
        ),
        (
            "ROSS and VANN had 12 calls and exchanged 45 messages on Signal.",
            "ROSS and VANN had 12 calls.",
        ),
    ],
)
def test_a_limit_of_another_clause_is_not_the_counts(source, claim) -> None:
    assert _marks(source, claim, "count") == []


@pytest.mark.parametrize(
    ("source", "claim", "mark"),
    [
        ("There were 45 calls that were missed.", "There were 45 calls.", "missed"),
        ("On average, ROSS sent VANN 45 messages.", "ROSS sent VANN 45 messages.", "On average"),
        (
            "ROSS sent VANN 45 messages after 9:05 p.m.",
            "ROSS sent VANN 45 messages.",
            "after 9:05 p.m",
        ),
    ],
)
def test_a_limit_of_the_counts_own_clause_is_marked(source, claim, mark) -> None:
    assert mark in " ".join(_marks(source, claim, "count"))


@pytest.mark.parametrize("app", [("WA", "WhatsApp"), ("wa", "WhatsApp"), ("Tg", "Telegram")])
def test_an_apps_short_name_leaves_the_claim_to_the_examiner(tmp_path, app) -> None:
    short, name = app
    why = _proposed(
        tmp_path, AT + f"sent DIAZ a {short} message.", AT + f"sent DIAZ a {name} message."
    )
    assert why is not None and why.names == (name,)


@pytest.mark.parametrize(
    "after",
    [
        "Table 1. Calls\nRow  Date\n1  05/04/2026\n2  05/05/2026",
        "CONCLUSION",
        "B. The Second Phone",
        "Messages With Diaz",
        None,
    ],
)
def test_a_missing_full_stop_before_a_table_or_heading_withholds_nothing(tmp_path, after) -> None:
    conn = _db(tmp_path)
    conn.execute(
        "UPDATE govdoc_paragraphs SET label = '1', text = ?, char_end = ? WHERE para_no = 1",
        (FIVE, len(FIVE)),
    )
    if after is None:
        conn.execute("DELETE FROM govdoc_paragraphs WHERE para_no > 1")
    else:
        conn.execute(
            "UPDATE govdoc_paragraphs SET label = NULL, text = ?, char_end = ? WHERE para_no = 2",
            (after, len(after)),
        )
        conn.execute("DELETE FROM govdoc_paragraphs WHERE para_no > 2")
    conn.commit()
    ex = extract.create(conn, model=FakeModel(respond=lambda _p: '{"claims": []}'), reuse=False)
    assert not propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW).cut


def test_a_line_that_goes_on_with_the_sentence_is_no_title(tmp_path) -> None:
    conn = _db(tmp_path)
    for i, (n, t) in enumerate((("1", FIVE), (None, "Diaz and then left")), start=1):
        conn.execute(
            "UPDATE govdoc_paragraphs SET label = ?, text = ?, char_end = ? WHERE para_no = ?",
            (n, t, len(t), i),
        )
    conn.commit()
    ex = extract.create(conn, model=FakeModel(respond=lambda _p: '{"claims": []}'), reuse=False)
    cut = propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW).cut
    assert {c.paragraph_id for c in cut} == {"para:gd1:1", "para:gd1:2"}


@pytest.mark.parametrize("line", ["(212) 555-0142", "$4,500", "05/04/2026 9:05", "* * *"])
def test_a_line_without_letters_after_a_missing_full_stop_stops_nothing(tmp_path, line) -> None:
    conn = _db(tmp_path)
    for i, (n, t) in enumerate((("1", FIVE + " at the number"), (None, line)), start=1):
        conn.execute(
            "UPDATE govdoc_paragraphs SET label = ?, text = ?, char_end = ? WHERE para_no = ?",
            (n, t, len(t), i),
        )
    conn.commit()
    ex = extract.create(conn, model=FakeModel(respond=lambda _p: '{"claims": []}'), reuse=False)
    propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW)


def test_the_word_was_is_no_app(tmp_path) -> None:
    para = AT + "called DIAZ. The call was short. DIAZ was in Tacoma."
    assert _proposed(tmp_path, para, AT + "called DIAZ on WhatsApp.") is None
