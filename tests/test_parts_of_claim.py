"""The parts of a claim that the claim search answered, from an expert's decisions on the claim page
to the verdict (rule 5, rules 0.12.0): what a decision changes, what it cannot, what is logged and
what a bundle checks again. On synthetic case01 and small cases made up here; no model."""

from __future__ import annotations

import html as html_
import json
import re
import sqlite3
import zipfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qsl

import pytest

from core import pipeline
from core.audit import claim_search as cs
from core.audit import parts_of_claim as poc
from core.audit import rules, search_card
from core.audit.invariants import InvariantViolation, check_report_text
from core.bundle.verify import FAIL, NOTE, PASS, failed, verify_bundle
from core.contracts import (
    AssumptionKind,
    Claim,
    ClaimStatus,
    ClaimType,
    PartAction,
    PartFinding,
    Stance,
    SupportedBasis,
    Verdict,
    assumption_id,
)
from core.report.html import render_report
from core.review import audit_log, status
from core.review.actions import (
    ReviewError,
    answer_same_event,
    decide_claim_part,
    override_verdict,
    set_claim_status,
)
from core.review.redecide import redecide
from eval import run_pipeline as rp
from tests.deciding import drawn_now
from tests.test_claim_search import (
    ASK,
    EXAMINER,
    GOOD,
    MSG,
    PROMPT,
    RuntimeFake,
    _components,
    _export,
    _forge,
    _kept,
    _log,
    _run,
    part,
)
from tests.test_claim_search_checks import OTTO
from tests.test_claim_search_named import Pair
from tests.test_record_page import _Reader
from tests.test_testability import _copy

ACCEPT, REJECT = PartAction.ACCEPT, PartAction.REJECT
OWN, REOPEN = PartAction.OVERRULE, PartAction.REOPEN
WHY = "The chat is with that handle."


@pytest.fixture(scope="module")
def audited(tmp_path_factory):  # noqa: ANN001, ANN201
    conn = rp.build_case("case01", tmp_path_factory.mktemp("parts") / "case01.db")
    _kept(conn)
    _run(conn)
    yield conn
    conn.close()


@pytest.fixture
def conn(audited, tmp_path):  # noqa: ANN001, ANN201
    c = _copy(audited, tmp_path)
    yield c
    c.close()


def card(conn) -> search_card.Shown:  # noqa: ANN001
    return search_card.shown(conn, pipeline.last_run(conn), "C05")


def decide(conn, n: int, action: PartAction, reason: str = "", **kw) -> bool:  # noqa: ANN001
    part_id = card(conn).parts[n - 1].read.id
    return decide_claim_part(conn, "C05", part_id, action, EXAMINER, reason, **kw)


def accept_all(conn) -> list[bool]:  # noqa: ANN001
    """The three parts of C05: two shown, one left open that the expert closes themselves."""
    return [
        decide(conn, 1, ACCEPT),
        decide(conn, 3, ACCEPT),
        decide(conn, 2, OWN, WHY, says=PartFinding.SHOWN, on_record=MSG),
    ]


def verdict(conn, cid: str = "C05"):  # noqa: ANN001, ANN201
    return pipeline.load_verdict(conn, cid, pipeline.last_run(conn)["run_id"])


# ---------------------------------------------------------------- from decisions to a verdict


def test_a_claim_is_supported_only_once_every_part_is_shown_and_accepted(conn):
    assert verdict(conn).verdict is Verdict.UNPROVEN
    assert card(conn).undecided == 3
    assert decide(conn, 1, ACCEPT) is False and decide(conn, 3, ACCEPT) is False
    redecide(conn, EXAMINER)
    assert verdict(conn).verdict is Verdict.UNPROVEN  # one part is still open
    assert decide(conn, 2, OWN, WHY, says=PartFinding.SHOWN, on_record=MSG) is True
    assert status.claim_state(conn, "C05").stale  # until the verdicts are re-run
    redecide(conn, EXAMINER)
    v = verdict(conn)
    assert (v.verdict, v.supported_basis) == (Verdict.SUPPORTED, SupportedBasis.CONFIRMED)
    assert len(v.cited_part_ids) == 3 and not v.cited_evidence_ids
    st = status.claim_state(conn, "C05")
    assert st.label == "Supported (expert-confirmed)" and not st.stale and not st.untested
    assert verdict(conn, "C10").verdict is Verdict.CONTRADICTED  # the other claim is as it was


@pytest.mark.parametrize("last", [REJECT, REOPEN])
def test_the_last_decision_stands(conn, last):
    accept_all(conn)
    redecide(conn, EXAMINER)
    assert decide(conn, 1, last) is True
    redecide(conn, EXAMINER)
    assert verdict(conn).verdict is Verdict.UNPROVEN
    assert card(conn).undecided == (last is REOPEN)


def test_a_part_that_differs_contradicts_once_an_expert_says_so(conn):
    decide(conn, 3, ACCEPT)
    assert decide(conn, 1, OWN, "It was sent the day after.", says=PartFinding.DIFFERS) is True
    redecide(conn, EXAMINER)
    v = verdict(conn)
    assert v.verdict is Verdict.CONTRADICTED and len(v.cited_part_ids) == 1
    check_report_text(render_report(conn))


def test_an_expert_may_say_that_the_records_leave_a_part_open(conn):
    accept_all(conn)
    decide(conn, 1, OWN, "The clock of this phone was wrong.", says=PartFinding.OPEN)
    redecide(conn, EXAMINER)
    assert verdict(conn).verdict is Verdict.UNPROVEN


def test_a_claim_with_no_answer_decides_as_before(conn):
    before = verdict(conn, "C10")
    redecide(conn, EXAMINER)
    after = verdict(conn, "C10")
    assert (after.verdict, after.reasons) == (before.verdict, before.reasons)
    assert {p["claim_id"] for p in _log(conn, poc.PARTS_ACTION)} == {"C05"}


# ---------------------------------------------------------------- what is refused


def test_only_an_expert_decides_and_only_what_is_on_screen(conn):
    part_id = card(conn).parts[0].read.id
    for actor in ("counsel:Lee Park", "system", "expert:"):
        with pytest.raises(ReviewError):
            decide_claim_part(conn, "C05", part_id, ACCEPT, actor)
    for cid, pid in (("C05", "part:C05|" + "0" * 64), ("C10", part_id)):
        with pytest.raises(ReviewError):
            decide_claim_part(conn, cid, pid, ACCEPT, EXAMINER)
    with pytest.raises(ReviewError, match="no decision on this part"):
        decide(conn, 1, REOPEN)
    with pytest.raises(ReviewError, match="this part is open"):
        decide(conn, 2, ACCEPT)  # the page has no Accept on one
    assert not _log(conn, cs.ACCEPT_ACTION)


@pytest.mark.parametrize(
    ("kw", "reason"),
    [
        ({"says": PartFinding.SHOWN}, ""),
        ({"says": PartFinding.SHOWN}, "It is"),  # two words are no reason
        ({}, WHY),
        ({"says": PartFinding.SHOWN, "on_record": "msg:item1:Chats!950"}, WHY),  # not on the card
    ],
)
def test_an_own_finding_needs_a_reason_and_a_record_on_the_card(conn, kw, reason):
    with pytest.raises(ReviewError):
        decide(conn, 2, OWN, reason, **kw)
    assert not _log(conn, poc.OVERRULE_ACTION)


@pytest.mark.parametrize("what", ["record", "claim", "new record"])
def test_a_decision_does_not_carry_over_to_a_changed_part(conn, what):
    accept_all(conn)
    page = card(conn).parts[0].read.id
    if what == "record":
        conn.execute("UPDATE messages SET body = 'need 2 more by friday ok' WHERE id = ?", (MSG,))
    elif what == "new record":  # the search a part rests on finds one more: it is run again
        cols = [r[1] for r in conn.execute("PRAGMA table_info(messages)")]
        put = ", ".join({"id": "id || 'x'", "locator": "locator || 'x'"}.get(c, c) for c in cols)
        conn.execute(
            f"INSERT INTO messages ({', '.join(cols)}) SELECT {put} FROM messages WHERE id = ?",  # noqa: S608
            (MSG,),
        )
    else:
        set_claim_status(conn, "C05", ClaimStatus.EDITED, EXAMINER, text="Edited.")
    conn.commit()  # as another tab would leave it: a refused decision takes back only its own work
    now = card(conn)
    assert now.stopped and now.undecided == 0 and now.parts[0].decided is None
    with pytest.raises(ReviewError):
        decide_claim_part(conn, "C05", page, ACCEPT, EXAMINER)
    result = redecide(conn, EXAMINER)
    assert "C05" in result.skipped if what == "claim" else (
        verdict(conn).verdict is Verdict.UNPROVEN
    )  # fmt: skip


def test_a_decision_logged_by_nobody_who_may_counts_for_nothing(conn):
    accept_all(conn)
    raw = _log(conn, poc.OVERRULE_ACTION)[0]
    with conn:
        audit_log.append(conn, datetime.now(UTC), "system", cs.REJECT_ACTION, raw)
    assert card(conn).parts[1].decided.action is OWN


def test_the_invariants_refuse_a_verdict_by_a_part_nobody_accepted(conn, monkeypatch):
    """The second look at every verdict (core/audit/invariants.py) does not take rule 5's word."""
    accept_all(conn)
    real = rules.decide_verdict

    def forged(claim, *a, claim_parts=(), **kw):  # noqa: ANN001, ANN002, ANN003, ANN202
        out = real(claim, *a, claim_parts=claim_parts, **kw)
        for p in claim_parts:  # as if the rules had missed that nobody decided them
            p.__dict__["decisions"] = ()
        return out

    monkeypatch.setattr(rules, "decide_verdict", forged)
    with pytest.raises(InvariantViolation, match="nobody accepted"):
        redecide(conn, EXAMINER)


def test_an_override_may_go_back_to_what_the_parts_gave(conn):
    accept_all(conn)
    redecide(conn, EXAMINER)
    override_verdict(conn, "C05", Verdict.UNPROVEN, EXAMINER, "Not yet.")
    override_verdict(conn, "C05", Verdict.SUPPORTED, EXAMINER, "I looked again.")
    assert verdict(conn).supported_basis is SupportedBasis.CONFIRMED
    # a claim whose verdict rests on no part still needs supporting evidence
    with pytest.raises(ReviewError, match="supporting evidence you accepted"):
        override_verdict(conn, "C10", Verdict.SUPPORTED, EXAMINER, "I think so.")


def _good(prompt: str) -> str:
    if "[REFUSED START]" in prompt or "[data " not in prompt:
        return "{}"
    return json.dumps(ASK if "round 1 " in prompt else GOOD)


@pytest.fixture(scope="module")
def labelled(tmp_path_factory):  # noqa: ANN001, ANN201
    """C05 audited with its time row alone, naming nobody, on which the model said "complicates" of
    the record the time check computed (rule 3d'); and C10, contradicted."""
    conn = rp.build_case("case01", tmp_path_factory.mktemp("label") / "case01.db")
    _kept(conn)
    comps = _components(conn, on=False)
    build, label = comps.assumptions.build, comps.labeler.label

    class Times:
        def build(self, claim):  # noqa: ANN001, ANN202
            if claim.id != "C05":
                return build(claim)
            (a,) = [a for a in build(claim) if a.kind is AssumptionKind.TIME]
            params = a.params.model_copy(update={"person_ids": ()})
            made = assumption_id(claim.id, a.template_id, params)
            return [a.model_copy(update={"id": made, "params": params})]

    class Doubts:
        def label(self, a, cand):  # noqa: ANN001, ANN202
            said = label(a, cand)
            if a.claim_id != "C05" or cand.record_id != MSG:
                return said
            return said.model_copy(update={"stance": Stance.COMPLICATES, "quote": "need 2 more"})

    comps.assumptions, comps.labeler = Times(), Doubts()
    comps.claim_search = cs.create(conn, model=RuntimeFake(respond=_good), template=PROMPT)
    pipeline.run_audit(conn, comps, claim_ids=["C05", "C10"])
    yield conn
    conn.close()


def test_a_label_on_a_checked_time_holds_the_claim_and_never_stops_the_re_run(labelled, tmp_path):
    conn = _copy(labelled, tmp_path)
    accept_all(conn)  # the preview behind each decision decides the claim too
    redecide(conn, EXAMINER)
    v = verdict(conn)
    assert v.verdict is Verdict.UNPROVEN
    (line,) = [r for r in v.reasons if "this stands against it" in r]
    assert MSG in line and "an expert who finds it wrong dismisses it" in line
    assert verdict(conn, "C10").verdict is Verdict.CONTRADICTED  # every verdict is there
    check_report_text(render_report(conn))
    # the claim page leads to the label, and dismissing it there lets the claim stand
    get, post = _app(conn, tmp_path)
    page = get("/claim", id="C05")
    assert "this stands against it" in page
    links = {html_.unescape(x) for x in re.findall(r"href='(/evidence\?[^'#]*)", page)}
    asked = [dict(parse_qsl(x.partition("?")[2])) for x in links]
    label = next(x for x in asked if f"|{MSG}|" in x["id"])
    form = _forms(get("/evidence", **label), "/evidence/decide")[0]
    post("/evidence/decide", **form | {"answer1": "dismissed", "reason": "It is the same time."})
    post("/redecide")
    page = get("/claim", id="C05")
    assert "Supported (expert-confirmed)" in page
    conn.close()


# ---------------------------------------------------------------- the one question


def test_the_card_asks_in_the_very_words_the_rules_wait_in():
    text = Path(rules.__file__).read_text(encoding="utf-8")
    joined = re.sub(r'"\s*\n\s*f?"', "", text)
    for words in search_card._ASKS:
        assert words in joined, words


SAME_DAY = ("msg:item1:Chats!950", "fine")  # another message to the same handle, that evening


def _two_records(prompt: str) -> str:
    """C05's words on two records that nothing links, each shown."""
    if "round 1 " in prompt:
        return json.dumps({"searches": [{"search": "messages", "filters": {"text": "how much"}}]})
    parts = [
        part("On March 12, 2026, PETROV wrote"),
        part("to @northstar", "shown", (SAME_DAY,)),
        part(': "need 2 more by friday".'),
    ]
    return json.dumps({"answer": {"parts": parts}})


def test_an_expert_is_asked_once_whether_separate_records_are_one_event(tmp_path):
    conn = rp.build_case("case01", tmp_path / "case01.db")
    _kept(conn)
    _run(conn, _two_records, ["C05"])
    ids = [p.read.id for p in card(conn).parts]
    decide(conn, 1, ACCEPT)
    decide(conn, 2, ACCEPT)
    assert not card(conn).asks_same_event  # one part is undecided: that comes first
    with pytest.raises(ReviewError, match="no such question"):
        answer_same_event(conn, "C05", ids, True, EXAMINER)
    assert decide(conn, 3, ACCEPT) is False  # every part accepted, and nothing links the records
    assert card(conn).asks_same_event
    with pytest.raises(ReviewError, match="changed after the page"):
        answer_same_event(conn, "C05", ids[:2], True, EXAMINER)
    with pytest.raises(ReviewError):
        answer_same_event(conn, "C05", ids, True, "counsel:Lee Park")
    get, post = _app(conn, tmp_path)
    page = get("/claim", id="C05")
    assert "Are these records about the same event?" in page
    seen = re.search(r"name='parts' value='([^']+)'", page)[1]
    assert seen.split() == [i.rsplit("|", 1)[1] for i in ids]
    post("/claim-search/same-event", claim="C05", parts=seen, same="yes", reason="One deal.")
    page = get("/claim", id="C05")
    assert "Verdict changed on C05" in page and '<span class="said">One deal.</span>' in page
    assert "about the same event" in get("/log")
    post("/claim-search/same-event", claim="C05", parts=seen, same="no", reason="")
    assert "Verdict changed on C05" in get("/claim", id="C05")  # a later no takes it back
    # the same through the bundle
    assert answer_same_event(conn, "C05", ids, True, EXAMINER, "One deal.") is True
    redecide(conn, EXAMINER)
    assert verdict(conn).verdict is Verdict.SUPPORTED
    found = verify_bundle(_export(conn, tmp_path / "b.zip"))
    assert not failed(found), [f for f in found if f.level == FAIL]
    conn.close()


# ---------------------------------------------------------------- what a part waits for


def read(p: Pair, text: str, *parts: dict) -> tuple:
    """The parts of an answer code let through, as a re-run reads them."""
    claim = Claim(
        id="C1", paragraph_id="p", text=text, claim_type=ClaimType.EVENT,
        status=next(iter(ClaimStatus)),
    )  # fmt: skip
    reply = json.dumps({"answer": {"parts": list(parts)}})
    out, _ = cs.replay(p.conn, claim, "0" * 32, [(reply, "ok", None)])
    assert out.answer is not None, out.rounds[-1].reasons
    log = poc.Logged(
        cs.answer_entry(p.conn, out), tuple(cs.round_entry(out, r) for r in out.rounds)
    )
    return tuple(poc.Reader(p.conn).parts(claim, log)), claim, log


def test_an_account_waits_for_its_identity_link_and_no_accept_makes_one():
    p = Pair()
    m = p.message("03-04 10:00", "its otto, new phone", far=OTTO)
    asks = {
        "account": f"SMS {OTTO}",
        "person": "LIND",
        "because": f'in {m} it writes "its otto, new phone"',
    }
    from tests.test_claim_search_checks import part as made

    text = "LIND wrote to QUILL on March 4, 2026."
    (one,), claim, log = read(p, text, made(text, "confirm", (m, "its otto"), confirm=asks))
    assert one.finding is PartFinding.CONFIRM and one.confirm.held_by is None and not one.problems
    p.conn.execute(
        "INSERT INTO identity_links VALUES ('link:otto', ?, 'person:otto', 'confirmed',"
        " 'confirmed', 'b', 'expert:T', '2026-05-01T12:00:00Z')",
        (one.confirm.subject,),
    )
    (now,) = poc.Reader(p.conn).parts(claim, log)
    assert now.id == one.id and now.confirm.held_by == "link:otto" and not now.untied_people


def test_a_time_waits_for_the_zone_an_expert_gives_the_phone():
    from core.review.actions import set_device_zone
    from tests.test_claim_search_named import IDA

    p = Pair(None)
    p.zone = "UTC"
    says = "its 9pm here and still light"
    at = p.on_second("03-05 02:00", says, out=True, far=IDA)
    m = (p.on_second("03-05 15:00", "is the tide in", out=False, far=IDA), "is the tide in")
    head, tail = "At 10:00 a.m. on March 5, 2026,", 'ADEYEMI received "is the tide in."'
    asks = {"phone": "p2", "zone": "America/New_York", "because": f"{at} was sent from there"}
    (when, _), claim, log = read(
        p, f"{head} {tail}", part(head, "confirm", (m,), confirm=asks), part(tail, "shown", (m,))
    )
    assert when.finding is PartFinding.CONFIRM and when.confirm.held_by is None
    assert not when.problems
    set_device_zone(p.conn, "dev:p2", "America/New_York", EXAMINER)
    held, _ = poc.Reader(p.conn).parts(claim, log)
    assert held.id == when.id and held.confirm.held_by.startswith("audit log entry ")
    assert not held.problems and not held.zones_unknown
    set_device_zone(p.conn, "dev:p2", "America/Chicago", EXAMINER)  # not the zone it names
    other, _ = poc.Reader(p.conn).parts(claim, log)
    assert other.confirm.held_by is None


# ---------------------------------------------------------------- the page, the log, the report


def _app(conn, folder: Path):  # noqa: ANN001, ANN202
    from ui.app import App, Request

    db = folder / "shown.db"
    copy = sqlite3.connect(db)
    conn.backup(copy)
    copy.close()
    app = App(db, "Dana Reyes", 8765, model_check=None)
    host = {"host": "127.0.0.1:8765"}

    def get(path: str, **q: str) -> str:
        return app.handle(Request("GET", path, q, dict(host))).body.decode()

    def post(path: str, by_hand: bool = False, **f: str) -> None:
        form = {"token": app.token, "next": "/claim?id=C05", **f}
        form = form if by_hand else drawn_now(app, path, form)
        app.handle(Request("POST", path, {}, dict(host), form))

    return get, post


def _parts_on(page: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"name='part' value='([^']+)'", page)))


def test_the_page_takes_every_decision_and_re_runs_the_verdicts_when_one_changes(conn, tmp_path):
    get, post = _app(conn, tmp_path)
    page = get("/claim", id="C05")
    one, two, three = _parts_on(page)
    post("/claim-search/decide", claim="C05", part=one, decision="accept", reason="")
    page = get("/claim", id="C05")
    assert "The verdict stays as it is. 2 parts of this claim left to decide." in page
    assert "Re-run verdicts" not in page.split("id='claim-search'")[0]
    post("/claim-search/decide", claim="C05", part=three, decision="accept", reason="")
    post("/claim-search/decide", claim="C05", part=two, decision="overrule", says="shown",
         on_record=MSG, reason="A guilty man wrote to that handle.")  # fmt: skip
    page = get("/claim", id="C05")
    assert "Verdict changed on C05" in page and "Supported" in page
    assert '<span class="said">A guilty man wrote to that handle.</span>' in page
    assert "Not tested" not in page
    log = re.sub(r"<[^>]+>", "", get("/log"))
    assert "Decided part 2 of what the claim search proposed for" in log
    assert "Their own finding: the records show it." in log
    assert "The verdict re-run read 3 parts of" in log
    post("/claim-search/decide", claim="C05", part=two, decision="reopen", reason="")
    page = get("/claim", id="C05")
    assert "Taken back" in page and "Verdict changed on C05" in page


# A page stays open while its claim changes in another tab. Its forms then ask about something that
# is no longer there, so a press records nothing (core/review/as_shown.py).
OLD = "changed after the page opened. Read it as it stands now, then decide"


def _forms(page: str, path: str, **has: str) -> list[dict[str, str]]:
    """What each form of the page that goes there would send, untouched."""
    sent = [f["sends"] for f in _Reader(page).forms if f["action"] == path]
    return [f for f in sent if has.items() <= f.items()]


def _decisions(db: Path) -> list[str]:
    """What the log holds of an expert's decisions on the parts, in order."""
    with closing(sqlite3.connect(db)) as c:
        rows = c.execute("SELECT action FROM audit_log ORDER BY seq").fetchall()
    return [a for (a,) in rows if a in poc.DECISIONS or a == poc.SAME_EVENT_ACTION]


@pytest.mark.parametrize("since", ["another decision on it", "the claim was overridden"])
def test_an_old_page_decides_no_part_that_it_does_not_show_as_it_stands(conn, tmp_path, since):
    get, post = _app(conn, tmp_path)
    db, path = tmp_path / "shown.db", "/claim-search/decide"
    page = get("/claim", id="C05")
    one, two, _ = _parts_on(page)
    old, other = _forms(page, path, part=one)[0], _forms(page, path, part=two)[0]
    if since == "another decision on it":
        post(path, **old | {"decision": "reject", "reason": "Another person wrote it."})
    else:
        (signs,) = _forms(page, "/verdict", action="override")
        post("/verdict", **signs | {"verdict": "contradicted", "note": "My own reading."})
    was = _decisions(db)
    post(path, **old | {"decision": "accept"})
    page = get("/claim", id="C05")
    assert f"decision on this part {OLD}" in page and _decisions(db) == was
    # the page as it stands now decides
    post(path, **_forms(page, path, part=one)[0] | {"decision": "accept"})
    assert _decisions(db) == [*was, cs.ACCEPT_ACTION]
    # a decision on one part, which moves no verdict, says nothing against a press on the next
    if since == "another decision on it":
        post(path, **other | {"decision": "overrule", "says": "open", "reason": "It is not clear."})
        assert _decisions(db) == [*was, cs.ACCEPT_ACTION, poc.OVERRULE_ACTION]


def test_an_old_page_answers_no_question_that_was_answered_since(tmp_path):
    conn = rp.build_case("case01", tmp_path / "case01.db")
    _kept(conn)
    _run(conn, _two_records, ["C05"])
    for n in (1, 2, 3):
        decide(conn, n, ACCEPT)
    get, post = _app(conn, tmp_path)
    conn.close()
    db, path = tmp_path / "shown.db", "/claim-search/same-event"
    (old,) = _forms(get("/claim", id="C05"), path)
    post(path, **old | {"same": "no", "reason": "Two days apart."})
    was = _decisions(db)
    post(path, **old | {"same": "yes"})
    page = get("/claim", id="C05")
    assert f"the answer to this question {OLD}" in page and _decisions(db) == was
    post(path, **_forms(page, path)[0] | {"same": "yes"})
    assert _decisions(db) == [*was, poc.SAME_EVENT_ACTION]
    assert "Verdict changed on C05" in get("/claim", id="C05")


def test_every_form_of_the_card_says_what_its_page_showed(conn, tmp_path):
    get, post = _app(conn, tmp_path)
    db, path = tmp_path / "shown.db", "/claim-search/decide"
    forms = _forms(get("/claim", id="C05"), path)
    assert len(forms) == 5 and all(f.get("seen") for f in forms)  # two parts shown, one open
    was = _decisions(db)
    for f in forms:  # one that does not say it records nothing
        f.pop("seen")
        post(path, by_hand=True, **f | {"decision": "accept"})
    assert _decisions(db) == was


def test_a_new_audit_that_keeps_the_decisions_says_its_verdict_did_not_read_them(tmp_path):
    """A full audit asks the search again and decides before the rules see the parts: the claim
    says so and waits for a re-run, instead of standing Unproven as if up to date."""
    conn = rp.build_case("case01", tmp_path / "again.db")
    _kept(conn)
    _run(conn)
    assert not status.claim_state(conn, "C05").stale  # nothing decided yet
    decide(conn, 1, ACCEPT)
    _run(conn)
    assert not status.claim_state(conn, "C05").stale  # two parts nobody decided
    accept_all(conn)
    _run(conn)
    st = status.claim_state(conn, "C05")
    assert card(conn).undecided == 0 and verdict(conn).verdict is Verdict.UNPROVEN
    assert st.stale and st.parts_unread
    assert (4, status.PARTS_UNREAD) in st.needs()
    get, _ = _app(conn, tmp_path)
    assert "did not read what was decided on its parts" in get("/report")
    assert "Waits on a re-run" in get("/") + get("/claims")
    redecide(conn, EXAMINER)
    st = status.claim_state(conn, "C05")
    assert verdict(conn).verdict is Verdict.SUPPORTED and not st.stale and not st.parts_unread
    decide(conn, 1, REJECT)
    _run(conn)
    assert not status.claim_state(conn, "C05").stale  # a rejected part settles nothing
    conn.close()


def test_the_card_says_where_to_settle_what_a_part_waits_for():
    from ui.pages import _part_waits

    p = Pair()
    m = p.message("03-04 10:00", "its otto, new phone", far=OTTO)
    from tests.test_claim_search_checks import part as made

    asks = {"account": f"SMS {OTTO}", "person": "LIND", "because": f'in {m} "its otto, new phone"'}
    text = "LIND wrote to QUILL on March 4, 2026."
    (one,), *_ = read(p, text, made(text, "confirm", (m, "its otto"), confirm=asks))
    said = "".join(_part_waits(p.conn, one))
    assert "confirm whose account it is" in said and "/identities" in said


def test_the_report_lists_each_part_with_its_record_and_who_decided_it(conn):
    accept_all(conn)
    redecide(conn, EXAMINER)
    html = render_report(conn)
    check_report_text(html)
    table = html.split("The parts of the claim this verdict rests on", 1)[1].split("</table>")[0]
    assert table.count("Expert accepted") == 2 and "Expert's own finding" in table.replace(
        "&#x27;", "'"
    )
    assert MSG in table and f'<span class="said">{WHY}</span>' in table and "confirmed" in table


def test_the_report_gives_a_parts_own_finding_and_the_record_the_expert_named(conn):
    accept_all(conn)
    redecide(conn, EXAMINER)
    override_verdict(conn, "C05", Verdict.CONTRADICTED, EXAMINER, "My own reading of it.")
    html = render_report(conn)
    table = html.split("The parts of the claim this verdict rests on", 1)[1].split("</table>")[0]
    # an override changes the verdict, not what was found on a part
    assert table.count("<td>shown<br>") == 3 and "<td>differs<br>" not in table
    assert "named by the expert: " in table and "no record" not in table
    assert "rests on the expert's own word" in html_.unescape(html)


def test_a_decision_taken_back_on_a_part_the_verdict_cites_makes_it_out_of_date(conn):
    decide(conn, 1, OWN, "It was sent the day after.", says=PartFinding.DIFFERS)
    decide(conn, 3, OWN, "The words are not the same.", says=PartFinding.DIFFERS)
    redecide(conn, EXAMINER)
    assert len(verdict(conn).cited_part_ids) == 2
    assert not status.claim_state(conn, "C05").stale
    assert decide(conn, 3, REOPEN) is True  # still contradicted, by the other part alone
    assert status.claim_state(conn, "C05").stale
    redecide(conn, EXAMINER)
    assert len(verdict(conn).cited_part_ids) == 1
    assert not status.claim_state(conn, "C05").stale


def test_a_part_that_changed_after_its_decision_asks_for_a_new_one(conn, tmp_path):
    asks = "This part needs a new decision."
    decide(conn, 3, ACCEPT)
    (was,) = _log(conn, cs.ACCEPT_ACTION)
    # as an Accept of the first part before what it waits for changed: its id was another one then
    was |= {"part_id": "part:C05|" + "0" * 64, "words": card(conn).parts[0].part.words}
    audit_log.append(conn, datetime.now(UTC), EXAMINER, cs.ACCEPT_ACTION, was)
    conn.commit()
    get, _ = _app(conn, tmp_path)
    assert get("/claim", id="C05").count(asks) == 1
    decide(conn, 1, ACCEPT)
    assert not any(p.outdated for p in card(conn).parts)


def test_a_searchs_words_and_an_experts_reason_never_read_as_mabillons():
    from core.report.fmt import e
    from core.report.why import reason_html

    for reason in (
        "Rule 5: an expert (X) says on their own word that 'a' is shown. The expert's reason: "
        '"He is guilty."',
        "Rule 5b: 'a': rests on msg:1; 3 found by the search messages (text deleted) (accepted by "
        "an expert).",
        "Rule 5b: 'a': rests on msg:1; 3 found by the search messages (text he; was deleted); 1 "
        "found by the search calls (no filter) (accepted by an expert).",
        "Rule 5: the claim search's answer does not count: 'a': the record says 'it was deleted'.",
    ):
        check_report_text(reason_html(e, reason))
        with pytest.raises(InvariantViolation):
            check_report_text(e(reason))


# ---------------------------------------------------------------- the bundle


@pytest.mark.parametrize("include", ["all", None, ["records"], ["records", "prompts"]])
def test_a_bundle_gives_the_verdict_again_from_the_logged_parts(conn, tmp_path, include):
    accept_all(conn)
    redecide(conn, EXAMINER)
    path = _export(conn, tmp_path / "b.zip", include=include)
    found = verify_bundle(path)
    assert not failed(found), [f for f in found if f.level == FAIL]
    (built,) = [f for f in found if f.check == "claim parts"]
    assert built.level == (NOTE if include is None else PASS)
    messages = zipfile.ZipFile(path).read("tables/messages.jsonl").decode()
    assert MSG in messages


def test_forged_parts_fail(audited, tmp_path):
    from core.bundle import verify as v

    def checks(c) -> list:  # noqa: ANN001
        out = v._Out()
        v._verdicts(c, pipeline.view_run(c), {"scope": v.export.FULL}, out)
        return out.items

    def parts(c) -> list[dict]:  # noqa: ANN001
        return _log(c, poc.PARTS_ACTION)[0]["parts"]

    def drop(c) -> None:  # noqa: ANN001
        c.execute("DELETE FROM audit_log WHERE action = ?", (poc.PARTS_ACTION,))

    def edited(c, **change) -> None:  # noqa: ANN001
        first, *rest = parts(c)
        _forge(c, poc.PARTS_ACTION, parts=[{**first, **change}, *rest])

    for i, edit in enumerate(
        (
            drop,
            lambda c: _forge(c, poc.PARTS_ACTION, parts=parts(c)[:2]),
            lambda c: edited(c, words="other words"),
            lambda c: edited(c, untied_people=["PETROV"]),
            lambda c: edited(c, problems=["x"]),
            lambda c: c.execute("DELETE FROM audit_log WHERE action = ?", (poc.OVERRULE_ACTION,)),
            lambda c: c.execute("UPDATE messages SET body = 'no' WHERE id = ?", (MSG,)),
        )
    ):
        folder = tmp_path / str(i)
        folder.mkdir()
        c = _copy(audited, folder)
        accept_all(c)
        redecide(c, EXAMINER)
        assert not failed(checks(c)), checks(c)
        for (name,) in c.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'audit_log'"
        ).fetchall():
            c.execute(f'DROP TRIGGER "{name}"')
        edit(c)
        assert failed(checks(c)), i
        c.close()


MINE = (MSG, "need 2 more by friday")


def _unread_records(prompt: str) -> str:
    """C05 in parts that rest on records nothing else in the case cites."""
    if "round 1 " in prompt:
        return json.dumps({"searches": [{"search": "messages", "filters": {"text": "how much"}}]})
    parts = [
        part("On March 12, 2026, PETROV wrote", "shown", (MINE, SAME_DAY)),
        part("to @northstar", "shown", (SAME_DAY,)),
        part(': "need 2 more by friday".'),
    ]
    return json.dumps({"answer": {"parts": parts}})


def test_an_export_says_which_parts_nobody_accepted_go_out_with_it(tmp_path):
    from core.bundle import export

    conn = rp.build_case("case01", tmp_path / "case01.db")
    _kept(conn)
    before = export.preview(conn, ())
    assert "claim search" not in before
    _run(conn, _unread_records, ["C05"])
    decide(conn, 1, REJECT, "Another message.")
    assert "holds 1 decision(s) on parts of claims that no verdict" in export.preview(conn, ())
    redecide(conn, EXAMINER)
    counts = "0 accepted, 1 rejected, 0 settled by an expert's own finding, 2 not decided."
    told = (
        "Whether anybody accepted them or not, the bundle holds the parts of 1 claim(s) the claim "
        "search answered, with the text of the records they cite: " + counts
    )
    assert told in export.preview(conn, ())
    path = _export(conn, tmp_path / "scoped.zip", [])
    assert not failed(verify_bundle(path))
    with zipfile.ZipFile(path) as zf:
        method, rows = zf.read("METHOD.md").decode(), zf.read("tables/messages.jsonl").decode()
        report = zf.read("report.html").decode()
    assert told in method
    cited = {r for (r,) in conn.execute("SELECT record_id FROM evidence_items")}
    rid, text = SAME_DAY
    assert rid not in cited and f'"{rid}"' in rows and text in rows
    # the report prints only the parts a verdict rests on, and does not call the others left out
    assert not re.search(rf"\b{text}\b", report)
    assert "records that no verdict or part of a claim here cites" in report
    # a decision after the re-run that moves no verdict still shows in the counts
    decide(conn, 2, REJECT, "Not that one.")
    assert "2 rejected" in export.preview(conn, ()) and "1 not decided" in export.preview(conn, ())
    full = _export(conn, tmp_path / "full.zip")
    assert not failed(verify_bundle(full))
    with zipfile.ZipFile(full) as zf:
        assert "2 rejected" in zf.read("METHOD.md").decode()
    conn.close()
