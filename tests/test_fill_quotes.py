"""Claims that quote a message: which quote is the message, its words, and its meaning.

Synthetic case01 only (eval/synthetic), with a scripted fake model. The meaning of quoted
words is interpretation: code reads which words a claim quotes and finds them in the records,
and a meaning assumption stays for the expert to accept, whatever the checks find.
"""

import json
import sqlite3
from datetime import timedelta

import pytest

from core.audit.assumption_filler import (
    _MESSAGE_CUE_RE,
    LocalAssumptionFiller,
    _clock_time_of_another_act,
    _flat,
    _in_after_clause,
    _quote_span,
    _without_claims_comma,
)
from core.audit.assumptions import TemplateAssumptionBuilder, is_code_made
from core.audit.checks import run_checks
from core.audit.checks._common import sentence_aligned
from core.audit.rules import decide_verdict
from core.contracts import (
    AssumptionKind,
    CheckOutcome,
    Claim,
    ClaimStatus,
    ClaimType,
    Verdict,
)
from core.db import apply_schema, connect
from eval.synthetic.generate import generate
from tests.checks.helpers import NY, check, stipulate
from tests.fake_model import FakeModel

PETROV, REYES = "person:petrov", "person:reyes"
PARA = "para:quotes"
PROMPT = "{claim}{paragraph}{templates}{channels}"


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    out = tmp_path_factory.mktemp("case01")
    db = out / "case01.db"
    generate(out, db)
    c = sqlite3.connect(db)
    stipulate(c, PETROV, "Daniel Petrov", "dev:item1")
    stipulate(c, REYES, "Marcus Reyes", "dev:item2")
    yield c
    c.close()


def P(template_id: str, **kw) -> dict:  # noqa: N802
    base = dict(people=[], accounts=[], handles=[], phones=[], channels=[], quoted_text="",
                count=None, duration=None, window=None)  # fmt: skip
    return {"template_id": template_id, **base, **kw}


def W(as_written: str, start: str, end: str) -> dict:  # noqa: N802
    return {"as_written": as_written, "start": start, "end": end, "zone": "phone"}


def _claim(conn, text: str, claim_type: ClaimType) -> Claim:
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute(
        "INSERT OR REPLACE INTO govdoc_paragraphs (id, govdoc_id, page, para_no, label,"
        " char_start, char_end, text) VALUES (?, 'gd', 1, 1, '1', 0, ?, ?)",
        (PARA, len(text), text),
    )
    return Claim(id="X1", paragraph_id=PARA, text=text, claim_type=claim_type,
                 status=ClaimStatus.ACCEPTED)  # fmt: skip


def build(conn, text: str, claim_type: ClaimType, props: list[dict]):
    filler = LocalAssumptionFiller(
        FakeModel(json.dumps({"assumptions": props})), conn, template=PROMPT
    )
    c = _claim(conn, text, claim_type)
    return c, TemplateAssumptionBuilder(filler).build(c), filler


def verdict(conn, c: Claim, made):
    checks = [r for a in made for r in run_checks(a, conn)]
    return decide_verdict(c, made, [], checks, [], "run:test"), checks


def reasons(filler) -> str:
    return " | ".join(d.reason for d in filler.drops)


# --- which quote is the message


@pytest.mark.parametrize(
    "before",
    [
        "PETROV wrote to @northstar on Telegram ",
        "PETROV wrote to REYES on Telegram ",
        "PETROV wrote on Telegram to REYES ",
        "PETROV texted REYES by iMessage, ",
        "PETROV texted +1 (212) 555-0111 via SMS ",
        "PETROV told REYES via Telegram direct message ",
        "PETROV wrote to the TARGET PHONE ",
    ],
)
def test_a_verb_with_its_recipient_and_app_leads_a_message(before):
    assert _MESSAGE_CUE_RE.search(before)


@pytest.mark.parametrize(
    "before",
    [
        "the contact saved as ",  # a saved name
        "the Telegram user ",  # a party's name
        "PETROV wrote about ",  # the words are a topic, not the message
        "PETROV saved REYES on Telegram as ",
        "PETROV wrote in Russian to the contact saved as ",
    ],
)
def test_other_lead_ins_lead_no_message(before):
    assert not _MESSAGE_CUE_RE.search(before)


def test_a_quote_after_the_recipient_and_app_gets_its_meaning(conn):
    # The claim quotes one message after "wrote to X on App"; the model tested who sent it and
    # when. Code adds the meaning of that one message, which only the expert can accept.
    quote = "need 2 more by friday"
    text = f'On March 12, 2026, PETROV wrote to @northstar on Telegram "{quote}".'
    window = W("On March 12, 2026", "2026-03-12T00:00", "2026-03-13T00:00")
    props = [P("sender", people=["PETROV"], channels=["Telegram"], quoted_text=quote),
             P("record_time", people=["PETROV"], channels=["Telegram"], quoted_text=quote,
               window=window)]  # fmt: skip
    c, made, filler = build(conn, text, ClaimType.CONTENT_MEANING, props)
    assert {a.template_id for a in made} == {"sender", "record_time", "meaning"}, reasons(filler)
    (meaning,) = [a for a in made if a.template_id == "meaning"]
    assert meaning.params.quoted_text == quote and meaning.is_core and is_code_made(meaning.text)
    # Sender and time pass on the records; the meaning has no check and nobody accepted it.
    decision, checks = verdict(conn, c, made)
    assert {r.outcome for r in checks} == {CheckOutcome.PASS}
    assert decision.verdict is Verdict.UNPROVEN
    assert any("mean what the claim says" in r for r in decision.reasons)


def test_a_curly_quote_with_the_claims_comma_inside_is_the_message(conn):
    filler = LocalAssumptionFiller(FakeModel("{}"), conn, template=PROMPT)
    c = _claim(
        conn,
        "At 2:31 a.m. on March 5, 2026, PETROV texted REYES “its done,” which shows the job"
        " was finished.",
        ClaimType.CONTENT_MEANING,
    )
    assert filler.the_quote(c, []) == "its done"


def test_a_quote_nested_in_the_message_stays_part_of_it(conn):
    filler = LocalAssumptionFiller(FakeModel("{}"), conn, template=PROMPT)
    c = _claim(conn, "PETROV texted REYES \"he said 'its done'\".", ClaimType.CONTENT_MEANING)
    assert filler.the_quote(c, []) == "he said 'its done'"


# --- the claim's comma is not the message's


@pytest.mark.parametrize(
    ("words", "text", "want"),
    [
        # American usage: the claim's comma sits inside its closing mark.
        ("ready when needed,", 'His text "ready when needed," shows it.', "ready when needed"),
        ("ready when needed,", "His text “ready when needed,” shows it.", "ready when needed"),
        # A comma inside the message is the message's.
        ("got the money,", 'He wrote "got the money, come get it".', "got the money,"),
        # Only a comma, and only one: other marks stay as written.
        ("ready.", 'He wrote "ready."', "ready."),
        ("wait,,", 'He wrote "wait,,"', "wait,,"),
    ],
)
def test_without_claims_comma(words, text, want):
    assert _without_claims_comma(words, text) == want


@pytest.mark.usefixtures("rows_alone")
@pytest.mark.usefixtures("any_date_or_length")
def test_a_model_quote_with_the_claims_comma_finds_the_message(conn):
    # The record reads "its done"; the claim writes "its done," and the model copied the
    # comma. Without it the checks find the message; with it they found nothing.
    text = (
        'At 2:31 a.m. on March 5, 2026, PETROV texted REYES "its done," which shows the job'
        " was finished."
    )
    window = W("At 2:31 a.m. on March 5, 2026", "2026-03-04T21:00", "2026-03-04T22:00")
    props = [P("sender", people=["PETROV"], quoted_text="its done,"),
             P("record_time", people=["PETROV"], quoted_text="its done,", window=window),
             P("meaning", quoted_text="its done,")]  # fmt: skip
    c, made, filler = build(conn, text, ClaimType.CONTENT_MEANING, props)
    assert {a.params.quoted_text for a in made} == {"its done"}, reasons(filler)
    (sender,) = [a for a in made if a.template_id == "sender"]
    (r,) = run_checks(sender, conn)
    assert r.outcome is CheckOutcome.PASS and "msg:item1:Chats!1011" in r.record_ids


# --- a claim that characterizes a message keeps an uncovered meaning


@pytest.mark.parametrize(
    "verb",
    ["complained to REYES by text", "threatened REYES by text", "admitted to REYES by text"],
)
@pytest.mark.usefixtures("any_date_or_length")
def test_a_characterized_quote_stays_for_the_expert(conn, verb):
    quote = "dont text me about it, use telegram"
    text = f'On March 19, 2026, PETROV {verb}: "{quote}", referring to the search.'
    window = W("On March 19, 2026", "2026-03-19T00:00", "2026-03-20T00:00")
    props = [P("sender", people=["PETROV"], quoted_text=quote),
             P("record_time", people=["PETROV"], quoted_text=quote, window=window)]  # fmt: skip
    c, made, filler = build(conn, text, ClaimType.CONTENT_MEANING, props)
    meaning = [a for a in made if a.template_id == "meaning"]
    assert len(meaning) == 1 and meaning[0].kind is AssumptionKind.MEANING, reasons(filler)
    assert meaning[0].is_core and not run_checks(meaning[0], conn)  # no check covers meaning
    decision, checks = verdict(conn, c, made)
    assert all(r.outcome is CheckOutcome.PASS for r in checks)
    assert decision.verdict is Verdict.UNPROVEN


@pytest.mark.usefixtures("any_date_or_length")
def test_a_fragment_that_reverses_the_message_stays_unproven(conn):
    # The record reads "dont text me about it, use telegram"; the claim quotes a fragment that
    # says the opposite. The words sit inside a longer sentence, so who sent it and when are
    # not settled (sender 1.2.0, time 1.1.0), and what they mean is the expert's to judge: the
    # meaning stays uncovered.
    quote = "text me about it"
    text = f'On March 19, 2026, PETROV texted REYES "{quote}", inviting more messages.'
    window = W("On March 19, 2026", "2026-03-19T00:00", "2026-03-20T00:00")
    props = [P("sender", people=["PETROV"], quoted_text=quote),
             P("record_time", people=["PETROV"], quoted_text=quote, window=window)]  # fmt: skip
    c, made, filler = build(conn, text, ClaimType.CONTENT_MEANING, props)
    assert "meaning" in {a.template_id for a in made}, reasons(filler)
    decision, _ = verdict(conn, c, made)
    assert decision.verdict is Verdict.UNPROVEN
    assert any("mean what the claim says" in r for r in decision.reasons)


def test_a_paraphrase_without_quotation_marks_is_refused(conn):
    text = "On March 19, 2026, PETROV told REYES by text to stop writing about the package."
    props = [P("event", people=["PETROV", "REYES"],
               window=W("On March 19, 2026", "2026-03-19T00:00", "2026-03-20T00:00"))]  # fmt: skip
    _, made, filler = build(conn, text, ClaimType.CONTENT_MEANING, props)
    assert made == []
    assert "the claim quotes no words" in reasons(filler)


def test_a_quoted_name_is_no_message_for_meaning(conn):
    text = 'PETROV and the Instagram user "dp_garage" discussed the money.'
    _, made, filler = build(conn, text, ClaimType.CONTENT_MEANING, [P("event", people=["PETROV"])])
    assert made == []
    assert "only quoted words are a name" in reasons(filler)


def test_two_quoted_messages_get_no_meaning_from_code(conn):
    # The model tested one of two quoted messages. Code does not give the claim's meaning to
    # one of them: the other's writer and words would go untested.
    text = (
        'On March 5, 2026, PETROV texted REYES "its done" and REYES replied "ok", showing'
        " they agreed."
    )
    props = [P("sender", people=["PETROV"], quoted_text="its done")]
    _, made, filler = build(conn, text, ClaimType.CONTENT_MEANING, props)
    assert made == []
    assert "quotes 2 messages" in reasons(filler)


@pytest.mark.usefixtures("any_date_or_length")
def test_words_in_messages_from_different_senders_are_not_settled(conn):
    # "ok" is in messages from several accounts: the sender check does not pass or fail on it.
    text = 'On March 12, 2026, PETROV wrote to @northstar on Telegram "ok", agreeing.'
    window = W("On March 12, 2026", "2026-03-12T00:00", "2026-03-13T00:00")
    props = [P("sender", people=["PETROV"], channels=["Telegram"], quoted_text="ok"),
             P("record_time", people=["PETROV"], channels=["Telegram"], quoted_text="ok",
               window=window)]  # fmt: skip
    c, made, filler = build(conn, text, ClaimType.CONTENT_MEANING, props)
    assert "meaning" in {a.template_id for a in made}, reasons(filler)
    (sender,) = [a for a in made if a.template_id == "sender"]
    (r,) = run_checks(sender, conn)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and "different or unknown senders" in r.detail
    # (Every "ok" of PETROV's on the phone is dated another day, so the time check fails.)
    decision, _ = verdict(conn, c, made)
    assert decision.verdict is not Verdict.SUPPORTED


# --- the sender check: someone else's only on a record or a confirmed fact (sender 1.1.0)

OWNER, Q, R, S = "person:owner", "person:q", "person:r", "person:s"


def sender_case() -> sqlite3.Connection:
    """One phone, its owner by confirmed stipulation, and accounts the case ties to people in
    different ways. Every value is invented."""
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'synthetic', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    conn.execute("INSERT INTO devices VALUES ('dev:p1', 'p1', 'x', 'phone', NULL, NULL, ?)", (NY,))
    accounts = [
        # id, device (own accounts only), app, identifier
        ("a:own:sms", "dev:p1", "SMS", "+15550000001"),
        ("a:own:wa", "dev:p1", "WhatsApp", "15550000001@s.whatsapp.net"),
        ("a:q:sms", None, "SMS", "+15550000002"),  # Q's only account, by confirmed link
        ("a:x:wa", None, "WhatsApp", "x@s.whatsapp.net"),  # linked to no one
        ("a:y:wa", None, "WhatsApp", "y@s.whatsapp.net"),  # linked to no one
        ("a:unflagged:wa", None, "WhatsApp", "own2@s.whatsapp.net"),  # an own handle, unflagged
        ("a:r:wa", None, "WhatsApp", "r@s.whatsapp.net"),  # R's, by confirmed link
        ("a:r:sms", None, "SMS", "+15550000003"),  # R's too, by confirmed link
        ("a:s:wa", None, "WhatsApp", "s@s.whatsapp.net"),  # S's by a proposed link only
    ]
    conn.executemany("INSERT INTO accounts VALUES (?, 'p1', 'x', ?, ?, ?, NULL)", accounts)
    conn.executemany(
        "INSERT INTO threads VALUES (?, 'p1', 'x', NULL, ?, NULL)",
        [("t:sms", "SMS"), ("t:wa", "WhatsApp")],
    )
    for pid, name in ((Q, "Q"), (R, "R"), (S, "S")):
        conn.execute("INSERT INTO persons VALUES (?, ?, 'expert:test')", (pid, name))
    for acc, pid, status in (
        ("a:q:sms", Q, "confirmed"),
        ("a:r:wa", R, "confirmed"),
        ("a:r:sms", R, "confirmed"),
        ("a:s:wa", S, "proposed"),
    ):
        conn.execute(
            "INSERT INTO identity_links VALUES (?, ?, ?, ?, 'confirmed', 'test', 'expert:test',"
            " '2026-05-01T00:00:00Z')",
            (f"link:{acc}", acc, pid, status),
        )
    msgs = [
        # id, sender, direction, body
        ("m:alpha", "a:x:wa", "incoming", "alpha"),
        ("m:bravo", "a:unflagged:wa", "outgoing", "bravo"),
        ("m:charlie", "a:own:wa", "outgoing", "charlie"),
        ("m:delta", "a:r:wa", "incoming", "delta"),
        ("m:echo", "a:s:wa", "incoming", "echo"),
        ("m:foxtrot", "a:y:wa", "incoming", "foxtrot"),
        ("m:golf", "a:x:wa", "unknown", "golf"),
        ("m:hotel1", "a:q:sms", "incoming", "hotel"),
        ("m:hotel2", "a:r:wa", "incoming", "hotel"),
        ("m:india1", "a:q:sms", "incoming", "india"),
        ("m:india2", "a:x:wa", "incoming", "india"),
        ("m:juliet", "a:r:sms", "incoming", "juliet"),
    ]
    for mid, sender, direction, body in msgs:
        tid = "t:sms" if ":sms" in sender else "t:wa"
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, ts_utc, body) VALUES (?, 'p1', 'x', ?, ?, ?, '2026-03-10T15:00:00Z', ?)",
            (mid, tid, sender, direction, body),
        )
    stipulate(conn, OWNER, "Owner", "dev:p1")
    return conn


@pytest.mark.parametrize(
    ("words", "party", "want"),
    [
        # A person defined by one linked account; the words came from an account
        # on another app that no confirmed link ties to anyone. Unknown, never a fail.
        ("alpha", {"person_ids": [Q]}, CheckOutcome.INCONCLUSIVE),
        # The owner expected, and the phone recorded the message as received: someone else's.
        ("alpha", {"person_ids": [OWNER]}, CheckOutcome.FAIL),
        # The owner expected, an outgoing row from an own handle the export did not flag.
        ("bravo", {"person_ids": [OWNER]}, CheckOutcome.INCONCLUSIVE),
        # The owner expected, and the direction is unknown.
        ("golf", {"person_ids": [OWNER]}, CheckOutcome.INCONCLUSIVE),
        # A third party expected, and the phone's own account sent it.
        ("charlie", {"person_ids": [Q]}, CheckOutcome.FAIL),
        # The sender is another person's by a confirmed link.
        ("delta", {"person_ids": [Q]}, CheckOutcome.FAIL),
        # The same with only a proposed link: proposed links never count.
        ("echo", {"person_ids": [Q]}, CheckOutcome.INCONCLUSIVE),
        # A bare account expected, another unlinked account on the same app sent it: one user
        # can hold two handles.
        ("foxtrot", {"account_ids": ["a:x:wa"]}, CheckOutcome.INCONCLUSIVE),
        # The sender is R's, and so is the account expected: not someone else.
        ("juliet", {"account_ids": ["a:r:wa"]}, CheckOutcome.INCONCLUSIVE),
        # Mixed copies: one from Q, one from R (someone else) or from no one known.
        ("hotel", {"person_ids": [Q]}, CheckOutcome.INCONCLUSIVE),
        ("india", {"person_ids": [Q]}, CheckOutcome.INCONCLUSIVE),
        # Every copy from someone else, and every copy from the party, are unchanged.
        ("delta", {"person_ids": [OWNER]}, CheckOutcome.FAIL),
        ("delta", {"person_ids": [R]}, CheckOutcome.PASS),
        ("charlie", {"person_ids": [OWNER]}, CheckOutcome.PASS),
    ],
)
def test_the_sender_check_fails_only_on_a_record_or_a_confirmed_fact(words, party, want):
    r = check(sender_case(), "sender", quoted_text=words, **party)
    assert r.outcome is want, r.detail
    if words in {"alpha", "foxtrot", "golf"} and want is CheckOutcome.INCONCLUSIVE:
        assert "no confirmed link ties" in r.detail


# --- a quote that sits inside a longer sentence (sender 1.2.0, time 1.1.0)


@pytest.mark.parametrize(
    ("quote", "body", "aligned"),
    [
        ("dont text me about it, use telegram", "dont text me about it, use telegram", True),
        ("text me about it", "dont text me about it, use telegram", False),  # reverses it
        ("I did not say", "I did not say go", False),
        ("not say go", "I did not say go", False),
        ("van is back at gus", "home. van is back at gus", True),
        ("back at gus", "home. van is back at gus", False),  # inside its clause
        # No punctuation at all: the whole message aligns; a quote that stops before more
        # words with no mark between does not.
        ("ok see you at 5", "ok see you at 5", True),
        ("ok see you at 5", "ok see you at 5 bring the stuff", False),
        # A clause cut at a comma, a semicolon, a colon or a dash.
        ("use telegram", "dont text me about it, use telegram", True),
        ("got the money", "got the money, come get it", True),
        ("got the money", "got the money - come get it", True),
        ("got the money", "got the money; come get it", True),
        ("send", "pls re-send", False),  # a hyphen inside a word is no dash
        # A clause mark after a denial or a report puts the words in another mouth or denies
        # them: never a start (Greptile on #257). A full stop still starts a sentence.
        ("bring the cash", "never say: bring the cash", False),
        ("bring the cash", "I didnt tell him, bring the cash", False),
        ("bring the cash", "I didn't tell him, bring the cash", False),
        ("bring the cash", 'he said, "bring the cash"', False),
        ("bring the cash", "dont ever say it - bring the cash", False),
        ("bring the cash", "she was like: bring the cash", False),
        ("bring the cash", "no, bring the cash", False),
        ("bring the cash", "never say that. bring the cash", True),
        ("bring the cash", "got the van, bring the cash", True),
        # A sentence of a longer message, between sentence ends, curly or straight.
        ("Lets go now", "Yes. Lets go now. Bring it.", True),
        ("Let's go now", "Yes. Let’s go now. Bring it.", True),
        ("Yes.", "Yes. Lets go now.", True),
        # An emoji or a line break ends a sentence.
        ("come get it", "got the money 😀 come get it", True),
        ("got the money", "got the money 😀 come get it", True),
        ("come get it", "got the money\ncome get it", True),
        ("got the money", "got the money\n\ncome get it", True),
        # An ellipsis ends one; the message's own quotation marks do not hide its start.
        ("bring it", "I'll be there... bring it", True),
        ("ok", '"ok"', True),
        ("ok", "  ok  ", True),
    ],
)
def test_sentence_aligned(quote, body, aligned):
    assert sentence_aligned(quote, body) is aligned


def test_a_communication_claim_quoting_a_reversing_fragment_is_not_supported(conn):
    # Code-checked support (rule 3c') must not rest on words cut out of a sentence that says
    # the opposite: "text me about it" from "dont text me about it, use telegram".
    quote = "text me about it"
    text = f'On March 19, 2026, PETROV texted REYES "{quote}".'
    window = W("On March 19, 2026", "2026-03-19T00:00", "2026-03-20T00:00")
    props = [P("sender", people=["PETROV"], quoted_text=quote),
             P("record_time", people=["PETROV"], quoted_text=quote, window=window)]  # fmt: skip
    c, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
    decision, checks = verdict(conn, c, made)
    assert {r.outcome for r in checks} == {CheckOutcome.INCONCLUSIVE}, reasons(filler)
    assert all("dont text me about it, use telegram" in r.detail for r in checks)
    assert decision.verdict is Verdict.UNPROVEN


def test_words_after_a_denial_never_support_a_communication_claim(conn):
    # "never say: bring the cash": the colon does not free the quote from the denial before
    # it, so neither the sender nor the time check rests on it (Greptile on #257). The message
    # is a copy of case01's "dont text me about it" row with the denial's words.
    cols = [r[1] for r in conn.execute("PRAGMA table_info(messages)")]
    row = conn.execute(
        "SELECT * FROM messages WHERE body = 'dont text me about it, use telegram'"
    ).fetchone()
    copy = dict(zip(cols, row, strict=True)) | {
        "id": "m:denial",
        "body": "never say: bring the cash",
    }
    conn.execute(
        f"INSERT OR REPLACE INTO messages ({', '.join(cols)})"
        f" VALUES ({', '.join('?' * len(cols))})",
        [copy[c] for c in cols],
    )
    quote = "bring the cash"
    text = f'On March 19, 2026, PETROV texted REYES "{quote}".'
    window = W("On March 19, 2026", "2026-03-19T00:00", "2026-03-20T00:00")
    props = [P("sender", people=["PETROV"], quoted_text=quote),
             P("record_time", people=["PETROV"], quoted_text=quote, window=window)]  # fmt: skip
    try:
        c, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
        decision, checks = verdict(conn, c, made)
        assert checks and {r.outcome for r in checks} == {CheckOutcome.INCONCLUSIVE}, reasons(
            filler
        )
        assert decision.verdict is Verdict.UNPROVEN
    finally:
        conn.execute("DELETE FROM messages WHERE id = 'm:denial'")


def test_the_whole_message_still_passes(conn):
    quote = "dont text me about it, use telegram"
    text = f'On March 19, 2026, PETROV texted REYES "{quote}".'
    window = W("On March 19, 2026", "2026-03-19T00:00", "2026-03-20T00:00")
    props = [P("sender", people=["PETROV"], quoted_text=quote),
             P("record_time", people=["PETROV"], quoted_text=quote, window=window)]  # fmt: skip
    c, made, _ = build(conn, text, ClaimType.COMMUNICATION, props)
    decision, checks = verdict(conn, c, made)
    assert {r.outcome for r in checks} == {CheckOutcome.PASS}
    assert decision.verdict is Verdict.SUPPORTED


def test_a_fragment_never_fails_the_time_check(conn):
    # The fragment's message is dated outside the window: it may be another message, so the
    # time check does not fail on it.
    window = W("On March 1, 2026", "2026-03-01T00:00", "2026-03-02T00:00")
    props = [P("record_time", people=["PETROV"], quoted_text="text me about it", window=window)]
    text = 'On March 1, 2026, PETROV texted REYES "text me about it".'
    _, made, _ = build(conn, text, ClaimType.TIMING, props + [P("sender", people=["PETROV"],
                       quoted_text="text me about it")])  # fmt: skip
    (rt,) = [a for a in made if a.template_id == "record_time"]
    (r,) = run_checks(rt, conn)
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert "inside a longer sentence" in r.detail


# --- one act timed from another by a joining word (filler 16, v5 fidelity audit V150, V068)

AT_910 = "On March 19, 2026, at approximately 9:10 p.m.,"
W_910 = W("On March 19, 2026, at approximately 9:10 p.m.", "2026-03-19T21:02",
          "2026-03-19T21:17")  # fmt: skip
MY_WAY = "on my way"


def _reply_props(window=W_910):
    return [P("sender", people=["PETROV"], quoted_text=MY_WAY),
            P("record_time", people=["PETROV"], quoted_text=MY_WAY, window=window)]  # fmt: skip


def _timed(made):
    return [(a.template_id, a.params.window) for a in made
            if getattr(a.params, "window", None) is not None]  # fmt: skip


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize(
    "rest",
    [
        # V150's shape: the time is the picture's; the quoted reply comes after it
        f'REYES sent the TARGET PHONE a picture, after which PETROV wrote "{MY_WAY}".',
        f'REYES sent a picture, followed by PETROV writing "{MY_WAY}".',
        f'REYES sent a picture and then PETROV wrote "{MY_WAY}".',
        f'REYES sent a picture. Subsequently, PETROV wrote "{MY_WAY}".',
        f'REYES sent a picture; after that PETROV wrote "{MY_WAY}".',
        # Claude review on #283
        f'a picture was sent to the TARGET PHONE. Then PETROV wrote "{MY_WAY}".',
        f'a picture was sent to the TARGET PHONE; then PETROV wrote "{MY_WAY}".',
        f'a picture was sent to the TARGET PHONE, to which PETROV replied "{MY_WAY}".',
        f'REYES sent a picture. In response, PETROV wrote "{MY_WAY}".',
        f'REYES sent a picture, whereupon PETROV wrote "{MY_WAY}".',
        # second Claude review on #283: a bare "then", or a reply verb with no joining word
        f'a picture was sent to the TARGET PHONE then PETROV wrote "{MY_WAY}".',
        f'a picture was sent to the TARGET PHONE and PETROV replied "{MY_WAY}".',
        f'a picture was sent to the TARGET PHONE, and PETROV responded with "{MY_WAY}".',
        f'a picture was sent to the TARGET PHONE. PETROV answered "{MY_WAY}".',
        # third Claude review on #283: other reply verbs, a "when" clause, "a minute after"
        f'a picture was sent to the TARGET PHONE and PETROV texted back "{MY_WAY}".',
        f'when a picture was sent to the TARGET PHONE, PETROV wrote "{MY_WAY}".',
        # fourth Claude review on #283: an act on no verb list, "next", "within a minute", and
        # a quote whose words are also part of the first act's ("pic" in "picture")
        f'a picture arrived on the TARGET PHONE and PETROV replied "{MY_WAY}".',
        f'a picture came in on the TARGET PHONE and PETROV replied "{MY_WAY}".',
        f'the TARGET PHONE rang and PETROV replied "{MY_WAY}".',
        f'a picture was sent to the TARGET PHONE; next, PETROV wrote "{MY_WAY}".',
        f'a picture was sent to the TARGET PHONE. Within a minute PETROV wrote "{MY_WAY}".',
        # fifth Claude review on #283: two acts joined by a plain "and"
        f'REYES sent a picture and PETROV wrote "{MY_WAY}".',
        # sixth Claude review on #283: verbs only the new second-act list holds
        f'a picture was shared to the TARGET PHONE and PETROV wrote "{MY_WAY}".',
        f'a picture was uploaded to the TARGET PHONE and PETROV wrote "{MY_WAY}".',
        # seventh Claude review on #283: a reply named by its noun
        f'a picture reached the TARGET PHONE; PETROV\'s reply was "{MY_WAY}".',
        f'a picture reached the TARGET PHONE; PETROV\'s answer was "{MY_WAY}".',
        # eighth Claude review on #283: a relative clause on a person, arrival and call verbs
        f'a picture was sent to PETROV, who wrote "{MY_WAY}".',
        f'a picture reached the TARGET PHONE. PETROV wrote "{MY_WAY}".',
        f'REYES phoned PETROV. PETROV wrote "{MY_WAY}".',
        f'REYES dialed PETROV and PETROV wrote "{MY_WAY}".',
    ],
)
def test_a_reply_after_another_act_does_not_get_that_act_s_time(conn, rest):
    _, made, filler = build(conn, f"{AT_910} {rest}", ClaimType.COMMUNICATION, _reply_props())
    assert not _timed(made), _timed(made)
    assert any("times one act from another" in d.reason for d in filler.drops), reasons(filler)


def test_the_model_s_choice_of_range_words_never_keeps_the_first_act_s_time(conn):
    # Claude review on #283: range words that hold the joining word never give the reply the
    # picture's minute, nor an open range: "after which" sets no end, so an end at midnight,
    # 6 a.m. or the model's choice could each fail a true claim whose reply came later
    text = f'{AT_910} a picture was sent to the TARGET PHONE, after which PETROV wrote "{MY_WAY}".'
    words = f"{AT_910} a picture was sent to the TARGET PHONE, after which"
    for start, end in [("2026-03-19T21:02", "2026-03-19T21:17"),
                       ("2026-03-19T21:02", "2026-03-20T00:00"),
                       ("2026-03-19T21:24", "2026-03-20T00:00"),
                       ("2026-03-19T21:02", "2026-03-19T21:40")]:  # fmt: skip
        _, made, filler = build(conn, text, ClaimType.COMMUNICATION, _reply_props(W(words,
                                start, end)))  # fmt: skip
        assert not _timed(made), (end, _timed(made))
        assert any("times one act from another" in d.reason for d in filler.drops), reasons(filler)
    at = "On March 20, 2026, at approximately 1:30 a.m.,"
    text = f'{at} a picture was sent to the TARGET PHONE, after which PETROV wrote "{MY_WAY}".'
    words = f"{at} a picture was sent to the TARGET PHONE, after which"
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, _reply_props(W(words,
                            "2026-03-20T01:22", "2026-03-21T00:00")))  # fmt: skip
    assert not _timed(made), _timed(made)


def test_a_window_with_an_offset_is_refused_not_a_crash(conn):
    # second Claude review on #283: an offset on one end is refused as before, never a
    # TypeError from comparing a wall-clock end with an offset one
    text = f'{AT_910} a picture was sent to the TARGET PHONE, after which PETROV wrote "{MY_WAY}".'
    words = f"{AT_910} a picture was sent to the TARGET PHONE, after which"
    mixed = W(words, "2026-03-19T21:10+00:00", "2026-03-20T00:00")
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, _reply_props(mixed))
    assert not _timed(made), _timed(made)


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize(
    "question",
    [
        'answered REYES\'s question "are you close?"',
        "answered REYES's question \u2018are you close?\u2019",  # Claude review on #283
        "answered REYES's 'are you close?'",
        'answered REYES\'s "are you close?"',
        'answered Mr. REYES\'s question "are you close?"',
        'answered REYES\'s two messages "are you close?"',
        # second Claude review on #283
        "answered REYES\u2019s question \u201care you close?\u201d",
        'answered the question REYES sent, "are you close?",',
        'gave a reply to REYES\'s question "are you close?"',
        'gave a response to REYES\'s question "are you close?"',
    ],
)
def test_an_answer_does_not_date_the_question(conn, question):
    # V068's shape: the time is the answer's; the quoted words are the other side's question.
    # As V068 was filled: an event with both people, the question's time row with both
    # parties, and its sender.
    quote = "are you close?"
    text = f"PETROV {question} within a minute, at about 9:04 p.m. on March 19, 2026."
    window = W("at about 9:04 p.m. on March 19, 2026", "2026-03-19T20:56", "2026-03-19T21:11")
    props = [P("event", people=["PETROV", "REYES"], window=window),
             P("record_time", people=["PETROV", "REYES"], quoted_text=quote, window=window),
             P("sender", people=["REYES"], quoted_text=quote)]  # fmt: skip
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
    assert not _timed(made), _timed(made)
    # no time row from code either: "answered" is another act on the quoted message
    assert "record_time" not in {a.template_id for a in made}, reasons(filler)


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize(
    "rest",
    [
        f'PETROV wrote "{MY_WAY}" to REYES.',
        # the quote is the reply's own words, not what it answered (v5 V004, V008)
        f'PETROV replied to REYES on Telegram: "{MY_WAY}"',
        f'PETROV replied to REYES from the TARGET PHONE, "{MY_WAY}"',
        # one act told with a participle or a relative clause (v5 V002, V013, V014)
        f'PETROV sent a Telegram message asking, "{MY_WAY}"',
        f'PETROV sent a Telegram message that said "{MY_WAY}"',
        f'PETROV answered REYES: "{MY_WAY}"',
    ],
)
def test_one_act_with_its_own_time_keeps_it(conn, rest):
    text = f"{AT_910} {rest}"
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, _reply_props())
    assert any(a.template_id == "record_time" for a in made), reasons(filler)


@pytest.mark.usefixtures("any_date_or_length")
def test_a_joining_word_after_the_act_s_own_quote_keeps_its_time(conn):
    # ", then" joins a second act after the quoted one: the time and the quote both come
    # before it, so the time is the quoted message's own (third Claude review on #283)
    text = f'{AT_910} PETROV wrote "{MY_WAY}" to REYES, then went offline.'
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, _reply_props())
    assert [t for t, _ in _timed(made)] == ["record_time"], reasons(filler)


def test_a_time_after_the_joining_word_is_not_the_first_quote_s(conn):
    text = f'On March 19, 2026, PETROV wrote "{MY_WAY}" to REYES; then, at 9:10 p.m., REYES left.'
    window = W("at 9:10 p.m.", "2026-03-19T21:10", "2026-03-19T21:11")
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, _reply_props(window))
    assert not _timed(made), _timed(made)


def test_an_open_range_never_widens_the_first_act_s_own_row(conn):
    # third Claude review on #283: the quote before "after which" is the first act; its row
    # keeps code's narrow reading of "at approximately 9:10 p.m.", never the open range
    quote = "are you close?"
    text = f'{AT_910} REYES wrote "{quote}", after which REYES wrote again.'
    words = f'{AT_910} REYES wrote "{quote}", after which'
    props = [P("sender", people=["REYES"], quoted_text=quote),
             P("record_time", people=["REYES"], quoted_text=quote,
               window=W(words, "2026-03-19T21:02", "2026-03-20T00:00"))]  # fmt: skip
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
    for _, w in _timed(made):
        assert w.end_utc - w.start_utc <= timedelta(minutes=30), w


def test_an_open_range_after_a_time_is_still_read(conn):
    # "after 9:10 p.m." is a range of its own, not a joining word: filler 16 leaves it alone
    text = f'After 9:10 p.m. on March 19, 2026, PETROV wrote "{MY_WAY}" to REYES.'
    window = W("After 9:10 p.m. on March 19, 2026", "2026-03-19T21:10", "2026-03-20T00:00")
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, _reply_props(window))
    assert not any("times one act from another" in d.reason for d in filler.drops)
    assert [t for t, _ in _timed(made)] == ["record_time"], reasons(filler)


@pytest.mark.usefixtures("any_date_or_length")
def test_a_reply_in_response_to_a_quoted_question_does_not_date_the_question(conn):
    # Claude review on #283: "in response to X's question "..."" is an answer too
    quote = "are you close?"
    text = (
        f'In response to REYES\'s question "{quote}", PETROV wrote back at about 9:04 p.m. on'
        " March 19, 2026."
    )
    window = W("at about 9:04 p.m. on March 19, 2026", "2026-03-19T20:56", "2026-03-19T21:11")
    props = [P("record_time", people=["PETROV", "REYES"], quoted_text=quote, window=window),
             P("sender", people=["REYES"], quoted_text=quote)]  # fmt: skip
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
    assert not _timed(made), _timed(made)
    assert any("times one act from another" in d.reason for d in filler.drops), reasons(filler)


def test_an_asked_question_with_an_answer_does_not_get_the_answer_s_time(conn):
    # second Claude review on #283: 'When REYES asked "...", PETROV answered ... at 9:04'
    quote = "are you close?"
    text = (
        f'When REYES asked "{quote}", PETROV answered within a minute, at about 9:04 p.m. on'
        " March 19, 2026."
    )
    window = W("at about 9:04 p.m. on March 19, 2026", "2026-03-19T20:56", "2026-03-19T21:11")
    props = [P("record_time", people=["PETROV", "REYES"], quoted_text=quote, window=window),
             P("sender", people=["REYES"], quoted_text=quote)]  # fmt: skip
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
    assert not _timed(made), _timed(made)


def test_an_asked_question_alone_keeps_its_time(conn):
    # with no reply in the claim, the asked quote is the one act, and the time is its own
    quote = "are you close?"
    text = f'On March 19, 2026, at about 9:04 p.m., REYES asked PETROV "{quote}"'
    window = W("On March 19, 2026, at about 9:04 p.m.", "2026-03-19T20:56", "2026-03-19T21:11")
    props = [P("record_time", people=["REYES"], quoted_text=quote, window=window),
             P("sender", people=["REYES"], quoted_text=quote)]  # fmt: skip
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
    assert not any("times one act from another" in d.reason for d in filler.drops), reasons(filler)


@pytest.mark.usefixtures("any_date_or_length")
def test_a_question_before_a_reply_keeps_its_own_time(conn):
    # "wrote" is the first act and the time and quote come before "replied": the time is the
    # question's own (fourth Claude review on #283)
    quote = "are you close?"
    text = f'On March 19, 2026, at about 9:04 p.m., REYES wrote "{quote}"; someone replied.'
    window = W("On March 19, 2026, at about 9:04 p.m.", "2026-03-19T20:56", "2026-03-19T21:11")
    props = [P("record_time", people=["REYES"], quoted_text=quote, window=window),
             P("sender", people=["REYES"], quoted_text=quote)]  # fmt: skip
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
    assert "record_time" in [t for t, _ in _timed(made)], reasons(filler)


def test_a_quote_inside_a_word_of_the_first_act_is_not_the_first_act_s(conn):
    # fourth Claude review on #283: "pic" is part of "picture", and "ok" is quoted twice
    for quote, text in [
        (
            "pic",
            f'{AT_910} a picture was sent to the TARGET PHONE, after which PETROV wrote "pic".',
        ),
        ("ok", f'{AT_910} REYES wrote "ok", then PETROV wrote "ok".'),
    ]:
        props = [P("sender", people=["PETROV"], quoted_text=quote),
                 P("record_time", people=["PETROV"], quoted_text=quote, window=W_910)]  # fmt: skip
        _, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
        assert not _timed(made), (quote, _timed(made))


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize(
    "text",
    [
        'PETROV responded to "are you close?" at about 9:04 p.m. on March 19, 2026.',
        'PETROV answered "are you close?" at about 9:04 p.m. on March 19, 2026.',
        'REYES\'s question "are you close?" was answered by PETROV at about 9:04 p.m. on March'
        " 19, 2026.",
        'PETROV answered REYES, who had written "are you close?", at about 9:04 p.m. on March'
        " 19, 2026.",
        # fifth Claude review on #283
        "At about 9:04 p.m. on March 19, 2026, PETROV replied by Telegram to REYES's question"
        ' "are you close?"',
        "At about 9:04 p.m. on March 19, 2026, PETROV responded on WhatsApp to REYES's message"
        ' "are you close?"',
    ],
)
def test_more_answer_wordings_do_not_date_the_question(conn, text):
    # fourth Claude review on #283
    quote = "are you close?"
    window = W("at about 9:04 p.m. on March 19, 2026", "2026-03-19T20:56", "2026-03-19T21:11")
    props = [P("record_time", people=["PETROV", "REYES"], quoted_text=quote, window=window),
             P("sender", people=["REYES"], quoted_text=quote)]  # fmt: skip
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
    assert not _timed(made), _timed(made)


@pytest.mark.usefixtures("any_date_or_length")
def test_a_when_clause_after_the_reply_keeps_its_time(conn):
    # fourth Claude review on #283: the time and the quote come before "when"
    text = f'{AT_910} PETROV replied "{MY_WAY}" when he received the address.'
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, _reply_props())
    assert [t for t, _ in _timed(made)] == ["record_time"], reasons(filler)


def test_an_answered_question_after_a_joining_word_gets_no_open_range(conn):
    # fifth Claude review on #283: the question was sent before the picture; no open range
    # from the picture's time may test it
    quote = "are you close?"
    text = (
        "On March 19, 2026, at about 9:04 p.m., REYES sent a picture, after which PETROV"
        f' answered REYES\'s earlier question "{quote}".'
    )
    words = "On March 19, 2026, at about 9:04 p.m., REYES sent a picture, after which"
    props = [P("record_time", people=["PETROV", "REYES"], quoted_text=quote,
               window=W(words, "2026-03-19T20:56", "2026-03-20T00:00")),
             P("sender", people=["REYES"], quoted_text=quote)]  # fmt: skip
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
    assert not _timed(made), _timed(made)


def test_a_call_between_two_quoted_messages_does_not_get_the_first_one_s_time(conn):
    # fifth Claude review on #283: the call is the middle act, after "then"
    text = (
        'On March 19, 2026, at about 9:04 p.m., REYES wrote "where are you", then PETROV called'
        ' REYES, and after that call PETROV wrote "ok".'
    )
    window = W("On March 19, 2026, at about 9:04 p.m.", "2026-03-19T20:56", "2026-03-19T21:11")
    props = [P("record_time", people=["PETROV", "REYES"], channels=["call"], window=window)]
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
    assert not _timed(made), _timed(made)


def test_a_call_after_the_first_act_does_not_get_its_time(conn):
    # sixth Claude review on #283: the call is the second act, though a quote follows it
    text = (
        f"{AT_910} a picture was sent to the TARGET PHONE and PETROV called REYES, saying"
        f' "{MY_WAY}".'
    )
    props = [P("record_time", people=["PETROV", "REYES"], channels=["call"], window=W_910)]
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
    assert not _timed(made), _timed(made)


def test_a_message_before_the_first_act_gets_no_open_range(conn):
    # seventh Claude review on #283: "before which" points back
    text = f'{AT_910} a picture was sent to the TARGET PHONE, before which PETROV wrote "{MY_WAY}".'
    words = f"{AT_910} a picture was sent to the TARGET PHONE, before which"
    w = W(words, "2026-03-19T21:02", "2026-03-20T00:00")
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, _reply_props(w))
    assert not _timed(made), _timed(made)


@pytest.mark.parametrize(
    "tail",
    [
        "and on March 19, 2026, at about 9:04 p.m., someone called.",
        "and, on March 19, 2026, at about 9:04 p.m., someone replied.",
    ],
)
def test_a_time_in_the_second_clause_is_not_the_quote_s(conn, tail):
    # seventh Claude review on #283: the time sits in the second act's clause
    quote = "are you close?"
    text = f'REYES wrote "{quote}" {tail}'
    window = W("On March 19, 2026, at about 9:04 p.m.", "2026-03-19T20:56", "2026-03-19T21:11")
    props = [P("record_time", people=["REYES"], quoted_text=quote, window=window),
             P("sender", people=["REYES"], quoted_text=quote)]  # fmt: skip
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
    assert "record_time" not in [t for t, _ in _timed(made)], _timed(made)


def test_a_call_after_another_act_with_no_quote_does_not_get_its_time(conn):
    # seventh Claude review on #283
    text = f"{AT_910} REYES sent a picture and PETROV called REYES."
    props = [P("record_time", people=["PETROV", "REYES"], channels=["call"], window=W_910)]
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
    assert not _timed(made), _timed(made)


def test_a_reply_by_text_message_keeps_its_own_words_time(conn):
    # seventh Claude review on #283: "by text message:" names how, not what was answered
    text = f'{AT_910} PETROV replied by Telegram message: "{MY_WAY}"'
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, _reply_props())
    assert "record_time" in [t for t, _ in _timed(made)], reasons(filler)


@pytest.mark.usefixtures("any_date_or_length")
def test_two_calls_at_the_same_moment_keep_the_time(conn):
    # v5 V053's shape: the one clock time dates both acts
    text = f"{AT_910} PETROV called REYES at the same moment REYES placed a call."
    props = [P("record_time", people=["PETROV", "REYES"], channels=["call"], window=W_910)]
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
    assert "record_time" in [t for t, _ in _timed(made)], reasons(filler)


def test_a_time_after_a_leading_first_act_is_not_the_reply_s(conn):
    # eighth Claude review on #283: the time in "Following a call at about 9:10 p.m." is the
    # call's, not the message's; it comes after the second act starts, so code times neither
    # row (CodeRabbit on #285)
    text = f'Following a call at about 9:10 p.m. on March 19, 2026, PETROV wrote "{MY_WAY}".'
    window = W("at about 9:10 p.m. on March 19, 2026", "2026-03-19T21:02", "2026-03-19T21:17")
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, _reply_props(window))
    assert not _timed(made), _timed(made)


@pytest.mark.parametrize(
    "rest",
    [
        f'standing next to REYES, PETROV wrote "{MY_WAY}".',
        f'PETROV wrote "{MY_WAY}" at once.',
        # ninth Claude review (#285): an event's noun after "after the" is no second act
        f'the day after the RAID, PETROV wrote "{MY_WAY}".',
        f'after the meeting, PETROV wrote "{MY_WAY}".',
        # a "that" clause on a picture or a message is the same act
        f'PETROV sent a message to REYES that said "{MY_WAY}".',
        'PETROV wrote "Got it!" then went offline.',
    ],
)
@pytest.mark.usefixtures("any_date_or_length")
def test_next_to_and_at_once_are_no_second_act(conn, rest):
    # sixth Claude review on #283
    quote = "Got it" if "Got it" in rest else MY_WAY
    props = _reply_props()
    for p in props:
        p["quoted_text"] = quote
    _, made, filler = build(conn, f"{AT_910} {rest}", ClaimType.COMMUNICATION, props)
    assert "record_time" in [t for t, _ in _timed(made)], reasons(filler)


@pytest.mark.parametrize(
    "text",
    [
        f'{AT_910} REYES phoned PETROV and PETROV replied "{MY_WAY}".',
        f'{AT_910} REYES dialed PETROV and PETROV responded "{MY_WAY}".',
        f'{AT_910} REYES reached PETROV, who replied "{MY_WAY}".',
    ],
)
def test_a_reply_after_a_phoned_act_gets_no_clock_time(conn, text):
    # ninth Claude review (#285): the call verbs are acts before a reply too
    assert _clock_time_of_another_act(text, AT_910, MY_WAY)
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, _reply_props())
    assert "record_time" not in [t for t, _ in _timed(made)], _timed(made)


@pytest.mark.parametrize(
    "rest",
    [
        f'REYES sent a picture, after which calls were placed and PETROV wrote "{MY_WAY}".',
        f'REYES sent a picture; after a call PETROV wrote "{MY_WAY}".',
        # CodeRabbit on #285: "called" after "after that" is the second act, never skipped
        f'PETROV received a picture and after that called REYES, saying "{MY_WAY}".',
        f'REYES called PETROV and after that called SMITH, saying "{MY_WAY}".',
    ],
)
def test_a_later_call_does_not_get_the_first_act_s_minute(rest):
    # ninth Claude review (#285): a call in the joining phrase is a second call when the first
    # act is no call
    text = f"{AT_910} {rest}"
    assert _clock_time_of_another_act(text, AT_910, "")


@pytest.mark.parametrize("join", ["after that call", "after the call"])
def test_after_the_call_may_name_either_call(join):
    # ninth and thirteenth Claude reviews (#285): "after that call" may name the first call or
    # a call after it, so a row with no quote is refused either way
    text = f'{AT_910} REYES called PETROV, and {join} PETROV wrote "{MY_WAY}".'
    assert _clock_time_of_another_act(text, AT_910, "")


A_910 = "At 9:10 p.m. on March 19, 2026,"


@pytest.mark.parametrize(
    "rest",
    [
        f'REYES called PETROV; after a call from SMITH, PETROV wrote "{MY_WAY}".',
        f'REYES called PETROV; after the second call, PETROV wrote "{MY_WAY}".',
        f'REYES called PETROV; after his call to SMITH, PETROV wrote "{MY_WAY}".',
    ],
)
def test_another_call_after_the_first_does_not_get_its_minute(rest):
    # tenth Claude review (#285): only "after the call" and "after that call" point back
    text = f"{A_910} {rest}"
    assert _clock_time_of_another_act(text, A_910, "")


@pytest.mark.parametrize(
    "text",
    [
        f"{A_910} REYES called PETROV on one of his two phones.",
        f'{A_910} on one of his phones, PETROV wrote "{MY_WAY}".',
    ],
)
def test_phones_as_a_noun_is_no_second_act(text):
    # tenth Claude review (#285): "phones" is a plural noun far more often than a verb
    quote = MY_WAY if MY_WAY in text else ""
    assert not _clock_time_of_another_act(text, A_910, quote)


@pytest.mark.parametrize(
    "text",
    [
        f'Following REYES\'s call at about 9:10 p.m. on March 19, 2026, PETROV wrote "{MY_WAY}".',
        f'After receiving a call at about 9:10 p.m. on March 19, 2026, PETROV wrote "{MY_WAY}".',
        f'{A_910} REYES told PETROV that SMITH wrote "{MY_WAY}".',
        f'{A_910} REYES called PETROV so that SMITH sent "{MY_WAY}".',
    ],
)
def test_a_possessive_participle_or_that_clause_starts_a_second_act(text):
    # tenth Claude review (#285): the time is the call's or the telling's, not the message's
    assert _clock_time_of_another_act(text, text, MY_WAY)


@pytest.mark.parametrize(
    "rest",
    [
        f'REYES texted PETROV to call him, and after the call PETROV wrote "{MY_WAY}".',
        f'REYES asked PETROV to call, and after that call PETROV wrote "{MY_WAY}".',
        f'REYES sent PETROV the call log, and after the call PETROV wrote "{MY_WAY}".',
    ],
)
def test_after_the_call_points_back_only_to_a_call_made(rest):
    # eleventh Claude review (#285): "to call him" and "the call log" are no call made
    text = f"{A_910} {rest}"
    assert _clock_time_of_another_act(text, A_910, "")


@pytest.mark.parametrize(
    "text",
    [
        f'After the 10:05 p.m. call on March 14, 2026, PETROV wrote "{MY_WAY}".',
        f'After another call at about 9:10 p.m. on March 19, 2026, PETROV wrote "{MY_WAY}".',
        f"Following several messages at about 9:10 p.m. on March 19, 2026, PETROV wrote "
        f'"{MY_WAY}".',
        f"After receiving pictures from REYES at about 9:10 p.m. on March 19, 2026, PETROV "
        f'wrote "{MY_WAY}".',
        f"After his brief FaceTime call at about 9:10 p.m. on March 19, 2026, PETROV wrote "
        f'"{MY_WAY}".',
        f'{A_910} REYES texted PETROV that SMITH sent "{MY_WAY}".',
        f'{A_910} REYES wrote to PETROV that SMITH sent "{MY_WAY}".',
        f'{A_910} REYES told the TARGET PHONE that SMITH sent "{MY_WAY}".',
        f'{A_910} REYES sent a picture, which PETROV forwarded to SMITH with the words "{MY_WAY}".',
    ],
)
def test_a_leading_act_or_a_clause_with_its_own_subject_is_a_second_act(text):
    # eleventh Claude review (#285)
    assert _clock_time_of_another_act(text, text, MY_WAY)


def test_a_space_before_the_closing_punctuation_is_not_part_of_the_quote():
    # eleventh Claude review (#285)
    text = f'{A_910} PETROV wrote "{MY_WAY} ." and then went offline.'
    assert not _clock_time_of_another_act(text, A_910, MY_WAY, NAMES)


def test_a_past_perfect_clause_is_an_earlier_act():
    # twelfth Claude review (#285): "that had been sent" is SMITH's earlier act
    text = f"{A_910} REYES forwarded a picture that had been sent by SMITH."
    assert _clock_time_of_another_act(text, A_910, "")


@pytest.mark.parametrize(
    "text",
    [
        "After 9:10 p.m. two messages were sent by PETROV on March 19, 2026.",
        f"{A_910} the TARGET PHONE reached the area near the house and placed a call.",
    ],
)
def test_a_time_after_after_or_a_place_reached_is_no_second_act(text):
    # twelfth Claude review (#285)
    assert not _clock_time_of_another_act(text, text.split(" two")[0].split(" the")[0], "")


@pytest.mark.parametrize(
    "rest",
    [
        f'REYES received a picture that was later forwarded to PETROV with the caption "{MY_WAY}".',
        f'REYES reached out to PETROV and PETROV wrote "{MY_WAY}".',
    ],
)
def test_a_later_forward_or_a_reach_out_is_a_second_act(rest):
    # fourteenth Claude review (#285): "later" moves the act; "reached out to" is an act
    text = f"{A_910} {rest}"
    assert _clock_time_of_another_act(text, A_910, MY_WAY)


A_1005 = "At 10:05 p.m. on March 14, 2026,"


@pytest.mark.parametrize(
    "rest",
    [
        f"REYES called PETROV, and after that call PETROV sent a picture with the caption "
        f'"{MY_WAY}".',
        f'the user called SMOKE got a picture, and after the call PETROV wrote "{MY_WAY}".',
    ],
)
def test_a_picture_or_call_after_the_second_act_word_keeps_no_quoteless_time(rest):
    # thirteenth Claude review (#285)
    assert _clock_time_of_another_act(f"{A_1005} {rest}", A_1005, "")


@pytest.mark.parametrize(
    ("text", "words", "quote"),
    [
        (f"{A_1005} the day after the RAID PETROV sent messages to REYES.", A_1005, ""),
        (f'{A_1005} PETROV sent REYES a text that also said "{MY_WAY}".', A_1005, MY_WAY),
        (
            f'{A_1005} REYES sent a picture, and on March 15, 2026 PETROV wrote "{MY_WAY}".',
            "on March 15, 2026",
            MY_WAY,
        ),
    ],
)
def test_one_act_wordings_keep_their_time(text, words, quote):
    # thirteenth Claude review (#285): an all-caps name is no word before an act's noun, an
    # adverb may stand in a relative clause, and the second act's own day is its own
    assert not _clock_time_of_another_act(text, words, quote)


@pytest.mark.parametrize(
    "text",
    [
        f"After the TARGET PHONE's call at about 9:10 p.m. on March 19, 2026, PETROV wrote "
        f'"{MY_WAY}".',
        f'After the REYES call at about 9:10 p.m. on March 19, 2026, PETROV wrote "{MY_WAY}".',
        f'Following a FaceTime at about 9:10 p.m. on March 19, 2026, PETROV wrote "{MY_WAY}".',
    ],
)
def test_a_leading_act_named_in_capitals_or_by_app_is_a_second_act(text):
    # fifteenth Claude review (#285)
    assert _clock_time_of_another_act(text, text, MY_WAY)


@pytest.mark.parametrize(
    "rest",
    [
        f'REYES texted PETROV, after which PETROV reached REYES, saying "{MY_WAY}".',
        f'REYES called PETROV, after which PETROV sent a message reading "{MY_WAY}".',
    ],
)
def test_a_row_with_no_quote_keeps_no_time_in_a_claim_of_two_acts(rest):
    # fifteenth Claude review (#285): code cannot tell which act a quoteless row times
    assert _clock_time_of_another_act(f"{A_910} {rest}", A_910, "")


@pytest.mark.parametrize(
    "rest",
    [
        f'PETROV sent REYES the following message: "{MY_WAY}".',
        f'upon request, PETROV wrote "{MY_WAY}".',
    ],
)
def test_more_one_act_wordings_keep_their_time(rest):
    # fifteenth Claude review (#285)
    assert not _clock_time_of_another_act(f"{A_910} {rest}", A_910, MY_WAY)


def test_two_acts_joined_by_and_keep_no_time():
    # 'REYES reached her house and wrote' was kept as one act (fifteenth Claude review, #285);
    # since family GS (validation overseer, 12-20) the time may be the reaching's, so it is
    # refused: a lost time, never a wrong one
    rest = f'REYES reached her house and wrote "{MY_WAY}".'
    assert _clock_time_of_another_act(f"{A_910} {rest}", A_910, MY_WAY)


@pytest.mark.parametrize(
    ("text", "quote"),
    [
        (f"{A_910} REYES received a picture that was also forwarded to SMITH.", ""),
        (f'{A_910} REYES emailed PETROV and PETROV wrote "{MY_WAY}".', MY_WAY),
        (f'{A_910} REYES FaceTimed PETROV, and PETROV responded "{MY_WAY}".', MY_WAY),
        (f'{A_910} REYES reached his phone and PETROV wrote "{MY_WAY}".', MY_WAY),
        (
            f"After talking to REYES at about 9:10 p.m. on March 19, 2026, PETROV wrote "
            f'"{MY_WAY}".',
            MY_WAY,
        ),
        (
            f"After a screenshot from REYES at about 9:10 p.m. on March 19, 2026, PETROV wrote "
            f'"{MY_WAY}".',
            MY_WAY,
        ),
        (
            f"After the TARGET PHONE's brief missed FaceTime at about 9:10 p.m. on March 19, "
            f'2026, PETROV wrote "{MY_WAY}".',
            MY_WAY,
        ),
    ],
)
def test_round_16_second_acts(text, quote):
    # sixteenth Claude review (#285): two words after "that" hide a second verb; contact verbs
    # and a leading gerund or screenshot are acts
    words = text if text.startswith("After") else A_910
    assert _clock_time_of_another_act(text, words, quote)


@pytest.mark.parametrize(
    ("text", "leading"),
    [
        (f'{A_1005} Reyes reached out to Petrov, and Petrov replied "{MY_WAY}".', False),
        (f'{A_1005} Reyes reached Petrov and Petrov wrote "{MY_WAY}".', False),
        (f'{A_1005} REYES left PETROV a voicemail and PETROV wrote "{MY_WAY}".', False),
        (f'{A_1005} REYES tried to reach PETROV; PETROV wrote "{MY_WAY}".', False),
        (
            f"{A_1005} REYES sent a picture that was forwarded to SMITH with the caption "
            f'"{MY_WAY}".',
            False,
        ),
        (
            f"After a conversation with REYES at about 9:10 p.m. on March 19, 2026, PETROV "
            f'wrote "{MY_WAY}".',
            True,
        ),
        (
            f"After hearing from REYES at about 9:10 p.m. on March 19, 2026, PETROV wrote "
            f'"{MY_WAY}".',
            True,
        ),
        (
            f"On March 19, 2026, after seeing the picture at about 9:10 p.m., PETROV wrote "
            f'"{MY_WAY}".',
            True,
        ),
    ],
)
def test_round_17_second_acts(text, leading):
    # seventeenth Claude review (#285): capitalized names, a voicemail left, "tried to reach",
    # a forward in a "that was" clause, and any claim opening with "After ..." name two acts
    assert _clock_time_of_another_act(text, text if leading else A_1005, MY_WAY)


@pytest.mark.parametrize(
    ("text", "words", "quote"),
    [
        (f"{A_1005} the day after the RAID PETROV posted messages to REYES.", A_1005, ""),
        (
            f'After midnight on March 19, 2026, PETROV wrote "{MY_WAY}".',
            "After midnight on March 19, 2026",
            MY_WAY,
        ),
    ],
)
def test_round_17_one_act_wordings_keep_their_time(text, words, quote):
    # seventeenth Claude review (#285): every act verb guards the leading phrase; a bare time
    # after "After" is no act
    assert not _clock_time_of_another_act(text, words, quote)


@pytest.mark.parametrize(
    ("text", "leading"),
    [
        (
            "On Thursday, March 19, 2026, after calling REYES at about 9:10 p.m., PETROV wrote "
            f'"{MY_WAY}".',
            True,
        ),
        (f'On March 19, 2026, PETROV wrote "{MY_WAY}" after calling REYES at 9:10 p.m.', True),
        (f'Before the call at 9:10 p.m. on March 19, 2026, PETROV wrote "{MY_WAY}".', True),
        (f'{A_910} REYES DM\u2019d PETROV and PETROV wrote "{MY_WAY}".', False),
        (f'{A_910} REYES left voicemails for PETROV and PETROV wrote "{MY_WAY}".', False),
    ],
)
def test_round_18_second_acts(text, leading):
    # eighteenth Claude review (#285): a leading phrase after any date, "after/before calling",
    # a curly apostrophe in DM'd, plural voicemails left, "before" as the mirror of "after"
    assert _clock_time_of_another_act(text, text if leading else A_910, MY_WAY)


@pytest.mark.parametrize(
    "text",
    [
        "Following 12 messages from REYES at about 9:10 p.m. on March 19, 2026, PETROV wrote "
        f'"{MY_WAY}".',
        "REYES met PETROV on March 19, 2026. After the meeting at about 9:10 p.m. on March 19, "
        f'2026, PETROV wrote "{MY_WAY}".',
        f'Upon arrival of a picture at about 9:10 p.m. on March 19, 2026, PETROV wrote "{MY_WAY}".',
        f'{A_910} REYES got a picture and PETROV wrote "{MY_WAY}".',
    ],
)
def test_round_19_second_acts(text):
    # nineteenth Claude review (#285): a count after "Following", a clause after a period,
    # "arrival of", and "got" as an act verb
    words = A_910 if text.startswith(A_910) else text
    assert _clock_time_of_another_act(text, words, MY_WAY)


def test_a_punctuation_only_quote_is_not_placed():
    # nineteenth Claude review (#285)
    from core.audit.assumption_filler import _quote_span

    assert _quote_span('PETROV wrote "?"', "!") is None


@pytest.mark.parametrize(
    "text, words",
    [
        (f'{A_910} PETROV got sent a message reading "{MY_WAY}".', A_910),
        # CodeRabbit review on #289: the passive in any letter case, and a leading act noun
        # whose clause ends at the comma before the time
        (f'{A_910} PETROV GOT SENT a message reading "{MY_WAY}".', A_910),
        (f'After the call, at 9:10 p.m., PETROV wrote "{MY_WAY}".', "at 9:10 p.m."),
        (f'Following a call, at 9:10 p.m., PETROV wrote "{MY_WAY}".', "at 9:10 p.m."),
        (
            f'Before long, at 9:10 p.m. on March 19, 2026, PETROV wrote "{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f'After the meeting, at 9:10 p.m. on March 19, 2026, PETROV wrote "{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f"After the meeting with Mr. REYES, at 9:10 p.m. on March 19, 2026, PETROV wrote "
            f'"{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f'After the meeting, at 9:10 p.m. (EDT) on March 19, 2026, PETROV wrote "{MY_WAY}".',
            "at 9:10 p.m. (EDT) on March 19, 2026",
        ),
        (
            f'After the meeting, at 9:10 p.m. on March 19, 2026, someone wrote "{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f'After the meeting, at 9:10 p.m. on March 19, 2026, MAY wrote "{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f"After the meeting, at 9:10 p.m. on March 19, 2026, the night shift supervisor "
            f'wrote "{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f'After the meeting, at 9:10 p.m. on March 19, 2026, PETROV replied "{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f"After the meeting, at 9:10 p.m. on March 19, 2026, PETROV, using the TARGET "
            f'PHONE, wrote "{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f'After the meeting, at 9:10 p.m., PETROV, the defendant, wrote "{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (
            f'After the meeting, at 9:10 p.m. on March 19, 2026, PETROV was replying "{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f'After the meeting, at 9:10 p.m. on March 19, 2026, PETROV replies "{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f"After the meeting, at 9:10 p.m. on March 19, 2026, the chief of staff replies "
            f'"{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f"After the meeting, at 9:10 p.m. on March 19, 2026, PETROV that night wrote "
            f'"{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f"After the meeting, at 9:10 p.m. on March 19, 2026, PETROV from Chicago wrote "
            f'"{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f"After the meeting, at 9:10 p.m. on March 19, 2026, the chief of staff wrote "
            f'"{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
    ],
)
def test_coderabbit_one_act_wordings_keep_their_time(text, words):
    # CodeRabbit review on #285: "got" as a passive helper, "Before long", a leading clause
    # that ends before the clock time, and a main clause with a reply verb or one modifier
    assert not _clock_time_of_another_act(text, words, MY_WAY)


@pytest.mark.parametrize(
    "text, words",
    [
        (f'After the meeting at 9:10 p.m., PETROV wrote "{MY_WAY}".', "at 9:10 p.m."),
        (f'After the call at 9:10 p.m., PETROV wrote "{MY_WAY}".', "at 9:10 p.m."),
        (f'Following a call at about 9:10 p.m., PETROV wrote "{MY_WAY}".', "at about 9:10 p.m."),
        (f'PETROV GOT a call at 9:10 p.m. and REYES wrote "{MY_WAY}".', "at 9:10 p.m."),
        (
            f'After the call on March 19, 2026, at 9:10 p.m., PETROV wrote "{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (
            f'Before the call at 9:10 p.m. on March 19, 2026, PETROV wrote "{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f'On March 19, 2026, after REYES, at 9:10 p.m., hung up, PETROV wrote "{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (f'After the caller, at 9:10 p.m., hung up, PETROV wrote "{MY_WAY}".', "at 9:10 p.m."),
        (
            f"On March 19, 2026, after REYES, at 9:10 p.m. our time, hung up, PETROV wrote "
            f'"{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (
            f'After REYES, at 9:10 p.m. that night, hung up, PETROV wrote "{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (f'AFTER REYES, AT 9:10 P.M. OUR TIME, HUNG UP, PETROV WROTE "{MY_WAY}".', "AT 9:10 P.M."),
        (f'After REYES, at 9:10 p.m. Our Time, hung up, PETROV wrote "{MY_WAY}".', "at 9:10 p.m."),
        (
            f'After REYES, at 9:10 p.m. the next day, hung up, PETROV wrote "{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (f'After REYES, at 9:10 p.m. Eastern, hung up, PETROV wrote "{MY_WAY}".', "at 9:10 p.m."),
        (f'After REYES, at 9:10 p.m. Tuesday, hung up, PETROV wrote "{MY_WAY}".', "at 9:10 p.m."),
        (
            f"On March 17, 2026, after REYES, at 9:10 p.m. Tuesday in Chicago, hung up, PETROV "
            f'wrote "{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (
            f"On March 19, 2026, after REYES, at 9:10 p.m. Thursday (March 19), hung up, PETROV "
            f'wrote "{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (
            f'After REYES, at 9:10 p.m. that night in Chicago, hung up, PETROV wrote "{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (f'{A_910} PETROV got encrypted pictures and later wrote "{MY_WAY}".', A_910),
        (
            f'After REYES wrote "are you coming", at 9:10 p.m., PETROV replied "{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (
            f"After REYES, at 9:10 p.m., hung up, PETROV, using the TARGET PHONE, wrote "
            f'"{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (
            f"After REYES, at 9:10 p.m. Tuesday in Chicago, using his phone, hung up, PETROV "
            f'wrote "{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (
            f"After the call, at 9:10 p.m., REYES, using his phone, hung up and PETROV wrote "
            f'"{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (
            f'After the meeting, at 9:10 p.m., PETROV, sending a picture, wrote "{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (
            f"After the meeting, at 9:10 p.m. on March 19, 2026, REYES, using his phone, hung "
            f'up before PETROV wrote "{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f"After the meeting, at 9:10 p.m. on March 19, 2026, REYES hung up before PETROV "
            f'wrote "{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f"After the meeting, at 9:10 p.m. on March 19, 2026, the man who REYES called wrote "
            f'"{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f"On March 19, 2026, after REYES, at 9:10 p.m., his replies in hand, hung up, PETROV "
            f'wrote "{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (
            f"On March 19, 2026, after REYES, at 9:10 p.m., the answering machine went silent, "
            f'PETROV wrote "{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (
            f"On March 19, 2026, after REYES, at 9:10 p.m., his new replies in hand, hung up, "
            f'PETROV wrote "{MY_WAY}".',
            "at 9:10 p.m.",
        ),
        (
            f"After the meeting, at 9:10 p.m. on March 19, 2026, the man that REYES called wrote "
            f'"{MY_WAY}".',
            "at 9:10 p.m. on March 19, 2026",
        ),
        (
            f'On March 19, 2026, AFTER REYES, AT 9:10 P.M., ANSWERED, PETROV WROTE "{MY_WAY}".',
            "AT 9:10 P.M.",
        ),
        (
            f"On March 19, 2026, after REYES, at 9:10 p.m., his reply in hand, hung up, PETROV "
            f'wrote "{MY_WAY}".',
            "at 9:10 p.m.",
        ),
    ],
)
def test_a_leading_clause_holding_the_time_still_times_the_first_act(text, words):
    # CodeRabbit review on #285: the controls for the clause-end rule
    assert _clock_time_of_another_act(text, words, MY_WAY)


@pytest.mark.usefixtures("any_date_or_length")
def test_punctuation_inside_the_marks_is_not_part_of_the_quote(conn):
    # eighth Claude review on #283: "on my way," with the claim's comma inside the marks
    text = f'{AT_910} PETROV wrote "{MY_WAY}," then went offline.'
    _, made, filler = build(conn, text, ClaimType.COMMUNICATION, _reply_props())
    assert "record_time" in [t for t, _ in _timed(made)], reasons(filler)


# names the records give, as the claims below write them (`_names_written`)
NAMES = ("PETROV", "REYES", "SUBJECT-2", "SUBJECT-3", "SECOND PHONE")
V025 = (
    "On July 22, 2024, at approximately 4:00 p.m., after SUBJECT-2 requested a ride, the"
    ' SECOND PHONE received the text "Your Uber code is 8550."'
)
D063 = (
    'SUBJECT-3 wrote "You there?" at 9:05 a.m. on November 9, 2022, about 17 minutes after'
    ' SUBJECT-2 left "Our Test Group," the group chat.'
)


def test_an_after_clause_with_its_own_subject_and_verb_is_another_act():
    # 'after SUBJECT-2 requested a ride': the request is an earlier, untimed act, so a row with
    # no quote (the request) keeps no clock time (fidelity validation, v5 V025, Android 13 D063)
    assert _clock_time_of_another_act(V025, "at approximately 4:00 p.m.", "")
    assert _clock_time_of_another_act(D063, "at 9:05 a.m.", "")
    for text in (
        'At 9:10 p.m., after the call ended, PETROV wrote "ok".',
        'At 9:10 p.m., before he hung up, PETROV wrote "ok".',
        'At 9:10 p.m., after the SECOND PHONE received it, REYES wrote "ok".',
    ):
        assert _clock_time_of_another_act(text, AT_910, ""), text


def test_the_quote_in_the_main_clause_keeps_the_time_beside_a_comma_set_act_clause():
    # the time and the quote belong to the main clause around the set-off clause (V025); in
    # D063 the quote and time come before the second act
    assert not _clock_time_of_another_act(
        V025, "at approximately 4:00 p.m.", "Your Uber code is 8550.", NAMES
    )
    assert not _clock_time_of_another_act(D063, "at 9:05 a.m.", "You there?", NAMES)
    # a time inside the clause, or another act after the main clause, still refuses
    text = (
        "After SUBJECT-2 requested a ride at 4:00 p.m., the SECOND PHONE received the text"
        ' "code 1".'
    )
    assert _clock_time_of_another_act(text, "at 4:00 p.m.", "code 1")
    text = 'At 9:10 p.m., after the call ended, PETROV wrote "ok" and then REYES wrote "fine".'
    assert _clock_time_of_another_act(text, AT_910, "fine")
    # a main clause that dates its own act moves the quote off the leading time (Claude duet
    # on e85a1b5)
    at = "On March 19, 2026, at approximately 9:10 p.m."
    for end in ("the next morning.", "the following morning.", "on March 20.", "at dawn."):
        for clause in ("after the call ended", "after he called REYES"):
            text = f'{at}, {clause}, PETROV wrote "ok" {end}'
            assert _clock_time_of_another_act(text, at, "ok"), text
    # only a plain main clause keeps the time: a subject, one act verb, a recipient and a
    # message noun, the quote, closing punctuation (Claude duet on 576ccc8)
    ends = ("on the 21st.", "in March 2027.", "on the 20th of March.", "soon after.",
            "thereafter.", "eventually.", "after a delay.", "an hour on.", "at last.")  # fmt: skip
    for end in ends:
        text = f'{at}, after REYES called him, PETROV wrote "ok" {end}'
        assert _clock_time_of_another_act(text, at, "ok", NAMES), text
    for main in ('PETROV eventually wrote "ok".', 'PETROV waited an hour and wrote "ok".',
                 'PETROV slept until 6 and wrote "ok".'):  # fmt: skip
        text = f"{at}, after REYES called him, {main}"
        assert _clock_time_of_another_act(text, at, "ok", NAMES), text
    for main in ('PETROV wrote "ok".', 'PETROV texted REYES "ok".',
                 'PETROV sent REYES the text "ok".', 'he wrote to REYES: "ok".'):  # fmt: skip
        text = f"{at}, after REYES called him, {main}"
        assert not _clock_time_of_another_act(text, at, "ok", NAMES), text
        # a name the records do not give fills no name slot
        assert _clock_time_of_another_act(text, at, "ok"), text
    # the set-off clause held the only act verb that showed a second act (Claude duet note)
    text = 'At 9:10 p.m., PETROV went offline and, after REYES called him, wrote "ok".'
    assert _clock_time_of_another_act(text, AT_910, "ok")
    # a clock time before the quote and another after it in one clause (Grok round 3 note)
    text = f'{at} PETROV wrote "ok" at 11:40 p.m. REYES called him.'.replace("9:10", "9:00")
    assert _clock_time_of_another_act(text, "at 11:40 p.m.", "ok"), text
    text = 'At 9:00 p.m. REYES called. PETROV wrote "ok" at 11:40 p.m.'
    assert _clock_time_of_another_act(text, "at 11:40 p.m.", "ok"), text


# A main clause around a set-off act clause that dates, delays or negates its own act: the
# leading time is not kept for the quote (overseer probes on 27fd5f0 and 1e841b3). Subject and
# recipient slots take only the names the records give, pronouns and role words, the verb is a
# plain send or receive verb, and no day, month or time word may stand in the main clause.
_PROBE_AT = "At 9:10 p.m."
_PROBE_PRE = f"{_PROBE_AT}, after REYES called him, "


@pytest.mark.parametrize(
    "main",
    [
        'Monday PETROV wrote "ok".',
        'March 21 PETROV wrote "ok".',
        'PETROV texted REYES Friday "ok".',
        'PETROV wrote REYES March 21: "ok".',
        'PETROV sent REYES the text "ok" Tuesday.',
        'PETROV wrote to REYES Saturday: "ok".',
        'Tuesday he wrote "ok".',
        'the Next Day PETROV wrote "ok".',
        'PETROV wrote Later "ok".',
        'Christmas Eve PETROV wrote "ok".',
        'PETROV sent a Tuesday text "ok".',
        'PETROV sent the Morning message "ok".',
        'PETROV wrote to REYES from Miami Sunday "ok".',
        'On Monday PETROV wrote "ok".',
        'PETROV On Monday wrote "ok".',
        'Eventually PETROV wrote "ok".',
        'Hours Later PETROV wrote "ok".',
        'PETROV wrote REYES At Noon "ok".',
        'the next wrote "ok".',
        'the morning sent "ok".',
        'PETROV wrote "ok" (the next day).',
        'PETROV wrote "ok"; that was Friday.',
        'PETROV wrote "ok" \u2014 on the 21st.',
        'PETROV wrote "ok" [March 21].',
        'PETROV wrote "ok"\nthe next morning.',
        'PETROV never wrote "ok".',
        'PETROV later wrote "ok".',
        'PETROV and REYES wrote "ok".',
        'PETROV wrote and deleted "ok".',
        'PETROV, at 11:40 p.m., wrote "ok".',
        'PETROV wrote at 11:40 p.m. "ok".',
        'MONDAY PETROV wrote "ok".',
        'PETROV texted REYES FRIDAY "ok".',
        'PETROV LATER wrote "ok".',
        'EVENTUALLY PETROV wrote "ok".',
        'the NEXT DAY PETROV wrote "ok".',
        'PETROV wrote to REYES SATURDAY: "ok".',
        'PETROV sent REYES TOMORROW the text "ok".',
        'PETROV NEVER wrote "ok".',
        'PETROV ALREADY wrote "ok".',
        'PETROV PREVIOUSLY wrote "ok".',
        'PETROV BELATEDLY wrote "ok".',
        'HOURS LATER PETROV wrote "ok".',
        'PETROV LATER WROTE "ok".',
        'MONDAY PETROV WROTE "ok".',
        'PETROV NEVER WROTE "ok".',
        'PETROV WROTE REYES FRIDAY "ok".',
        'PETROV EVENTUALLY SENT REYES THE TEXT "ok".',
        'PETROV forwarded REYES the text "ok".',
        'PETROV ALREADY  wrote "ok".',
        'REYES PETROV wrote "ok".',
    ],
)
def test_a_main_clause_that_dates_or_delays_its_act_does_not_keep_the_time(main):
    assert _clock_time_of_another_act(_PROBE_PRE + main, _PROBE_AT, "ok", NAMES)


@pytest.mark.parametrize(
    "main",
    [
        'PETROV wrote "ok".',
        'PETROV texted REYES "ok".',
        'PETROV sent REYES the text "ok".',
        'he wrote to REYES: "ok".',
        'the SECOND PHONE received the text "ok".',
        'PETROV sent a WhatsApp message to REYES: "ok".',
        'SUBJECT-2 wrote "ok".',
        'the user sent the SECOND PHONE the text "ok".',
        'PETROV WROTE REYES THE TEXT "ok".',
    ],
)
def test_a_plain_main_clause_keeps_the_time(main):
    assert not _clock_time_of_another_act(_PROBE_PRE + main, _PROBE_AT, "ok", NAMES)
    # with no names from the records, a capitalized word fills no name slot
    if "PETROV" in main or "SECOND" in main or "SUBJECT" in main:
        assert _clock_time_of_another_act(_PROBE_PRE + main, _PROBE_AT, "ok")


@pytest.mark.parametrize(
    ("main", "word"),
    [
        ('PETROV did not write "ok".', "not"),
        ('PETROV deleted the text "ok".', "deleted"),
        ('PETROV drafted the text "ok".', "drafted"),
        ('PETROV would send "ok".', "would"),
        ('PETROV resent "ok".', "resent"),
        ('PETROV unsent "ok".', "unsent"),
    ],
)
def test_a_kept_time_beside_a_negated_or_other_act_leaves_a_word_unread(conn, main, word):
    # code finds no second act in these (on main too), so the time is the claim's one act's;
    # but no check reads the verb word, so an event is kept and the claim never passes on the
    # checks alone
    filler = LocalAssumptionFiller(FakeModel("{}"), conn, template=PROMPT)
    assert word in filler.unread_words(_PROBE_PRE + main, (), {"message"})


@pytest.mark.parametrize(
    ("text", "at"),
    [
        (f'{_PROBE_AT}, after REYES called him the next morning, PETROV wrote "ok".', _PROBE_AT),
        (f'{_PROBE_AT}, after REYES called him a week later, PETROV wrote "ok".', _PROBE_AT),
        (f'{_PROBE_AT}, after REYES called him on March 4, PETROV wrote "ok".', _PROBE_AT),
        (f'{_PROBE_AT} REYES logged off and, after the call ended, PETROV wrote "ok".', _PROBE_AT),
        ('Before 9:10 p.m., after REYES called him, PETROV wrote "ok".', "9:10 p.m."),
        ('Not at 9:10 p.m., after REYES called him, PETROV wrote "ok".', "9:10 p.m."),
        ('An hour after 9:10 p.m., after REYES called him, PETROV wrote "ok".', "9:10 p.m."),
        ('REYES said that at 9:10 p.m., after REYES called him, PETROV wrote "ok".', "9:10 p.m."),
        (
            "At 9:10 p.m. on March 3, 2026, March 9, 2026, after REYES called him,"
            ' PETROV wrote "ok".',
            "At 9:10 p.m.",
        ),
    ],
)
def test_the_lead_and_the_set_off_clause_carry_no_other_time(text, at):
    # only the range's own words and a plain date stand before the set-off clause, and the
    # clause holds no time word (overseer probe run 3 on fa6cada)
    assert _clock_time_of_another_act(text, at, "ok", NAMES)


@pytest.mark.parametrize(
    ("text", "at"),
    [
        (V025, "at approximately 4:00 p.m."),
        (V025, "On July 22, 2024, at approximately 4:00 p.m."),
        (
            "On Monday, March 3, 2026, at about 9:10 p.m., after REYES called him,"
            ' PETROV wrote "ok".',
            "at about 9:10 p.m.",
        ),
        (
            'On 3/7/2026, around 9:10 p.m., after REYES called him, PETROV wrote "ok".',
            "around 9:10 p.m.",
        ),
    ],
)
def test_a_plain_date_beside_the_range_keeps_the_time(text, at):
    quote = "Your Uber code is 8550." if text == V025 else "ok"
    assert not _clock_time_of_another_act(text, at, quote, NAMES)


@pytest.mark.parametrize(
    "text",
    [
        'At 4:00 p.m., having received "sure", PETROV called him.',
        'At 4:00 p.m., because REYES had written "sure", PETROV called him.',
        'At 4:00 p.m., since REYES had written "sure", PETROV called him.',
        'At 4:00 p.m., REYES having written "sure", PETROV called him.',
        'At 4:00 p.m., with REYES\'s "sure" in hand, PETROV called him.',
        'At 4:00 p.m., an hour past REYES\'s "sure", PETROV called him.',
        'At 4:00 p.m., after REYES\'s "sure" PETROV called him.',
        'At 4:00 p.m., after REYES\u2019s "sure" PETROV called him.',
        'At 4:00 p.m., after REYES wrote "sure". PETROV called him.',
    ],
)
def test_a_quote_after_a_joining_word_participle_or_possessive_keeps_no_time(text):
    # in a claim of two acts the time is kept for a quoted row only when the words from the
    # sentence's start to the quote are the plain main-clause shape, and a possessive names a
    # message the sentence refers to (overseer probe run 5 on ac8595b)
    assert _clock_time_of_another_act(text, "At 4:00 p.m.", "sure", NAMES)


@pytest.mark.parametrize(
    ("text", "at"),
    [
        ('At 4:00 p.m. REYES wrote "sure" and then PETROV called him.', "At 4:00 p.m."),
        (
            'On March 3, 2026, at 4:00 p.m., REYES texted PETROV "sure", then went offline.',
            "at 4:00 p.m.",
        ),
        ('REYES wrote "sure" at 4:00 p.m., and PETROV called him later.', "at 4:00 p.m."),
    ],
)
def test_a_plain_first_clause_keeps_its_time_beside_a_second_act(text, at):
    assert not _clock_time_of_another_act(text, at, "sure", NAMES)


@pytest.mark.parametrize(
    "text",
    [
        'At 4:00 p.m., after his "sure" PETROV called him.',
        'At 4:00 p.m., after REYES\'s earlier "sure", PETROV called him.',
        'At 4:00 p.m., after the "sure" of REYES, PETROV called him.',
        'At 4:00 p.m., PETROV called REYES about "sure".',
        'At 4:00 p.m., with "sure" still unread, PETROV called him.',
        'At 4:00 p.m., despite "sure", PETROV called him.',
        'At 4:00 p.m., their "sure" in mind, PETROV called him.',
        'At 4:00 p.m., PETROV did not write "sure".',
        'At 4:00 p.m., PETROV deleted the text "sure".',
        'At 4:00 p.m., PETROV drafted the text "sure".',
        'At 4:00 p.m., PETROV would send "sure".',
        'At 4:00 p.m., PETROV resent "sure".',
        'At 4:00 p.m., PETROV unsent "sure".',
        # an upload's caption: no send or say word governs the quote (was kept before #303)
        'At 4:00 p.m., the message got uploaded with the caption "sure".',
        # "read" after a person or "was" is a read receipt, not the sending (run 7)
        'At 4:00 p.m., PETROV read "sure".',
        'At 4:00 p.m., PETROV read REYES\'s text "sure".',
        'At 4:00 p.m., PETROV was reading "sure".',
    ],
)
def test_a_quote_no_send_or_say_word_governs_keeps_no_time_in_a_one_act_claim(text):
    # one act to code: the quote keeps the clock time only beside a send or say word from
    # the closed list in its clause, or "was sent/received/written" right after it
    # (overseer probe run 6 on 6f81660)
    assert _clock_time_of_another_act(text, "At 4:00 p.m.", "sure", NAMES)


@pytest.mark.parametrize(
    ("text", "at"),
    [
        ('At 4:00 p.m., SUBJECT-2 wrote to PETROV on WhatsApp, "sure".', "At 4:00 p.m."),
        ('At 4:00 p.m., REYES sent PETROV a text message reading, "sure".', "At 4:00 p.m."),
        ('At 4:00 p.m., REYES told PETROV on Viber, "sure".', "At 4:00 p.m."),
        ('At 4:00 p.m., REYES asked on TikTok: "sure".', "At 4:00 p.m."),
        ('REYES\'s WhatsApp message "sure" was sent at 4:00 p.m.', "at 4:00 p.m."),
        ('A text reading "sure" was sent at 4:00 p.m.', "at 4:00 p.m."),
        (
            "At 4:00 p.m., PETROV used the TARGET PHONE to send an iMessage to REYES reading,"
            ' "sure".',
            "At 4:00 p.m.",
        ),
        ('On May 2, 2023, REYES\'s message "sure" to PETROV was sent at 4:00 p.m.', "at 4:00 p.m."),
    ],
)
def test_a_quote_a_send_or_say_word_governs_keeps_its_time(text, at):
    assert not _clock_time_of_another_act(text, at, "sure", NAMES)


def test_the_names_that_fill_a_main_clause_come_from_the_records(conn):
    # case01's expert-created persons are read as names; a word in capitals the records do
    # not give is none, so "MONDAY PETROV wrote" keeps no time on the real path
    filler = LocalAssumptionFiller(FakeModel("{}"), conn, template=PROMPT)
    text = _PROBE_PRE + 'MONDAY PETROV wrote "ok".'
    names = filler._names_written(text)
    assert {"PETROV", "REYES"} <= names
    assert "MONDAY" not in names
    assert _clock_time_of_another_act(text, _PROBE_AT, "ok", names)
    plain = _PROBE_PRE + 'PETROV texted REYES "ok".'
    assert not _clock_time_of_another_act(plain, _PROBE_AT, "ok", filler._names_written(plain))


@pytest.mark.parametrize(
    "text",
    [
        'At 9:10 p.m. after the meeting PETROV wrote "ok".',
        'After the call, at 9:10 p.m., PETROV wrote "ok".',
        'At 9:10 p.m. on March 7, after March 1 PETROV wrote "ok".',
    ],
)
def test_an_after_phrase_without_its_own_verb_stays_one_act(text):
    assert not _clock_time_of_another_act(text, AT_910, "ok")


@pytest.mark.parametrize(
    "text",
    [
        # the act before "after which" ends on a verb no act list holds (Claude review on #303)
        'At 9:10 p.m. the call with REYES ended, after which, PETROV wrote "ok".',
        'At 9:10 p.m., REYES hung up, after that, PETROV wrote "ok".',
        # a period after "p.m." still ends the quote's sentence
        'PETROV wrote "ok" at 9:00 p.m. At 9:10 p.m., REYES called him.',
        # a one-letter name's period is no "a.m." (Claude duet on 4f5c8a9)
        'PETROV wrote "ok" from Phone A. At 9:10 p.m., REYES called him.',
        'PETROV wrote "ok" to Line P. At 9:10 p.m. REYES called him.',
        'PETROV wrote "ok" on Exhibit A. Later at 9:10 p.m. REYES called him.',
        # after "p.m." only the same time phrase goes on (Claude duet on 4f5c8a9)
        'PETROV wrote "ok" at 9:00 p.m. at 9:10 p.m. REYES called him.',
        'PETROV wrote "ok" at 9:00 p.m. (at 9:10 p.m. REYES called him).',
        'PETROV wrote "ok" at 9:00 p.m. - at 9:10 p.m. REYES called him.',
        'PETROV wrote "ok" at 9:00 p.m. 9:10 p.m. REYES called him.',
        'PETROV wrote "ok" at 9:00 p.m.\nthen at 9:10 p.m. REYES called him.',
        # a second clock time ends the clause unless the two are one range, and "On", "In the",
        # "That" opening a sentence end it too (Claude duet on 2db35a0)
        'PETROV wrote "ok" at 9:00 p.m. On March 4 at 9:10 p.m. REYES called him.',
        'PETROV wrote "ok" at 9:00 p.m. on March 3 at 9:10 p.m. REYES called him.',
        'PETROV wrote "ok" at 7:00 a.m. That night at 9:10 p.m. REYES called him.',
        'PETROV wrote "ok" at 9:00 p.m. In the evening at 9:10 p.m. REYES called him.',
        'PETROV wrote "ok" at 9:00 p.m. Monday at 9:10 p.m. REYES called him.',
        'PETROV wrote "ok" at 9:00 p.m. EDT at 9:10 p.m. REYES called him.',
        'PETROV wrote "ok" at 9:00 p.m. (On March 4 at 9:10 p.m. REYES called him.)',
    ],
)
def test_a_comma_set_joining_word_or_a_new_sentence_is_still_another_act(text):
    assert _clock_time_of_another_act(text, AT_910, "ok")


@pytest.mark.parametrize(
    ("text", "range_words"),
    [
        (
            'PETROV wrote "ok" between 9:00 and 9:10 p.m. on March 3, 2026.',
            "between 9:00 and 9:10 p.m.",
        ),
        ('PETROV wrote "ok" from 9:00 to 9:10 p.m. on March 3, 2026.', "from 9:00 to 9:10 p.m."),
        ('PETROV wrote "ok" at 9:00-9:10 p.m. on March 3, 2026.', "9:00-9:10 p.m."),
    ],
)
def test_two_clock_times_of_one_range_stay_the_quotes(text, range_words):
    # the second-time cut (Claude duet on 2db35a0) never splits one range
    assert not _clock_time_of_another_act(text, range_words, "ok")


@pytest.mark.parametrize(
    "text",
    [
        # "after" leads into the main clause's own subject and verb (Claude review on #303)
        'Shortly after the RAID PETROV wrote "ok" at 9:10 p.m.',
        'Two days after the RAID PETROV wrote "ok" at 9:10 p.m.',
        'At 9:10 p.m. after Christmas PETROV wrote "ok".',
        'At 9:10 p.m. after Mass PETROV wrote "ok".',
    ],
)
def test_an_after_phrase_before_the_main_clause_s_subject_stays_one_act(text):
    assert not _clock_time_of_another_act(text, AT_910, "ok")


@pytest.mark.parametrize(
    ("text", "range_words", "quote"),
    [
        # a time a determiner opens names another record (Claude review round 2 on #303)
        ('REYES wrote "ok" to the 9:10 p.m. message PETROV sent.', "9:10 p.m.", "ok"),
        ('REYES wrote "ok" an hour before the 9:10 p.m. call PETROV placed.', "9:10 p.m.", "ok"),
        (
            'SUBJECT-3 wrote "Got it" under the 9:10 p.m. picture SUBJECT-2 sent.',
            "9:10 p.m.",
            "Got it",
        ),  # fmt: skip
        # "the day after X verbed, ..." is another act, a day before
        (
            'The day after SUBJECT-2 left the group, SUBJECT-3 wrote "You there?" at 9:05 a.m.',
            "at 9:05 a.m.",
            "",
        ),  # fmt: skip
        # a quote inside the comma-set after-clause is that clause's act
        (
            'At 4:00 p.m., after REYES wrote "where are you", PETROV wrote "here".',
            "At 4:00 p.m.",
            "where are you",
        ),  # fmt: skip
        # with no comma after the quote, a main clause after it still makes the quote the
        # clause's act (Claude duet on adb47f3)
        (
            'At 4:00 p.m., after REYES wrote "where are you" PETROV called him.',
            "At 4:00 p.m.",
            "where are you",
        ),
        (
            'At 4:00 p.m., after REYES wrote "where are you" and PETROV called him.',
            "At 4:00 p.m.",
            "where are you",
        ),
        (
            'At 4:00 p.m., before REYES wrote "where are you" PETROV called him.',
            "At 4:00 p.m.",
            "where are you",
        ),
        ('At 9:10 p.m. after he wrote "ok" REYES called him.', "At 9:10 p.m.", "ok"),
    ],
)
def test_a_time_or_quote_of_another_record_is_not_the_row_s(text, range_words, quote):
    assert _clock_time_of_another_act(text, range_words, quote)


def test_a_quote_in_an_after_clause_with_no_comma_keeps_no_borrowed_time(conn):
    # the text was sent at 2:22 p.m.; 4:00 p.m. is the main clause's ("he went offline"), so
    # no record_time row may time the quote at 4:00 p.m. and the true claim is never
    # CONTRADICTED (Claude duet on adb47f3)
    quote = "dont text me about it, use telegram"
    text = (
        "On March 19, 2026, at approximately 4:00 p.m., after PETROV texted REYES"
        f' "{quote}" he went offline.'
    )
    window = W("at approximately 4:00 p.m.", "2026-03-19T15:55", "2026-03-19T16:05")
    props = [P("sender", people=["PETROV"], quoted_text=quote),
             P("record_time", people=["PETROV"], quoted_text=quote, window=window)]  # fmt: skip
    c, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
    assert not any(
        a.template_id == "record_time" and a.params.window and "4:00" in a.params.window.raw
        for a in made
    ), reasons(filler)
    decision, _ = verdict(conn, c, made)
    assert decision.verdict is not Verdict.CONTRADICTED


_TRAILING_MAINS = (
    "the SECOND PHONE went offline",
    "the SECOND PHONE powered off",
    "the SECOND PHONE was seized",
    "the SECOND PHONE left the group",
    "the SECOND PHONE deleted the app",
    "the call ended",
)


_CLAUSE_BODIES = (
    "PETROV texted",
    "PETROV quickly texted",
    "PETROV finally texted",
    "PETROV's brother texted",
    "PETROV had already texted",
    "PETROV has texted",
    "PETROV and his brother texted",
    "Mr. PETROV texted",
    "Dr. PETROV texted",
    "PETROV, his brother, texted",
    # an -ed word before a title or an abbreviation's period (validation overseer run 11)
    "the retired Mr. PETROV texted",
    "PETROV moved to St. Louis and texted",
    "PETROV reached the U.S. and texted",
    # a "!" or "?" inside the clause (Claude duet on 921f953)
    "PETROV (angry!) texted",
    "PETROV (still at work?) texted",
    "the Yahoo! user PETROV texted",
)


@pytest.mark.parametrize("main", _TRAILING_MAINS)
@pytest.mark.parametrize("sep", [" ", ", ", ", about "])
@pytest.mark.parametrize(
    "link",
    [
        "after",
        "two hours after",
        "an hour before",
        "by the time",
        "even though",
        "although",
        "whenever",
        "the moment",
    ],
)
@pytest.mark.parametrize("body", _CLAUSE_BODIES)
@pytest.mark.parametrize("pre", [' "', ': "', ', "'])
def test_a_quote_in_a_clause_that_trails_the_main_clause_keeps_no_borrowed_time(
    main, sep, link, body, pre
):
    # the clause runs to the sentence's end after the main clause: the quote is still the
    # clause's act, never the main clause's 4:00 p.m., whatever subject and verb the clause
    # has and whatever introduces the quote (Claude duet on 670177c, b59223d and 9f5f159)
    text = (
        f'On March 19, 2026, at approximately 4:00 p.m., {main}{sep}{link} {body} REYES{pre}sure".'
    )
    assert _clock_time_of_another_act(text, "at approximately 4:00 p.m.", "sure", NAMES)


# Built from parts (validation overseer, 12-20): clause opener x clause body x what stands
# right before the quote x quote marks x the clause's place in the sentence. A new form is
# held by default; every case must keep no borrowed time.
_GRID_OPENERS = (
    "after", "two hours after", "an hour before", "by the time", "even though", "although",
    "whenever", "the moment", "because", "once", "until", "since", "while", "when", "as",
)  # fmt: skip
_GRID_BEFORE_QUOTE = (
    " ", ": ", ", ", " - ", " \u2014 ", " (", " that ", " saying ", " the words ", "\n",
    " saying, ", ": \n", "! ", "? ",
)  # fmt: skip
_GRID_MARKS = (('"', '"'), ("\u201c", "\u201d"), ("'", "'"))
_GRID_RANGE = "at approximately 4:00 p.m."


def _grid_texts(opener: str, body: str, pre: str, marks: tuple[str, str]):
    quote = f"{marks[0]}sure{marks[1]}" + (")" if pre.strip() == "(" else "")
    lead = opener[0].upper() + opener[1:]
    yield (
        f"On March 19, 2026, {_GRID_RANGE}, the SECOND PHONE went offline {opener} {body}"
        f" REYES{pre}{quote}."
    )
    yield (
        f"On March 19, 2026, {_GRID_RANGE}, the SECOND PHONE, {opener} {body} REYES{pre}{quote},"
        " went offline."
    )
    yield (
        f"{lead} {body} REYES{pre}{quote}, the SECOND PHONE went offline {_GRID_RANGE} on"
        " March 19, 2026."
    )


def test_a_quote_in_any_clause_built_from_parts_keeps_no_borrowed_time():
    kept = [
        text
        for opener in _GRID_OPENERS
        for body in _CLAUSE_BODIES
        for pre in _GRID_BEFORE_QUOTE
        for marks in _GRID_MARKS
        for text in _grid_texts(opener, body, pre, marks)
        if not _clock_time_of_another_act(text, _GRID_RANGE, "sure", NAMES)
    ]
    assert not kept, (len(kept), kept[:5])


_GRID_GAP_MARKS = (
    ", earlier,", " the following:", " that;", ", then,", " all this,", " it all.",
    " (angry!)", " (still at work?)", " Yahoo!", " again!", " why?",
)  # fmt: skip


def test_a_mark_inside_a_trailing_clause_never_ends_it():
    # a main clause before the opener, then a mark and the plain main-clause shape inside the
    # clause: the quote is still the clause's act (validation overseer run 11 on f203764)
    kept = [
        text
        for main in _TRAILING_MAINS
        for opener in _GRID_OPENERS
        for mark in _GRID_GAP_MARKS
        for pre in _GRID_BEFORE_QUOTE
        if not _clock_time_of_another_act(
            text := f'At 4:00 p.m. {main} {opener}{mark} PETROV wrote REYES{pre}"sure".',
            "At 4:00 p.m.",
            "sure",
            NAMES,
        )
    ]
    assert not kept, (len(kept), kept[:5])


_GRID_SENTENCE_ENDS = ("!", ".", "?", ";")


def test_a_time_in_another_sentence_or_inside_the_clause_is_never_the_quotes():
    # Claude duet on d0fc27f: a quote in a new sentence after the clause keeps no time its own
    # sentence does not state, and a clock time inside the clause is that clause's act's, so
    # no mark after it ends the clause.
    kept = [
        text
        for opener in _GRID_OPENERS
        for end in _GRID_SENTENCE_ENDS
        for pre in _GRID_BEFORE_QUOTE
        for text in (
            # after a range time in the lead
            f'At 4:00 p.m., {opener} REYES left the group{end} PETROV wrote REYES{pre}"sure".',
            f"At 4:00 p.m. the SECOND PHONE went offline {opener} REYES left the group{end}"
            f' PETROV wrote REYES{pre}"sure".',
            # after a range time inside the clause, the comma mirror too
            f"{opener[0].upper() + opener[1:]} REYES left the group at 4:00 p.m.{end} PETROV"
            f' wrote REYES{pre}"sure".',
            f"{opener[0].upper() + opener[1:]} REYES left the group at 4:00 p.m., PETROV"
            f' wrote REYES{pre}"sure".',
        )
        if not _clock_time_of_another_act(text, "at 4:00 p.m.", "sure", NAMES)
    ]
    assert not kept, (len(kept), kept[:5])


_TIMED_ACTS = (
    "the SECOND PHONE went offline",
    "REYES arrived",
    "REYES left the house",
    "REYES was arrested",
    "the call ended",
    "REYES drove home",
)
_TIME_ACT_JOINTS = (", ", " and ", ", and ", " but ", "; ", ": ", " (", " - ", " \u2014 ", ".")


def test_a_time_that_already_has_its_act_is_never_the_quotes():
    # validation overseer family GS on 28d245b: in the quote's own sentence, a timed act whose
    # verb is on no act list stands between the time and a joint, so the time is that act's
    # (GS4 'went offline, PETROV having texted', GS5 '... and PETROV had earlier texted', GS6
    # '... (PETROV texted', GS11 '... offline.PETROV texted')
    kept = [
        text
        for act in _TIMED_ACTS
        for joint in _TIME_ACT_JOINTS
        for lead in ("At 4:00 p.m. ", "At 4:00 p.m., ", "On March 19, 2026, at 4:00 p.m. EDT, ")
        for body in (
            "PETROV texted REYES",
            "PETROV having texted REYES",
            "PETROV had earlier texted REYES",
        )  # fmt: skip
        for pre in (' "', ': "', ', "')
        if not _clock_time_of_another_act(
            text := f'{lead}{act}{joint}{body}{pre}sure"' + (")." if joint == " (" else "."),
            "at 4:00 p.m.",
            "sure",
            NAMES,
        )
    ]
    assert not kept, (len(kept), kept[:5])


@pytest.mark.parametrize(
    "text",
    [
        # an appositive, a set-off opener clause and an "as" that names a quote keep the time
        'At 4:00 p.m., PETROV, using the SECOND PHONE, texted REYES "sure".',
        'At 4:00 p.m., after REYES called him, PETROV wrote "sure".',
        'At 4:00 p.m., the account displayed as "Ay Bee," user ID 12, wrote to REYES, "sure".',
        'On March 19, 2026, at 4:00 p.m. EDT, PETROV texted REYES: "sure".',
    ],
)
def test_words_with_no_timed_act_before_the_quote_leave_it_the_time(text):
    assert not _clock_time_of_another_act(text, "at 4:00 p.m.", "sure", NAMES)


@pytest.mark.parametrize(
    ("text", "range_words"),
    [
        ('Because REYES left the group at 9:10 p.m.! PETROV wrote "ok"', "at 9:10 p.m."),
        ('At 9:10 p.m., since REYES quit the group? PETROV wrote "ok"', "At 9:10 p.m."),
        ('At 9:10 p.m., as REYES logged off; PETROV wrote "ok"', "At 9:10 p.m."),
        ('Because REYES left the group at 9:10 p.m., PETROV wrote "ok"', "at 9:10 p.m."),
    ],
)
def test_a_closed_clause_or_an_earlier_sentence_lends_the_quote_no_time(text, range_words):
    # Claude duet on d0fc27f: the time is the closed clause's or the earlier sentence's
    assert _clock_time_of_another_act(text, range_words, "ok", NAMES)


@pytest.mark.parametrize(
    ("text", "range_words"),
    [
        # punctuation that really ends the clause before a plain main clause keeps the time
        ('At 9:10 p.m., after REYES called him, PETROV wrote "ok".', "At 9:10 p.m."),
        ('After the call, at 9:10 p.m., PETROV wrote "ok".', "at 9:10 p.m."),
        # "as" that names a quote opens no clause (a13 D133's shape)
        (
            'At 9:10 p.m., the account displayed as "Ay Bee," user ID 12, wrote to REYES, "ok".',
            "At 9:10 p.m.",
        ),
    ],
)
def test_a_clause_that_punctuation_really_ends_leaves_the_quote_its_time(text, range_words):
    assert not _clock_time_of_another_act(text, range_words, "ok", NAMES)


@pytest.mark.parametrize(
    "text",
    [
        # an opener a clock time follows names no clause (the time is the main clause's)
        'PETROV texted REYES "sure" after about 4:00 p.m.',
        'After 4:00 p.m. PETROV texted REYES "sure".',
    ],
)
def test_an_opener_before_a_clock_time_opens_no_clause(text):
    flat = _flat(text)
    assert not _in_after_clause(flat, _quote_span(flat, "sure"), "4:00 p.m.")


@pytest.mark.parametrize(
    "text",
    [
        'At 4:00 p.m., because PETROV texted REYES "sure" he went offline.',
        'At 4:00 p.m. the SECOND PHONE went offline because PETROV texted REYES "sure".',
        'At 4:00 p.m. the SECOND PHONE went offline once PETROV texted REYES "sure".',
        'At 4:00 p.m. the SECOND PHONE went offline since PETROV texted REYES "sure".',
        'At 4:00 p.m. the SECOND PHONE stayed online until PETROV texted REYES "sure".',
        'At 4:00 p.m. the SECOND PHONE went offline while PETROV texted REYES "sure".',
        'At 4:00 p.m. the SECOND PHONE went offline when PETROV texted REYES "sure".',
        'At 4:00 p.m. the SECOND PHONE went offline as PETROV texted REYES "sure".',
    ],
)
def test_a_quote_in_another_kind_of_clause_keeps_no_borrowed_time(text):
    assert _clock_time_of_another_act(text, "At 4:00 p.m.", "sure")


@pytest.mark.parametrize(
    "text",
    [
        # the range's own time after the quote, in its clause, times the quote's act
        'The day after the RAID PETROV texted REYES "sure" at 4:00 p.m.',
        'At 4:00 p.m. after Mass PETROV texted REYES "sure".',
        'On March 19, 2026, at 4:00 p.m. after Mass PETROV texted REYES "sure".',
    ],
)
def test_a_quote_after_a_plain_lead_or_before_its_time_keeps_it(text):
    assert not _clock_time_of_another_act(text, "at 4:00 p.m.", "sure")


@pytest.mark.parametrize(
    "main",
    [
        "the SECOND PHONE went offline two hours after",
        "the call ended, about two hours after",
        "the SECOND PHONE left the group two hours after",
        # whatever the clause's subject and verb (Claude duet on b59223d)
        "the SECOND PHONE went offline two hours after PETROV quickly texted REYES",
        "the SECOND PHONE went offline two hours after PETROV and his brother texted REYES",
        "the SECOND PHONE went offline by the time PETROV had already texted REYES",
        # punctuation before the quote, a title's period (Claude duet on 9f5f159)
        "the SECOND PHONE went offline two hours after PETROV texted REYES:",
        "the SECOND PHONE went offline two hours after PETROV texted REYES,",
        "the SECOND PHONE went offline two hours after Mr. PETROV texted REYES",
        "the SECOND PHONE went offline two hours after PETROV (angry!) texted REYES",
        "the SECOND PHONE went offline two hours after PETROV texted REYES!",
        # a sentence end after the clause: the quote's new sentence states no time (Claude
        # duet on d0fc27f)
        "after the SECOND PHONE left the group! PETROV texted REYES",
        "after the SECOND PHONE left the group. PETROV texted REYES",
    ],
)
def test_a_trailing_clause_quote_is_never_contradicted_by_the_main_clause_s_time(conn, main):
    # the text was sent at 2:22 p.m.; the claim itself says it came two hours before 4:00 p.m.
    # (Claude duet on 670177c)
    quote = "dont text me about it, use telegram"
    body = main if "REYES" in main else f"{main} PETROV texted REYES"
    text = f'On March 19, 2026, at approximately 4:00 p.m., {body} "{quote}".'
    window = W("at approximately 4:00 p.m.", "2026-03-19T15:55", "2026-03-19T16:05")
    props = [P("sender", people=["PETROV"], quoted_text=quote),
             P("record_time", people=["PETROV"], quoted_text=quote, window=window)]  # fmt: skip
    c, made, filler = build(conn, text, ClaimType.COMMUNICATION, props)
    assert not any(
        a.template_id == "record_time" and a.params.window and "4:00" in a.params.window.raw
        for a in made
    ), reasons(filler)
    decision, _ = verdict(conn, c, made)
    assert decision.verdict is not Verdict.CONTRADICTED


@pytest.mark.parametrize(
    ("text", "quote"),
    [
        # an appositive after the comma opens no main clause (Claude review round 2 on #303)
        ("At 9:10 p.m., shortly after the RAID PETROV called REYES, his brother.", ""),
        ("At 9:10 p.m. two days after the RAID PETROV called REYES, his brother.", ""),
        ('At 9:10 p.m. after Mass PETROV wrote to REYES, his brother, "ok".', "ok"),
        ('PETROV wrote "ok" at 9:10 p.m. to REYES.', "ok"),
    ],
)
def test_one_act_beside_an_appositive_keeps_its_time(text, quote):
    assert not _clock_time_of_another_act(text, AT_910, quote)
