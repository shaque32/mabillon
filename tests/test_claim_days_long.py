"""A document too long for the days call (core/claims/days.py): its claims are still proposed,
without days, and the end of the proposal says so. Nothing about its length can stop it."""

from __future__ import annotations

import json

import pytest

from core.audit._llm_json import CloudPaused, load_prompt
from core.casework import jobs
from core.claims import days, extract
from core.db import apply_schema, connect
from core.llm import cloud
from tests.test_claim_days import CALL, PROMPT, SENT, _answer
from tests.test_claim_pointers import _doc
from tests.test_cloud import FakeClient, FakeCloud

FILLER = "VANN kept the receipts in a drawer at the shop. " * 54  # about one page
CLAIM = "At 3:40 p.m., ROSS called VANN."
TOO_LONG = "prompt is too long: 1204511 tokens > 1000000 maximum"


@pytest.fixture
def as_shipped(tmp_path, monkeypatch):
    """A case with every prompt there, and the days switch as the app has it."""
    for name, text in {
        "claims.md": "Claims.\n{paragraph}\n{place}",
        "claim_days.md": PROMPT,
    }.items():
        (tmp_path / name).write_text(f"<!-- prompt starts -->\n{text}", encoding="utf-8")
    monkeypatch.setattr(extract, "load_prompt", lambda name, d=tmp_path: load_prompt(name, d))
    monkeypatch.setattr(days, "PROMPTS_DIR", tmp_path)
    return tmp_path / "case.db"


@pytest.fixture
def case(as_shipped, monkeypatch):
    monkeypatch.setattr(days, "ON", True)
    return as_shipped


def _store(db, texts):
    conn = connect(db)
    apply_schema(conn)
    conn.execute("PRAGMA foreign_keys = OFF")  # paragraphs without a full govdoc row
    conn.executemany(
        "INSERT INTO govdoc_paragraphs (id, govdoc_id, page, para_no, label, char_start,"
        " char_end, text, ocr) VALUES (?, 'gd1', ?, ?, ?, 0, ?, ?, 0)",
        [(f"para:gd1:{i}", i, i, str(i), len(t), t) for i, t in enumerate(texts, 1)],
    )
    conn.commit()
    conn.close()


def _run(db, model):
    job = jobs.Job("propose", db)
    jobs.propose_job(extractor_for=lambda c: extract.create(c, cloud_model=model))(job)
    return job


class Api(FakeCloud):
    """Proposes one claim from CALL and none elsewhere; the days call gets `on_days`."""

    def __init__(self, on_days: object) -> None:
        super().__init__([])
        self.on_days, self.asked = on_days, 0

    def generate_json(self, prompt, schema, params=None):  # noqa: ANN001, ANN201
        if prompt.startswith("Days."):
            self.asked += 1
            self.replies = [self.on_days]
        else:
            claim = {"text": CLAIM, "claim_type": "communication", "span": "ROSS called VANN"}
            self.replies = [json.dumps({"claims": [claim] if CALL in prompt else []})]
        return super().generate_json(prompt, schema, params)


def test_a_thousand_pages_get_their_claims_without_days(case):
    _store(case, [SENT, *(f"{i}. {FILLER}" for i in range(998)), CALL])
    api = Api(cloud.CloudError(TOO_LONG, sticky=True, too_large=True))
    job = _run(case, api)
    assert (job.state, job.done) == ("done", 1000)
    assert api.asked == 0 and len(api.prompts) == 1000  # never sent: code measured it first
    assert job.message.startswith("The AI on this computer proposed 1 claim from 1,000 paragraphs.")
    assert jobs.LONG_DAYS in job.message and jobs.NO_DAYS not in job.message


def test_too_many_undated_paragraphs_for_one_answer_are_not_asked_about(case):
    api = Api(json.dumps({"days": []}))
    _store(case, [SENT, *(f"{i}. He called." for i in range(days.MAX_UNDATED + 1))])
    assert jobs.LONG_DAYS in _run(case, api).message
    assert api.asked == 0


def test_the_api_calling_it_too_long_fails_the_days_and_not_the_proposal(case):
    _store(case, [SENT, CALL])
    api = Api(cloud.CloudError(TOO_LONG, sticky=True, too_large=True))
    job = _run(case, api)
    assert job.state == "done" and api.asked == 1
    assert jobs.LONG_DAYS in job.message


def test_any_other_failure_of_the_days_call_still_stops_the_proposal(case):
    _store(case, [SENT, CALL])
    job = _run(case, Api(cloud.CloudError("no network", sticky=True)))
    assert job.state == "failed" and "stopped answering" in job.message


class _ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status


@pytest.mark.parametrize(
    ("status", "message", "too_large"),
    [
        (413, "Request exceeds the maximum size", True),
        (400, f"Error code: 400 - {TOO_LONG}", True),
        (400, "Your credit balance is too low", False),
        (400, "You have reached your specified API usage limits", False),
        (401, "invalid x-api-key", False),
        (429, "prompt is too long for your rate limit", False),
        (500, "Internal server error", False),
    ],
)
def test_only_the_requests_own_size_counts_as_too_large(status, message, too_large):
    client = FakeClient(_ApiError(status, message))
    model = cloud.ClaudeModel(cloud.CloudConfig(api_key="sk-ant-test"), client=client)
    with pytest.raises(cloud.CloudError) as e:
        model.generate_json("p", {"type": "object"})
    assert e.value.sticky and e.value.too_large is too_large


def test_every_other_job_still_pauses_on_a_request_that_is_too_large(tmp_path):
    from core.audit._local_model import open_job_run

    model = FakeCloud([cloud.CloudError(TOO_LONG, sticky=True, too_large=True)])
    run = open_job_run(connect(tmp_path / "c.db"), "stance", "p", cloud_model=model)
    with pytest.raises(CloudPaused):
        run.port.generate("p", {"type": "object"})


def test_an_answer_with_three_hundred_days_is_read(case):
    """170 characters a day is past the 20,000 every other job's answer may hold."""
    n = 300
    call = CALL.replace("ten minutes before", "right before")  # lengths are added up
    rows = [SENT, *(f"{i}. {call}" for i in range(n))]
    long_tie = call.removeprefix("At 3:40 p.m., ")
    answer = json.dumps({"days": [_answer(i, 1, "May 4, 2026", long_tie) for i in range(2, n + 2)]})
    assert len(answer) > 20_000
    doc = _doc([(str(i), t) for i, t in enumerate(rows, 1)])
    _store(case, rows)
    conn = connect(case)
    finder = days.create(conn, cloud_model=FakeCloud([answer]))
    assert all(finder.day(p, doc) for p in doc[1:]) and not finder.failed


def test_the_days_call_waits_long_enough_for_its_longest_answer(case, monkeypatch):
    """16,000 answer tokens took about 160 seconds at the speed of the 2026-12-22 run, past the
    two minutes every other call gets; it would be sent three times and stop the proposal."""
    made = []
    monkeypatch.setattr(cloud, "ClaudeModel", lambda cfg, **kw: made.append(kw) or FakeCloud([]))
    days.create(connect(case), cloud=cloud.CloudConfig(api_key="sk-ant-test"))
    assert made == [{"timeout": days.TIMEOUT_SECONDS}] and days.TIMEOUT_SECONDS >= 600
    monkeypatch.undo()
    model = cloud.ClaudeModel(cloud.CloudConfig(api_key="sk-ant-test"), timeout=600.0)
    assert model._get_client().timeout == 600.0
    assert model.request("p", {}) == cloud.ClaudeModel(model.cfg).request("p", {})
