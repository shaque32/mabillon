"""The days call (core/claims/days.py) sends the whole document, so its answer is stored as soon as
it comes: a cloud model that stops at the paragraph after it does not make the case send and pay
for the document again."""

from __future__ import annotations

import json

import pytest

from core.casework import jobs
from core.claims import days, extract
from core.claims.propose import load_paragraphs, propose_claims
from core.db import connect
from core.llm import cloud
from tests.test_claim_days import CALL, SENT, _answer
from tests.test_claim_days_long import CLAIM, _run, _store, as_shipped, case  # noqa: F401 - fixtures
from tests.test_cloud import FakeCloud

DAY = json.dumps({"days": [_answer(3, 1, "May 4, 2026"), _answer(2, 1, "May 9, 2026")]})
DOC = [SENT, "He left right before the deposit.", CALL]
DOWN = cloud.CloudError("no credit", sticky=True)


class Api(FakeCloud):
    """Counts the days calls; `claims` says how each claims call ends, in order, then all answer."""

    def __init__(self, claims: list[object], on_days: list[object] | None = None) -> None:
        super().__init__([])
        self.on_claims, self.on_days = claims, on_days or []
        self.documents = 0

    def generate_json(self, prompt, schema, params=None):  # noqa: ANN001, ANN201
        if prompt.startswith("Days."):
            self.documents += 1
            reply = self.on_days.pop(0) if self.on_days else DAY
        else:
            claim = {"text": CLAIM, "claim_type": "communication", "span": "ROSS called VANN"}
            answer = json.dumps({"claims": [claim] if CALL in prompt else []})
            reply = self.on_claims.pop(0) if self.on_claims else answer
        self.replies = [reply]
        return super().generate_json(prompt, schema, params)


def _rows(db, sql):
    conn = connect(db)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def _calls(db):
    return _rows(
        db,
        "SELECT r.purpose, c.model_run_id, c.outcome, c.raw_output FROM model_calls c"
        " JOIN model_runs r ON r.id = c.model_run_id ORDER BY c.at_utc, c.id",
    )


@pytest.mark.parametrize("stops", [1, 2, 3])
def test_the_document_is_sent_once_however_often_the_paragraph_after_it_fails(case, stops):  # noqa: F811
    _store(case, DOC)
    api = Api([DOWN] * stops)
    for _ in range(stops):
        assert _run(case, api).state == "failed"
    kept = [c for c in _calls(case) if c[0] == days.PURPOSE]
    assert kept and all(c[2:] == ("ok", DAY) for c in kept)

    assert _run(case, api).state == "done"
    assert api.documents == 1
    # the claim got its day, and the entry says which paragraph it came from and what was not kept
    entry = json.loads(
        _rows(
            case,
            "SELECT payload_json FROM audit_log WHERE action = 'claims.proposed'"
            " ORDER BY seq DESC LIMIT 1",
        )[0][0]
    )
    assert [p["day"] for p in entry["places"]] == ["May 4, 2026"]
    first = json.loads(
        _rows(
            case,
            "SELECT payload_json FROM audit_log WHERE action = 'claims.proposed'"
            " ORDER BY seq LIMIT 1",
        )[0][0]
    )
    assert [d["reason"] for d in first["days_not_kept"]] == [
        "date not written in the earlier paragraph"
    ]


def test_the_answer_is_stored_with_its_own_run_and_its_send_is_logged(case):  # noqa: F811
    _store(case, DOC)
    _run(case, Api([DOWN]))
    ((purpose, run_id, _, raw),) = _calls(case)
    assert purpose == days.PURPOSE and run_id.startswith("mr:claim days:")
    log = [
        (a, json.loads(p))
        for a, p in _rows(case, "SELECT action, payload_json FROM audit_log ORDER BY seq")
    ]
    sent = [p for a, p in log if a == "cloud.sent" and "Days." in json.dumps(p["request"])]
    got = [p for a, p in log if a == "cloud.received"]
    from core.audit._local_model import raw_sha256

    assert len(sent) == 1
    assert [p["raw_sha256"] for p in got] == [raw_sha256(raw)]
    assert not [a for a, _ in log if a == "claims.proposed"]  # nothing was proposed


def test_a_days_call_that_itself_stopped_is_asked_again(case):  # noqa: F811
    _store(case, DOC)
    api = Api([], on_days=[DOWN])
    assert _run(case, api).state == "failed"
    assert _calls(case) == []
    assert _run(case, api).state == "done" and api.documents == 2


def test_an_unusable_days_answer_is_asked_again_only_when_claims_are_proposed_again(case):  # noqa: F811
    """As for every cloud job, an answer code could not read is not reused."""
    _store(case, DOC)
    api = Api([None, DOWN], on_days=["not json"])
    api.on_claims[0] = json.dumps({"claims": []})
    job = _run(case, api)
    assert job.state == "failed" and api.documents == 1  # one call, though two paragraphs were read
    assert _run(case, api).state == "done" and api.documents == 2
    assert jobs.NO_DAYS not in job.message


def test_all_paragraphs_at_once_keep_the_answer_too(case):  # noqa: F811
    """The command line proposes every paragraph in one call."""
    from core.audit._llm_json import CloudPaused

    _store(case, DOC)
    api = Api([DOWN])
    conn = connect(case)
    with pytest.raises(CloudPaused):
        propose_claims(conn, extract.create(conn, cloud_model=api), load_paragraphs(conn))
    r = propose_claims(conn, extract.create(conn, cloud_model=api), load_paragraphs(conn))
    assert api.documents == 1 and [c.text for c in r.claims] == [CLAIM]
