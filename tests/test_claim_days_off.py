"""The days call (core/claims/days.py) is switched off in the app: the government document is never
sent whole, and a claim whose paragraph writes no date gets none from an earlier one."""

from __future__ import annotations

import json

from core.casework import jobs
from core.claims import days
from core.db import connect
from tests.test_claim_days import CALL, SENT, _answer
from tests.test_claim_days_long import CLAIM, Api, _run, _store, as_shipped  # noqa: F401 - a fixture
from ui import setup_claims


def test_the_app_sends_no_document_whole_and_takes_no_day(as_shipped):  # noqa: F811
    assert days.ON is False
    _store(as_shipped, [SENT, CALL])
    api = Api(json.dumps({"days": [_answer(2, 1, "May 4, 2026")]}))
    job = _run(as_shipped, api)
    assert (job.state, job.done, api.asked) == ("done", 2, 0)
    # one request for each paragraph, and the date of the first is in no other
    assert [(SENT in p, CALL in p) for p in api.prompts] == [(True, False), (False, True)]
    assert "May 4" not in api.prompts[1]
    # the end of the proposal does not speak of a model that was never asked
    assert jobs.NO_DAYS not in job.message and jobs.LONG_DAYS not in job.message
    conn = connect(as_shipped)
    ((claim, text),) = conn.execute("SELECT id, text FROM claims").fetchall()
    assert text == CLAIM and "May" not in CLAIM
    # Set up says that it has none, and names the last date before it for the examiner to check
    said = setup_claims._open_ends(setup_claims.read(conn), claim)
    assert "No date in this claim or its paragraph. The last date before it may be another" in said
    assert not conn.execute(
        "SELECT 1 FROM model_runs WHERE purpose = ?", (days.PURPOSE,)
    ).fetchall()
