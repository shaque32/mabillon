"""The whole-document reader in the app (core/claims/whole/job.py): when it runs at all, what a
proposal stores and logs, how it goes on after a stop, and what the claims step then shows. The
readers are those of test_whole_reading.py; no model runs and nothing is sent."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from core.audit._llm_json import CloudPaused
from core.casework import jobs
from core.claims import extract
from core.claims.left_out import Proposals, left_out, retyped, why_alone
from core.claims.whole import job as whole
from core.claims.whole import requests
from core.claims.whole.halves import Whole
from core.claims.whole.requests import PROMPTS
from core.claims.whole.schemas import SCHEMAS
from core.db import apply_schema, connect
from core.llm import cloud
from core.pipeline import claim_digest
from core.review import audit_log
from tests.test_claim_days_long import _store
from tests.test_cloud import FakeCloud
from tests.test_whole_reading import CALLED, GAVE, RIGHT, TEXTS, Readers, row
from ui.setup_claims import _claim_marks

MODEL = "claude-opus-5-6"  # the one the reader was measured on


class Api(FakeCloud):
    """The cloud model, answering as the readers do; down before the call number `down`."""

    def __init__(self, readers: Readers, down: int | None = None) -> None:
        super().__init__([], name=MODEL)
        self.readers, self.down, self.calls = readers, down, 0

    def generate_json(self, prompt, schema, params=None):  # noqa: ANN001, ANN201
        self.calls += 1
        if self.calls == self.down:
            raise CloudPaused("the service is down")
        kind = next(k for k, s in SCHEMAS.items() if s == schema)
        turn = {"write": 1, "check": 3}.get(kind, 2)
        self.replies = [json.dumps(self.readers.answer(f"{turn}-{kind}-1", prompt))]
        return super().generate_json(prompt, schema, params)


@pytest.fixture
def db(tmp_path):
    _store(tmp_path / "case.db", TEXTS)
    return tmp_path / "case.db"


def propose(db, model, before=lambda job: None) -> jobs.Job:
    job = jobs.Job("propose", db, cloud=True)
    before(job)
    jobs.propose_job(extractor_for=lambda c: extract.create(c, cloud_model=model))(job)
    return job


def entry(conn) -> dict:
    sql = "SELECT payload_json FROM audit_log WHERE action = 'claims.proposed' ORDER BY seq DESC"
    return json.loads(conn.execute(sql).fetchone()[0])


# ---------------------------------------------------------------- when it runs


# What Arsh signed on 2026-12-31 (paid-5-6/TO_SIGN.md): the texts the paid check ran on.
SIGNED = {
    "alone.md": "6ef5a41347cbdb135adb0640e360a1130abc81082b2f849045a4ba3b076b9792",
    "check.md": "c4abbb49dfa1c6fc33cf3b0225597ca9e6fc2d77cbb77d51a4fd851d1d61dd10",
    "facts.md": "d3a0d609bc0082564f0b680b07c7c7ced9690820eb8743300a594b1751bdb186",
    "faults.md": "53232fb70d0065117c6fb70fc60c1373cd6f9d3d0676bb8c0ccf701fc9a70cb5",
    "gaps.md": "b5efb26cdf50d1a4d73c352ce925c771bb1aa2e5e61414d33280206a405f1abd",
    "list.md": "85ad31d0ab93276adeb00c43c459736b5b8359d2ec28196a10434101e642ae31",
    "rules.md": "43157480509b0c184505a9b4b4bf69f68062b8eb1ae69beecd545c391de7c9c4",
    "write.md": "b5b6abe3fc710dfd790c8ea9989e27f32f162485029a4c93dc2af4b43ae94c55",
}


def test_the_prompts_are_the_signed_ones():
    there = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in PROMPTS.glob("*.md")}
    assert there == SIGNED


def test_the_app_reads_whole_only_on_the_model_it_was_measured_on(tmp_path):
    """No other model's reading was measured, so such a case keeps the paragraph reader."""
    conn = connect(tmp_path / "c.db")
    apply_schema(conn)
    assert extract.create(conn, cloud_model=FakeCloud([], name=MODEL)).whole is not None
    assert whole.create(conn, cloud=cloud.CloudConfig("sk-ant-x", MODEL)) is not None
    assert extract.create(conn, cloud_model=FakeCloud([])).whole is None  # Opus 5.5
    assert whole.create(conn, cloud=cloud.CloudConfig("sk-ant-x", "claude-opus-5-5")) is None
    assert whole.create(conn) is None  # a case on the model of this computer


def test_it_needs_its_signed_prompts(tmp_path, monkeypatch):
    conn = connect(tmp_path / "c.db")
    apply_schema(conn)
    monkeypatch.setattr(requests, "PROMPTS", tmp_path)
    assert whole.create(conn, cloud_model=FakeCloud([], name=MODEL)) is None


def test_its_answers_get_the_room_and_the_time_they_need(tmp_path, monkeypatch):
    made = []

    class Model(FakeCloud):
        def __init__(self, cfg, **limits):  # noqa: ANN001, ANN003
            super().__init__([])
            made.append(limits)

    monkeypatch.setattr(cloud, "ClaudeModel", Model)
    conn = connect(tmp_path / "c.db")
    apply_schema(conn)
    whole.create(conn, cloud=SimpleNamespace(model=MODEL))
    assert made == [{"timeout": whole.TIMEOUT_SECONDS, "max_tokens": whole.MAX_TOKENS}] * 5
    assert cloud.CloudParams("m", "medium").max_tokens == 16_000  # every other job as before


# ---------------------------------------------------------------- the schemas


def objects(x):
    if isinstance(x, dict):
        if x.get("type") == "object":
            yield x
        for v in x.values():
            yield from objects(v)
    elif isinstance(x, list):
        for v in x:
            yield from objects(v)


@pytest.mark.parametrize("kind", SCHEMAS)
def test_a_schema_keeps_to_what_the_api_takes(kind):
    schema = SCHEMAS[kind]
    for o in objects(schema):
        assert o["additionalProperties"] is False
        assert list(o["properties"])[: len(o["required"])] == o["required"]
    optional = sum(len(o["properties"]) - len(o["required"]) for o in objects(schema))
    assert optional <= 24 and json.dumps(schema).count('"anyOf"') <= 16


def fits(x, schema) -> bool:
    if "anyOf" in schema:
        return any(fits(x, s) for s in schema["anyOf"])
    if schema["type"] == "object":
        known = schema["properties"]
        order = [k for k in known if isinstance(x, dict) and k in x]
        return (
            isinstance(x, dict)
            and set(schema["required"]) <= set(x) <= set(known)
            and order == list(x)
            and all(fits(v, known[k]) for k, v in x.items())
        )
    if schema["type"] == "array":
        return isinstance(x, list) and all(fits(v, schema["items"]) for v in x)
    kind = {"string": str, "integer": int}[schema["type"]]
    return isinstance(x, kind) and x in schema.get("enum", [x])


@pytest.mark.parametrize("kind", SCHEMAS)
def test_the_example_in_each_prompt_is_an_answer_its_schema_allows(kind):
    text = requests.template(kind)
    first = next(iter(SCHEMAS[kind]["properties"]))
    found = []
    for m in re.finditer(rf'\{{\s*"{first}"', text):
        try:
            found.append(json.JSONDecoder().raw_decode(text[m.start() :])[0])
        except ValueError:  # the shape in words, "entries": [ ... ]
            continue
    whole_answers = [x for x in found if set(SCHEMAS[kind]["required"]) <= set(x)]
    assert whole_answers and all(fits(x, SCHEMAS[kind]) for x in whole_answers)


# ---------------------------------------------------------------- what a proposal stores


def test_a_proposal_stores_each_claim_under_its_paragraph_and_says_where_every_line_went(db):
    api = Api(Readers())
    job = propose(db, api)
    assert (job.state, job.message) == (
        "done",
        f"Claude read the whole document and proposed {len(RIGHT)} claims.",
    )
    conn = connect(db)
    conn.row_factory = sqlite3.Row
    stored = conn.execute("SELECT id, paragraph_id, text, status FROM claims").fetchall()
    assert [(r["paragraph_id"], r["text"]) for r in stored] == [
        (f"para:gd1:{p}", text) for p, _, _, text, *_ in RIGHT
    ]
    assert {r["status"] for r in stored} == {"proposed"}
    said = entry(conn)
    assert said["claim_sha256"] == {r["id"]: claim_digest(conn, r["id"]) for r in stored}
    assert said["paragraphs"] == [f"para:gd1:{i}" for i in range(1, 12)]
    calls = conn.execute("SELECT DISTINCT purpose, outcome FROM model_calls c"
                         " JOIN model_runs r ON r.id = c.model_run_id").fetchall()  # fmt: skip
    assert [tuple(r) for r in calls] == [("claims", "ok")]
    sent = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'cloud.sent'").fetchone()[0]
    assert sent == api.calls


def test_a_claim_that_takes_a_fact_from_elsewhere_shows_the_place_and_waits_alone(db):
    propose(db, Api(Readers()))
    conn = connect(db)
    log = Proposals(conn)
    alone = why_alone(conn, "para:gd1:4", GAVE, "event", log)
    assert ("date", "April 7, 2025", "paragraph 3") in {
        (t.gives, t.fact, t.name) for t in alone.told
    }
    page = re.sub(r"<[^>]+>", "", _claim_marks(alone))
    assert "“April 7, 2025” is from paragraph 3:" in page
    assert "On April 7, 2025, PIKE was interviewed" in page
    own = next(x[3] for x in RIGHT if x[0] == 10)
    assert not why_alone(conn, "para:gd1:10", own, "identity", log).told


def test_a_claim_the_examiner_reworded_still_shows_its_paragraphs_places(db):
    propose(db, Api(Readers()))
    alone = why_alone(connect(db), "para:gd1:4", "PIKE unlocked PHONE 1.", "event")
    assert {t.name for t in alone.told} >= {"paragraph 3"}


def test_what_readers_do_not_agree_on_is_listed_for_the_examiner(db):
    job = propose(db, Api(Readers(facts={"4-who": "Owen Trask"})))
    assert "your own reading: step 3 lists" in job.message
    got = left_out(connect(db))
    assert [a.paragraph_id for a in got.ask] == ["para:gd1:4"]
    assert any("do not agree" in why for _, why in got.ask[0].items)
    assert {a.paragraph_id for a in got.apart} == {f"para:gd1:{p}" for p in (1, 3, 11)}
    assert not (got.unclaimed or got.partly or got.dropped or got.withheld)


def test_a_type_code_changed_is_logged_with_what_it_was(db):
    paid = "312-555-0177 paid PHONE 1 twice on the night of April 3, 2025, at 9:40 p.m. and at 9:52 p.m."
    readers = Readers(write={CALLED: paid})
    propose(db, Api(readers))
    conn = connect(db)
    of = dict(conn.execute("SELECT text, id FROM claims").fetchall())
    moved = retyped(conn)[of[paid]]
    assert (moved.model, moved.code, moved.words) == ("count", "event", "paid")


def test_a_paragraph_that_has_a_claim_gets_no_other(db):
    conn = connect(db)
    conn.execute("PRAGMA foreign_keys = OFF")
    with conn:
        conn.execute(
            "INSERT INTO claims (id, paragraph_id, text, claim_type, status)"
            " VALUES ('C1', 'para:gd1:4', 'My own claim.', 'event', 'accepted')"
        )
    propose(db, Api(Readers()))
    texts = [
        r[0] for r in conn.execute("SELECT text FROM claims WHERE paragraph_id = 'para:gd1:4'")
    ]
    assert texts == ["My own claim."]
    assert entry(conn)["skipped_paragraphs"] == ["para:gd1:4"]


# ---------------------------------------------------------------- stopping and going on


def test_when_the_model_stops_part_way_proposing_again_asks_only_the_rest(db):
    whole_run = Api(Readers())
    paused = propose(db, Api(Readers(), down=3))
    assert paused.state == "failed" and "propose again to go on from there" in paused.message
    conn = connect(db)
    assert not conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0]
    again = Api(Readers())
    assert propose(db, again).state == "done"
    propose_elsewhere = db.parent / "other.db"
    _store(propose_elsewhere, TEXTS)
    propose(propose_elsewhere, whole_run)
    assert again.calls == whole_run.calls - 2
    assert conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0] == len(RIGHT)


def test_a_stop_sends_nothing_more_and_stores_no_claim(db):
    api = Api(Readers())
    job = propose(db, api, before=lambda j: j.stop.set())
    assert job.state == "stopped" and api.calls == 0
    assert not connect(db).execute("SELECT COUNT(*) FROM claims").fetchone()[0]


def test_a_document_that_was_read_is_not_read_again(db):
    propose(db, Api(Readers()))
    api = Api(Readers())
    job = propose(db, api)
    assert (api.calls, job.message) == (0, "The document has been read; nothing more to propose.")


def test_a_document_no_answer_came_for_is_read_again(db):
    broken = ["1-write-1", "1-write-1-again"]
    job = propose(db, Api(Readers(broken=broken)))
    assert "No usable answer came for 11 paragraphs" in job.message
    assert "proposed no claim" in job.message
    job = propose(db, Api(Readers()))
    assert f"proposed {len(RIGHT)} claims" in job.message


def test_paragraphs_with_no_usable_answer_are_said_to_be_unread(db):
    propose(db, Api(Readers(broken=["1-write-1", "1-write-1-again"])))
    got = left_out(connect(db))
    assert len(got.unread) == 11 and all(u.failed and not u.has_claim for u in got.unread)
    assert not got.ask  # they are not named a second time among the places to read


def test_a_sentence_the_reader_lost_track_of_is_listed_all_the_same(db):
    """Code compares the lists with the document itself: whatever stands in none of them is a
    sentence that gave no suggestion."""
    propose(db, Api(Readers()))
    conn = connect(db)
    assert not left_out(conn).unclaimed
    lost = entry(conn)
    doc = lost["whole_document"]
    doc["claims"] = [c for c in doc["claims"] if c["paragraph_id"] != "para:gd1:10"]
    for c in doc["claims"]:
        c["from"] = [x for x in c["from"] if x["paragraph_id"] != "para:gd1:10"]
    with conn:
        audit_log.append(conn, datetime.now(UTC), "model", "claims.proposed", lost)
    (left,) = left_out(conn).unclaimed
    text = conn.execute("SELECT text FROM govdoc_paragraphs WHERE id = 'para:gd1:10'").fetchone()[0]
    assert left.paragraph_id == "para:gd1:10"
    assert " ".join(left.sentences) == " ".join(text.split())


def test_a_sentence_that_only_lent_a_fact_to_a_claim_gave_none_itself(db):
    propose(db, Api(Readers()))
    conn = connect(db)
    lost = entry(conn)
    doc = lost["whole_document"]
    lent = {x["paragraph_id"] for c in doc["claims"] for x in c["from"] if x["gives"] != "rest"}
    assert "para:gd1:3" in lent  # its date is in other paragraphs' claims
    for part in ("claims", "ask", "apart"):
        doc[part] = [x for x in doc[part] if x["paragraph_id"] != "para:gd1:3"]
    with conn:
        audit_log.append(conn, datetime.now(UTC), "model", "claims.proposed", lost)
    assert "para:gd1:3" in {u.paragraph_id for u in left_out(conn).unclaimed}


# ---------------------------------------------------------------- in the examiner's words


def test_the_readers_numbers_become_the_paragraphs_the_examiner_sees():
    shown = [Whole((row(1, "One.", 1, "7"),)), Whole((row(2, "P1 called.", 3),))]
    said = "the entry names “P1” (P2); P1.1 and P1.2 say so, its zone is in “x” (1.3), not P9"
    assert whole._in_words(shown, said) == (
        "the paragraph names “P1” (page 3); paragraph 7 say so, its zone is in “x” (paragraph 7),"
        " not P9"
    )
