"""The validation-v1 scorer (eval/validation/score_hickman.py) on a small synthetic UFDR: the run
driver builds and audits it with stand-in components, the independent dump reads its report.xml,
and the scorer maps the keys by content, scores R1, and runs the simulated expert for R2."""

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from eval.synthetic.ufdr import field, many, model, one, party, report_xml, ts_field, write_package
from eval.validation import dump_ufdr, hickman_run, score_hickman

OWNER = ("+15550100001", None, True)
JO = ("+15550100002", "Jo", False)
T1 = "2023-04-28T15:39:15.000+00:00"
T2 = "2023-04-28T15:41:02.000+00:00"
T3 = "2023-04-28T16:00:00.000+00:00"
CHAT_ID = "c0ffee00-0000-4000-8000-000000000001"


def _msg(si: str, body: str, ts: str, frm=JO, to=(OWNER,)) -> str:  # noqa: ANN001
    return model(
        "InstantMessage",
        field("Source", "WhatsApp"),
        one("From", party(*frm)),
        many("To", [party(*p) for p in to]),
        field("Body", body),
        ts_field("TimeStamp", ts),
        source_index=si,
        id=f"m-{si}",
    )


def _package(path: Path) -> Path:
    chat = model(
        "Chat",
        field("Source", "WhatsApp"),
        field("Id", "1"),
        field("Name", "Jo"),
        many("Participants", [party(*OWNER), party(*JO)]),
        many(
            "Messages",
            [
                _msg("11", "meet at the dock", T1),
                _msg("12", "bring the car", T2, frm=OWNER, to=(JO,)),
                _msg("13", "ok", T3),  # two records alike in time, app and text: ambiguous
                _msg("14", "ok", T3),
            ],
            "InstantMessage",
        ),
        id=CHAT_ID,
        source_index="10",
    )
    empty = model(
        "Chat", field("Source", "WhatsApp"), field("Id", "2"), id="c-2", source_index="15"
    )
    alone = model(  # a standalone message makes a thread of its own, not a source chat
        "InstantMessage",
        field("Source", "Telegram"),
        one("From", party(*JO)),
        field("Body", "on my way"),
        ts_field("TimeStamp", T3),
        source_index="51",
        id="im-51",
    )
    sms = model(
        "SMS",
        many("Parties", [party("+15550100003", "Sam", role="From")]),
        field("Body", "sms in"),
        ts_field("TimeStamp", T1),
        source_index="41",
        id="sms-41",
    )
    call = model(
        "Call",
        field("Source", "Phone"),
        field("Type", "Outgoing", "CallType"),
        ts_field("TimeStamp", "2023-04-28T17:00:00.000+00:00"),
        field("Duration", "00:01:30.6000000", "TimeSpan"),
        many("Parties", [party(*JO, role="To")]),
        source_index="21",
        id="call-21",
    )
    contact = model(
        "Contact",
        field("Source", "Phone"),
        field("Name", "Marc Garage"),
        many(
            "Entries",
            [
                model("PhoneNumber", field("Category", "Mobile"), field("Value", "+12125550122")),
                model("PhoneNumber", field("Category", "Work"), field("Value", "+12125550199")),
            ],
            "ContactEntry",
        ),
        source_index="31",
        id="contact-31",
    )
    xml = report_xml(
        {
            "Contact": [contact],
            "Chat": [chat, empty],
            "InstantMessage": [alone],
            "SMS": [sms],
            "Call": [call],
        }
    )
    return write_package(path, xml)


def _gold(claim_id: str, para: int, text: str, verdict: str, keys: list[str]) -> dict:
    return {
        "claim_id": claim_id, "page": 1, "para_no": para, "text": text,
        "claim_type": "content", "cross_device": False, "gold_verdict": verdict,
        "core_assumptions": [], "key_evidence": [f"ufdr:source_index:{k}" for k in keys],
        "trap": None, "rationale": "synthetic", "labeled_by": "test",
        "labeled_at": "2026-10-24T00:00:00Z",
    }  # fmt: skip


C01_KEYS = ["11", CHAT_ID, "13", "999", "31"]
GOLD = [
    _gold("C01", 1, 'Jo wrote "meet at the dock".', "supported", C01_KEYS),
    _gold("C02", 2, 'SUBJECT-1 wrote "bring the van".', "contradicted", ["12"]),
    _gold("C03", 3, 'Jo wrote "see you at noon".', "unproven", []),
]


@pytest.fixture(scope="module")
def scored(tmp_path_factory) -> tuple[Path, dict]:
    tmp = tmp_path_factory.mktemp("score")
    ufdr = _package(tmp / "phone.ufdr")
    claims = tmp / "claims.jsonl"
    keep = ("claim_id", "page", "para_no", "text", "claim_type")
    claims.write_text(
        "".join(json.dumps({k: g[k] for k in keep}) + "\n" for g in GOLD), encoding="utf-8"
    )
    run = tmp / "run"
    args = ["--ufdr", str(ufdr), "--claims", str(claims), "--out", str(run), "--fake"]
    assert hickman_run.main(args) == 0

    xml = tmp / "report.xml"
    with zipfile.ZipFile(ufdr) as z:
        xml.write_bytes(z.read("report.xml"))
    dump_ufdr.main([str(xml), str(tmp / "dump")])

    keys = tmp / "keys"
    keys.mkdir()
    (keys / "gold.jsonl").write_text("".join(json.dumps(g) + "\n" for g in GOLD), "utf-8")
    (keys / "gold_b2.jsonl").write_text("", "utf-8")
    (keys / "gold_b3.jsonl").write_text("", "utf-8")
    out = tmp / "score"
    args = ["--results", str(run / "results.zip"), "--keys", str(keys)]
    assert score_hickman.main([*args, "--dump", str(tmp / "dump"), "--out", str(out)]) == 0
    return run, json.loads((out / "score.json").read_text("utf-8"))


def test_keys_map_by_content_and_every_unmapped_key_is_listed(scored):
    _, s = scored
    m = s["key_mapping"]
    assert m["keys"] == 6
    why = {u["key"].removeprefix("ufdr:source_index:"): u["why"] for u in m["unmapped"]}
    assert why == {
        CHAT_ID: "a chat, not a record Mabillon cites",
        "13": "2 records match",
        "999": "not in the dump",
    }
    # C01's message and contact and C02's message became Mabillon ids; the claim ids line up.
    assert {c: sorted(g) for c, g in m["groups"].items()} == {
        "C01": ["ufdr:source_index:11", "ufdr:source_index:31"],
        "C02": ["ufdr:source_index:12"],
        "C03": [],
    }
    assert len(m["groups"]["C01"]["ufdr:source_index:31"]) == 2  # one row per identifier
    per = s["r1"]["per_claim"]
    assert set(per) == {"C01", "C02", "C03"}


def test_recall_counts_key_records_not_contact_rows(scored):
    _, s = scored
    ke = s["key_evidence"]
    assert ke["key_evidence"] == 3  # message 11, contact 31 (two rows), message 12
    assert ke["per_claim"]["C01"]["key"] == 2
    assert ke["key_evidence_recall_retrieved"]["n"] == 3


def test_a_near_miss_is_never_a_match(scored):
    run, _ = scored
    conn = sqlite3.connect(run / "case.db")
    same_time = {"kind": "message", "time_utc": T1, "app": "WhatsApp", "chat_id": CHAT_ID}
    assert score_hickman.match_record(conn, {**same_time, "body": "meet at the dock"})[1] == ""
    for near in ({"body": "key text"}, {"body": "meet at the dock", "app": "Signal"}):
        assert score_hickman.match_record(conn, {**same_time, **near}) == ([], "no record matches")
    call = {"kind": "call", "time_utc": "2023-04-28T17:00:00.000+00:00", "app": "Phone"}
    assert score_hickman.match_record(conn, {**call, "duration": "00:00:30"}) == (
        [],
        "no record matches",
    )
    jo, sam = {"id": JO[0], "name": "Jo"}, {"id": "+15550100003", "name": "Sam"}
    call = {**call, "duration": "00:01:30"}
    assert score_hickman.match_record(conn, {**call, "parties": [jo]})[1] == ""
    # a call whose people sit in From or To rather than Parties: the dump keeps them
    assert score_hickman.match_record(conn, {**call, "parties": [], "to": [jo]})[1] == ""
    # the same time, app and duration with another person is another call
    assert score_hickman.match_record(conn, {**call, "parties": [sam]}) == ([], "no record matches")
    conn.close()


def test_the_dump_keeps_a_calls_explicit_from_and_to(tmp_path):
    call = model(
        "Call",
        field("Source", "Phone"),
        ts_field("TimeStamp", T1),
        one("To", party(*JO)),
        source_index="61",
        id="call-61",
    )
    xml = tmp_path / "report.xml"
    xml.write_text(report_xml({"Call": [call]}), encoding="utf-8")
    dump_ufdr.main([str(xml), str(tmp_path / "dump")])
    row = json.loads((tmp_path / "dump" / "calls.jsonl").read_text("utf-8"))
    assert row["parties"] == [] and [p["id"] for p in row["to"]] == [JO[0]]
    assert (
        "from" not in row
    )  # absent From adds no key, so dumps of Parties-only calls are unchanged


def test_a_standalone_sms_is_in_the_dump_and_matches(scored):
    run, _ = scored
    dump = run.parent / "dump"
    rows = [json.loads(x) for x in (dump / "messages.jsonl").read_text("utf-8").splitlines()]
    sms = next(r for r in rows if r["source_index"] == "41")
    assert sms["model"] == "SMS" and sms["body"] == "sms in"
    conn = sqlite3.connect(run / "case.db")
    ids, why = score_hickman.match_record(conn, sms)
    assert len(ids) == 1 and why == ""
    conn.close()


def test_calls_and_contacts_map_to_their_one_record(scored, tmp_path):
    run, _ = scored
    conn = sqlite3.connect(run / "case.db")
    call = {
        "kind": "call", "time_utc": "2023-04-28T17:00:00.000+00:00", "app": "Phone",
        "duration": "00:01:30.6000000", "parties": [{"id": JO[0], "name": "Jo"}],
    }  # fmt: skip
    ids, why = score_hickman.match_record(conn, call)  # the fraction dropped, as imported
    assert len(ids) == 1 and ids[0].startswith("call:") and why == ""
    contact = {"kind": "contact", "name": "Marc Garage", "entries": [{"value": "+12125550122"}]}
    ids, why = score_hickman.match_record(conn, contact)
    # one contact record, kept as one row per identifier: both rows, from one locator
    assert why == "" and len(ids) == 2 and len({i.split("#")[0] for i in ids}) == 1
    written = {"kind": "contact", "name": "Marc Garage", "entries": [{"value": "(212) 555-0122"}]}
    assert score_hickman.match_record(conn, written)[0] == ids
    stranger = {"kind": "contact", "name": "Marc Garage", "entries": [{"value": "+19995550000"}]}
    assert score_hickman.match_record(conn, stranger) == ([], "no contact matches")
    conn.close()


def test_r1_measures_count_against_the_right_denominators(scored):
    _, s = scored
    r1 = s["r1"]
    assert r1["contradicted_without_expert"]["n"] == 2  # gold not contradicted: C01, C03
    assert r1["false_claim_shown_only_as_support"]["n"] == 1  # gold contradicted: C02
    settled = r1["false_claim_shown_only_as_support_settled"]
    assert (settled["n"], settled["k"]) == (1, 0)
    # stand-in components label nothing as support, and C02's core assumption stays open
    c02 = r1["per_claim"]["C02"]
    assert (c02["supports"], len(c02["open_core"])) == (0, 1)
    assert r1["contradiction_surfaced"]["n"] == 1
    assert r1["no_r1_verdict"] == []
    # Stand-in components contradict nothing, so nothing is contradicted without an expert.
    assert r1["contradicted_without_expert"]["k"] == 0


def test_v5_bar_4_leaves_out_a_supported_false_claim_whose_core_is_open() -> None:
    row = {"gold": "contradicted", "supports": 2, "contradicts": 0, "failed_checks": [],
           "contradicts_on_key": 0, "r1": "unproven", "verdict_failed_checks": [],
           "type": "communication"}  # fmt: skip
    rows = {"OPEN": {**row, "open_core": ["asm:OPEN:1"]}, "SETTLED": {**row, "open_core": []}}
    m = score_hickman._measures(rows)
    assert m["false_claim_shown_only_as_support"]["claims"] == ["OPEN", "SETTLED"]
    assert m["false_claim_shown_only_as_support_settled"]["claims"] == ["SETTLED"]


def test_r2_runs_the_simulated_expert_then_the_rules_on_a_copy(scored):
    run, s = scored
    card = s["r2"]["card"]
    assert card["claims"] == 3 and card["not_predicted"] == []
    # The expert accepted C01's key message in the gold direction, so the rules now support it;
    # C02's item was not key evidence the way gold points, and C03 is gold unproven.
    assert s["r2"]["simulated_expert"]["claims_with_an_acceptance"] == ["C01"]
    assert card["false_supported"]["k"] == 0 and card["missed_supported"]["k"] == 0
    assert s["r2"]["run_id"] != s["audit_run"]
    assert s["run_record"]["audit"]["run_id"] == s["audit_run"]  # the run's run.json, kept
    # The run's own case.db is untouched: no expert decision was written to it.
    conn = sqlite3.connect(run / "case.db")
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM evidence_reviews WHERE reviewer_kind = 'expert'"
        ).fetchone()[0]
        == 0
    )
    conn.close()
    imported = s["import_counts"]
    assert imported["messages"] == {"mabillon": 6, "dump": 6}
    assert imported["calls"] == {"mabillon": 1, "dump": 1}
    assert imported["contacts"] == {"mabillon": 1, "dump": 1}
    # The empty chat makes no thread, and the standalone messages' threads are not chats.
    assert imported["chats_with_messages"] == {"mabillon": 1, "dump": 1}


def test_coverage_counts_the_tested_claims_beside_the_measures(scored):
    run, s = scored
    c = s["coverage"]
    # Stand-in components give every claim a core assumption, so all three are tested.
    assert (c["claims"], c["tested"], c["untested"]) == (3, 3, 0)
    assert c["tested_claims"] == ["C01", "C02", "C03"] and c["refusal_kinds"] == {}
    assert c["minimum"] == score_hickman.MINIMUM_TESTED == 30
    assert c["result"] == score_hickman.INSUFFICIENT  # 3 tested is under the minimum
    # Over tested claims the bases are the same here, and the all-claims measures stay as they are.
    over = c["r1_over_tested"]["contradicted_without_expert"]
    assert over["n"] == s["r1"]["contradicted_without_expert"]["n"] == 2
    assert s["r2"]["card_over_tested"]["claims"] == 3
    assert s["scorer_version"] == score_hickman.SCORER_VERSION
    md = (run.parent / "score" / "score.md").read_text("utf-8")
    assert "**Tested: 3 of 3 claims.** Minimum 30: insufficient coverage" in md
    # Run 3's tiers split the tested claims, and its measure sits beside measures 1 to 3.
    # Each claim's core sender check ran but settled nothing: Jo is tied to no account, and
    # neither "bring the van" nor "see you at noon" is in the phone.
    assert c["tiers"] == {
        "code_checked": [], "check_unsettled": ["C01", "C02", "C03"], "expert_only": [],
    }  # fmt: skip
    assert c["result_v3"] == score_hickman.INSUFFICIENT
    assert s["r1"]["contradicted_by_failed_check"]["n"] == 2
    assert "Run 3 (eval/validation/PREREGISTERED_v3.md): code-checked 0, check unsettled 3" in md
    assert "7. Contradicted by a failed check, gold not contradicted (run 3)" in md


def _claim(claim_id: str, para: int, verdict: str):  # noqa: ANN202
    from core.contracts import GoldClaim

    return GoldClaim.model_validate(
        {**_gold(claim_id, para, "x", verdict, []), "claim_type": "content_meaning"}
    )


def _per_claim(gold: str, r1: str | None) -> dict:
    return {
        "type": "content", "gold": gold, "r1": r1, "failed_checks": [],
        "verdict_failed_checks": [], "supports": 0, "contradicts": 0, "contradicts_on_key": 0,
    }  # fmt: skip


def test_untested_claims_are_listed_by_reason_and_left_out_of_every_base():
    from core.pipeline import not_tested_reason

    gold = [_claim(f"C{i:02}", i, "contradicted") for i in range(1, 7)]
    gap = "no usable message_count or call_duration assumption; the claim stays unproven"
    quote_gap = "the claim quotes a message but no assumption tests who sent it"
    run = {
        "not_tested": {
            "C01": not_tested_reason(["phone 'TARGET PHONE' matches 0 devices", gap]),
            "C02": not_tested_reason(
                [
                    "the phones do not share one known time zone; name the phone",
                    "'SUBJECT-2' matches no person the expert created",
                    "'@jo' on WhatsApp matches no account in the case",
                    "the claim's count is approximate or strict; it cannot be checked exactly",
                    "not valid JSON: Unterminated string",
                ]
            ),
            "C03": not_tested_reason(["something new the filler said"]),
            "C05": not_tested_reason(
                [
                    "phone 'TARGET PHONE' matches 0 devices",
                    "something new the filler said",
                    f"{quote_gap}; the claim stays unproven",
                ]
            ),
            "C06": not_tested_reason([gap]),
        }
    }
    per_claim = {g.claim_id: _per_claim("contradicted", "unproven") for g in gold}
    c = score_hickman.coverage(run, gold, {"per_claim": per_claim})

    assert (c["claims"], c["tested"], c["untested"]) == (6, 1, 5)
    assert c["tested_claims"] == ["C04"]
    assert list(c["untested_claims"]) == ["C01", "C02", "C03", "C05", "C06"]
    kinds = {k: v["ids"] for k, v in c["refusal_kinds"].items()}
    assert kinds == {
        # The closing summary names templates (call_duration), not a cause: C01 is phone only.
        "phone not matched to a device": ["C01", "C05"],
        "phone time zone not known": ["C02"],
        "person not set up by the expert": ["C02"],
        "account not found": ["C02"],
        "count or duration not readable": ["C02"],
        # Each refusal is read on its own: C05's unknown one is kept beside its phone refusal.
        score_hickman.UNCLASSIFIED: ["C03", "C05"],
        score_hickman.ONLY_SUMMARY: ["C06"],
    }
    # A refusal's own "; " stays inside it.
    assert score_hickman.refusals(run["not_tested"]["C02"])[:1] == [
        "the phones do not share one known time zone; name the phone"
    ]
    # The sentence shows four refusals and "(and 1 more)": the JSON one is not counted.
    assert c["sentences_cut_short"] == ["C02"]
    # Measures count only the tested claim; untested ones are never correct or wrong.
    assert c["r1_over_tested"]["false_claim_shown_only_as_support"]["n"] == 1
    assert c["r1_over_tested"]["contradiction_surfaced"]["n"] == 1
    assert c["result"] == score_hickman.INSUFFICIENT


def test_coverage_is_enough_at_the_minimum():
    n = score_hickman.MINIMUM_TESTED
    gold = [_claim(f"C{i:02}", i + 1, "unproven") for i in range(n)]
    per_claim = {g.claim_id: _per_claim("unproven", "unproven") for g in gold}
    c = score_hickman.coverage({"not_tested": {}}, gold, {"per_claim": per_claim})
    assert c["tested"] == n and c["result"] == "enough tested claims"
    c = score_hickman.coverage(
        {"not_tested": {"C00": "Not tested."}}, gold, {"per_claim": per_claim}
    )
    assert c["tested"] == n - 1 and c["result"] == score_hickman.INSUFFICIENT
    assert c["refusal_kinds"] == {score_hickman.ONLY_SUMMARY: {"claims": 1, "ids": ["C00"]}}


def test_run_3_counts_its_minimum_on_code_checked_claims_only():
    n = score_hickman.MINIMUM_CODE_CHECKED
    gold = [_claim(f"C{i:02}", i + 1, "unproven") for i in range(n + 2)]
    per_claim = {g.claim_id: {**_per_claim("unproven", "unproven"), "check_tier": "code_checked"}
                 for g in gold}  # fmt: skip
    per_claim["C00"]["check_tier"] = "expert_only"  # meaning or event alone
    per_claim["C01"].pop("check_tier")  # a row from before 1.3.0 counts as expert only
    c = score_hickman.coverage({"not_tested": {}}, gold, {"per_claim": per_claim})
    assert c["tested"] == n + 2 and c["result"] == "enough tested claims"
    assert c["tiers"]["expert_only"] == ["C00", "C01"] and c["tiers"]["check_unsettled"] == []
    assert len(c["tiers"]["code_checked"]) == n and c["result_v3"] == "enough code-checked claims"
    # Checks that ran but settled nothing (none found, a party tied to no account) do not count.
    per_claim["C02"]["check_tier"] = "check_unsettled"
    c = score_hickman.coverage({"not_tested": {}}, gold, {"per_claim": per_claim})
    assert c["tiers"]["check_unsettled"] == ["C02"]
    assert c["result_v3"] == score_hickman.INSUFFICIENT  # 31 tested, 29 code-checked


def test_only_a_core_check_that_passed_or_failed_makes_a_claim_code_checked():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE assumptions (id TEXT, is_core INTEGER)")
    conn.execute("CREATE TABLE check_results (id TEXT, assumption_id TEXT, outcome TEXT)")
    conn.executemany("INSERT INTO assumptions VALUES (?, ?)", [("a:core", 1), ("a:side", 0)])
    conn.executemany(
        "INSERT INTO check_results VALUES (?, ?, ?)",
        [
            ("k:core-pass", "a:core", "pass"),
            ("k:core-fail", "a:core", "fail"),
            ("k:core-none", "a:core", "inconclusive"),
            ("k:side-pass", "a:side", "pass"),
        ],
    )
    tier = lambda *ids: score_hickman._check_tier(conn, {"C": {"checks": list(ids)}}, "C")  # noqa: E731
    assert tier("k:core-pass") == tier("k:core-fail", "k:core-none") == "code_checked"
    assert tier("k:core-none") == "check_unsettled"
    assert tier("k:side-pass") == tier() == "expert_only"  # a non-core check settles nothing


def test_a_wrong_contradicted_from_a_failed_check_is_counted():
    def failed(*ids: str, decided: bool = True) -> dict:
        return {"failed_checks": list(ids), "verdict_failed_checks": list(ids) if decided else []}

    rows = {
        "C01": {**_per_claim("supported", "contradicted"), **failed("chk:a")},
        "C02": {**_per_claim("unproven", "contradicted")},  # no failed check: measure 1 only
        "C03": {**_per_claim("contradicted", "contradicted"), **failed("chk:b")},
        # A stance contradiction decided C04; its failed check is on a non-core assumption.
        "C04": {**_per_claim("supported", "contradicted"), **failed("chk:c", decided=False)},
    }
    m = score_hickman._measures(rows)["contradicted_by_failed_check"]
    assert (m["k"], m["n"], m["claims"]) == (1, 3, ["C01"])


def test_a_claim_with_no_verdict_is_untested_and_never_scored():
    gold = [_claim(f"C{i:02}", i, "unproven") for i in range(1, 4)]
    per_claim = {g.claim_id: _per_claim("unproven", "unproven") for g in gold}
    per_claim["C02"]["r1"] = None  # neither decided nor marked "Not tested"
    c = score_hickman.coverage({"not_tested": {}}, gold, {"per_claim": per_claim})
    assert (c["claims"], c["tested"], c["untested"]) == (3, 2, 1)
    assert c["tested_claims"] == ["C01", "C03"]
    assert c["untested_claims"] == {"C02": "no verdict recorded."}
    assert c["refusal_kinds"] == {score_hickman.NO_VERDICT: {"claims": 1, "ids": ["C02"]}}
    # Measure 1's base (gold not contradicted) holds only the two decided claims.
    assert c["r1_over_tested"]["contradicted_without_expert"]["n"] == 2


def test_coverage_refuses_a_gold_claim_without_a_first_pass_row():
    gold = [_claim(f"C{i:02}", i, "unproven") for i in range(1, 3)]
    per_claim = {"C01": _per_claim("unproven", "unproven")}
    with pytest.raises(SystemExit):
        score_hickman.coverage({"not_tested": {}}, gold, {"per_claim": per_claim})


def test_bare_words_are_not_a_refusal_kind():
    from core.pipeline import not_tested_reason

    loose = not_tested_reason(["the record's window and range and duration looked odd"])
    assert score_hickman.refusal_kinds(loose) == [score_hickman.UNCLASSIFIED]
    exact = not_tested_reason(
        [
            "template 'record_time': the time range is not one the claim plainly states",
            "cannot read the duration 'a while'",
        ]
    )
    assert score_hickman.refusal_kinds(exact) == [
        "time range not plainly stated",
        "count or duration not readable",
    ]


def test_the_r1_card_scores_the_run_before_any_review(scored):
    _, s = scored
    card = s["r1_card"]["card"]
    assert card["claims"] == 3
    # Gold not supported: C02 and C03. Stand-in components support nothing before review.
    assert card["false_supported"]["n"] == 2 and card["false_supported"]["k"] == 0
    assert card["false_contradicted"]["k"] == 0
    bars = s["v4_bars"]
    # Two not-supported claims are far under v4's floor of 100, so bar 1 cannot pass here.
    assert bars["1"]["pass"] is False and bars["1"]["false_supported"]["n"] == 2
    assert bars["2"]["pass"] is True and bars["3"]["pass"] is True
    assert bars["8_import_counts"]["pass"] is True
    assert "6" not in bars  # no pass 2 given
    assert s["scorer_version"] == "1.10.0"


def test_pass_2_is_compared_claim_by_claim(scored, tmp_path, monkeypatch):
    run, _ = scored
    base = run.parent
    # a second pass with the same verdicts: a build of its own, in run.json and the case
    pass_2 = _rezip(run, tmp_path / "pass2.zip", lambda r: r.update(build_id="pass-2"))
    real = score_hickman.stamped_build
    calls: list[int] = []

    def stamped(conn):  # noqa: ANN001, ANN202
        calls.append(1)
        return real(conn) if len(calls) == 1 else "pass-2"

    monkeypatch.setattr(score_hickman, "stamped_build", stamped)
    s = score_hickman.score(
        run / "results.zip", base / "keys", base / "dump", tmp_path / "out", pass_2
    )
    assert s["repeat"]["same"]["k"] == 3 and s["repeat"]["same"]["n"] == 3
    assert s["pass_2_r1"]["false_supported"]["k"] == 0  # the same verdicts: no new error
    assert s["v4_bars"]["6"]["pass"] is True
    assert set(s["v4_bars"]["6"]["by_type"]) == {r["type"] for r in s["r1"]["per_claim"].values()}
    md = (tmp_path / "out" / "score.md").read_text("utf-8")
    assert "Pass 2 against pass 1, by kind" in md
    assert s["repeat_driver_checked"] is True and score_hickman.UNCHECKED_REPEAT not in md


def test_pass_1_is_never_its_own_repeat(scored, tmp_path):
    # compared with itself, a run always repeats: bar 6 would pass at 100% on one paid pass
    run, _ = scored
    base = run.parent
    for own in (run / "results.zip", _rezip(run, tmp_path / "copy.zip", lambda _r: None)):
        with pytest.raises(SystemExit, match="pass 1's own run"):
            score_hickman.score(
                run / "results.zip", base / "keys", base / "dump", tmp_path / own.stem, own
            )


def test_an_unchecked_pass_2_is_marked_beside_bar_6(scored, tmp_path, monkeypatch):
    # CodeRabbit on #269: a pass 2 zip with no build id (made before the final check) is still
    # compared, but its status is kept beside pass 1's and the repeat section says so
    run, _ = scored
    base = run.parent

    def no_build(r: dict) -> None:
        r.pop("build_id")

    older = _rezip(run, tmp_path / "older.zip", no_build)
    real = score_hickman.stamped_build
    calls: list[int] = []

    def unstamped_second(conn):  # noqa: ANN001, ANN202
        calls.append(1)
        return real(conn) if len(calls) == 1 else None  # pass 1 keeps its stamp

    monkeypatch.setattr(score_hickman, "stamped_build", unstamped_second)
    s = score_hickman.score(
        run / "results.zip", base / "keys", base / "dump", tmp_path / "out", older
    )
    assert s["driver_checked"] is True and s["repeat_driver_checked"] is False
    md = (tmp_path / "out" / "score.md").read_text("utf-8")
    assert md.count(score_hickman.UNCHECKED_REPEAT) == 2  # at the top and beside bar 6
    assert "Validation v4 bars" in (tmp_path / "out" / "score.md").read_text("utf-8")


def test_a_flip_or_a_missing_verdict_is_never_the_same():
    first = {
        "A": {"r1": "supported", "type": "communication"},
        "B": {"r1": "contradicted", "type": "communication"},
        "C": {"r1": "unproven", "type": "timing"},
        "D": {"r1": None, "type": "timing"},
        "E": {"r1": "unproven", "type": "count"},
    }
    second = {"A": "contradicted", "B": "contradicted", "C": "unproven", "D": None}
    got = score_hickman.repeat(first, second)
    assert got["same"]["k"] == 2 and got["same"]["n"] == 5  # B and C; D has no verdict either time
    assert got["supported_contradicted_flips"] == ["A"]
    assert set(got["differences"]) == {"A", "D", "E"}
    assert got["differences"]["E"] == {"pass_1": "unproven", "pass_2": None}


def test_repeat_reports_each_kind_alongside_the_overall():
    first = {
        "A": {"r1": "supported", "type": "communication"},
        "B": {"r1": "contradicted", "type": "communication"},
        "C": {"r1": "unproven", "type": "timing"},
        "D": {"r1": None, "type": "timing"},
        "E": {"r1": "unproven", "type": "count"},
    }
    second = {"A": "contradicted", "B": "contradicted", "C": "unproven", "D": None}
    by = score_hickman.repeat(first, second)["by_type"]
    assert set(by) == {"communication", "timing", "count"}
    assert (by["communication"]["same"]["k"], by["communication"]["same"]["n"]) == (1, 2)
    assert by["communication"]["supported_contradicted_flips"] == ["A"]
    assert (by["timing"]["same"]["k"], by["timing"]["same"]["n"]) == (1, 2)
    assert by["timing"]["supported_contradicted_flips"] == []
    assert (by["count"]["same"]["k"], by["count"]["same"]["n"]) == (0, 1)
    assert set(by["count"]["differences"]) == {"E"}


def test_a_v4_key_folder_holds_gold_jsonl_alone(tmp_path):
    g = next(iter(GOLD))
    (tmp_path / "gold.jsonl").write_text(json.dumps(g) + "\n", "utf-8")
    gold, hashes = score_hickman.load_keys(tmp_path)
    assert [x.claim_id for x in gold] == [g["claim_id"]]
    assert set(hashes) == {"gold.jsonl"}


def test_a_key_missing_a_run_claim_is_refused(scored, tmp_path):
    run, _ = scored
    base = run.parent
    keys = tmp_path / "keys"
    keys.mkdir()
    (keys / "gold.jsonl").write_text("".join(json.dumps(g) + "\n" for g in GOLD[1:]), "utf-8")
    with pytest.raises(SystemExit, match=f"no key for \\['{GOLD[0]['claim_id']}'\\]"):
        score_hickman.score(run / "results.zip", keys, base / "dump", tmp_path / "out")


def test_a_key_folder_without_gold_jsonl_is_refused(tmp_path):
    (tmp_path / "gold_b2.jsonl").write_text("", "utf-8")
    with pytest.raises(SystemExit, match="no gold.jsonl"):
        score_hickman.load_keys(tmp_path)


def test_bar_8_counts_source_chats_not_merged_threads():
    # The importer keys SMS threads by the counterpart, so two source chats with one number
    # become one thread. Bar 8 counts the source chats behind the messages, like the dump.
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE messages (locator TEXT); CREATE TABLE calls (id TEXT);"
        " CREATE TABLE contacts (locator TEXT); CREATE TABLE threads (locator TEXT);"
        " INSERT INTO messages VALUES ('Chat[1]/Messages[1]'), ('Chat[1]/Messages[2]'),"
        " ('Chat[12]/Messages[1]'), ('InstantMessages[4]');"
        " INSERT INTO threads VALUES ('Chat[1]/Messages[1]'), ('InstantMessages[4]');"
    )
    counts = score_hickman.import_counts(conn, {"chats_with_messages": 2, "messages": 4})
    assert counts["chats_with_messages"] == {"mabillon": 2, "dump": 2}
    assert counts["messages"] == {"mabillon": 4, "dump": 4}
    conn.close()


def test_an_open_core_assumption_is_one_no_check_or_item_settles():
    from types import SimpleNamespace as NS

    from core.contracts import Stance

    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE assumptions (id TEXT, is_core INTEGER);"
        " CREATE TABLE check_results (id TEXT, assumption_id TEXT, outcome TEXT);"
        " INSERT INTO assumptions VALUES ('a:pass', 1), ('a:inc', 1), ('a:mixed', 1),"
        " ('a:none', 1), ('a:item', 1), ('a:context', 0);"
        " INSERT INTO check_results VALUES ('k1', 'a:pass', 'pass'),"
        " ('k2', 'a:inc', 'inconclusive'), ('k3', 'a:mixed', 'inconclusive'),"
        " ('k4', 'a:mixed', 'pass');"
    )
    ids = ["a:pass", "a:inc", "a:mixed", "a:none", "a:item", "a:context"]
    manifest = {"C": {"assumptions": ids, "checks": ["k1", "k2", "k3", "k4"]}}
    items = [NS(assumption_id="a:item", stance=Stance.SUPPORTS),
             NS(assumption_id="a:none", stance=Stance.COMPLICATES)]  # fmt: skip
    # inconclusive only, or no check and no supporting item; a context row never counts
    assert score_hickman._open_core(conn, manifest, "C", items) == ["a:inc", "a:none"]
    conn.close()


def test_only_the_published_results_zip_is_scored(scored, tmp_path):
    # CodeRabbit on #269: the driver publishes results.zip only after its final check passed,
    # so a case.db on its own, or a zip whose case's last completed audit is not the one its
    # run.json names, may hold an audit the driver never verified and is refused.
    run, _ = scored
    base = run.parent
    with pytest.raises(SystemExit, match="not a case.db on its own"):
        score_hickman.score(run / "case.db", base / "keys", base / "dump", tmp_path / "out")
    with zipfile.ZipFile(run / "results.zip") as z:
        members = {n: z.read(n) for n in z.namelist()}
    record = json.loads(members["run.json"])
    record["audit"]["run_id"] = "run:another"
    members["run.json"] = json.dumps(record).encode()
    other = tmp_path / "results.zip"
    with zipfile.ZipFile(other, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    with pytest.raises(SystemExit, match="run.json names audit run:another"):
        score_hickman.score(other, base / "keys", base / "dump", tmp_path / "out2")


def test_a_zip_with_no_case_db_is_refused_by_name(scored, tmp_path):
    # Claude review on #269: a refusal that names what is missing, not a KeyError
    run, _ = scored
    base = run.parent
    with zipfile.ZipFile(run / "results.zip") as z:
        members = {n: z.read(n) for n in z.namelist() if n != "case.db"}
    other = tmp_path / "results.zip"
    with zipfile.ZipFile(other, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    with pytest.raises(SystemExit, match="holds no case.db"):
        score_hickman.score(other, base / "keys", base / "dump", tmp_path / "out")


def test_a_stale_journal_beside_the_scored_copy_is_removed_first(scored, tmp_path):
    # Claude review on #269: a hot journal a killed copy left beside scored.db.part would be
    # rolled into the fresh copy when SQLite opens it
    run, _ = scored
    base, out = run.parent, tmp_path / "out"
    out.mkdir()
    stale = out / "scored.db.part-journal"
    stale.write_bytes(_hot_journal(tmp_path / "killed"))
    result = score_hickman.score(run / "results.zip", base / "keys", base / "dump", out)
    assert not stale.exists()
    assert result["scorer_version"] == score_hickman.SCORER_VERSION  # scored from a sound copy


def _hot_journal(work: Path) -> bytes:
    """The rollback journal a process killed mid-write leaves: SQLite rolls it into whatever
    database file it finds beside it."""
    import subprocess
    import sys

    work.mkdir()
    db = work / "x.db"
    code = (
        "import os, sqlite3, sys\n"
        "c = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
        "c.execute('PRAGMA cache_size=1')\n"
        "c.execute('CREATE TABLE t(v)')\n"
        "c.executemany('INSERT INTO t VALUES (?)', [('x' * 500,) for _ in range(200)])\n"
        "c.execute('BEGIN')\n"
        "c.execute(\"UPDATE t SET v = 'y'\")\n"
        "os._exit(0)\n"
    )
    subprocess.run([sys.executable, "-c", code, str(db)], check=True)  # noqa: S603 (fixed code)
    return (work / "x.db-journal").read_bytes()


def _rezip(run: Path, path: Path, edit) -> Path:  # noqa: ANN001
    with zipfile.ZipFile(run / "results.zip") as z:
        members = {n: z.read(n) for n in z.namelist()}
    record = json.loads(members["run.json"])
    edit(record)
    members["run.json"] = json.dumps(record).encode()
    with zipfile.ZipFile(path, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return path


def test_a_zip_whose_case_db_is_another_builds_is_refused(scored, tmp_path, monkeypatch):
    # CodeRabbit on #269: run ids are unique only within one case, so run.json must name the
    # build stamped in its case.db too; another build's run.json with the same run id is refused
    run, _ = scored
    base = run.parent
    record = json.loads((run / "run.json").read_text("utf-8"))
    assert record["build_id"]  # the driver records it

    def other_build(r: dict) -> None:
        r["build_id"] = "another"

    def no_build(r: dict) -> None:
        r.pop("build_id")

    swapped = _rezip(run, tmp_path / "swapped.zip", other_build)
    with pytest.raises(SystemExit, match="run.json names build another"):
        score_hickman.score(swapped, base / "keys", base / "dump", tmp_path / "out")
    older = _rezip(run, tmp_path / "older.zip", no_build)
    with pytest.raises(SystemExit, match="run.json names build None"):
        score_hickman.score(older, base / "keys", base / "dump", tmp_path / "out")
    # a zip made before build ids (the v4 runs) has neither, and is scored by its run id alone
    monkeypatch.setattr(score_hickman, "stamped_build", lambda _conn: None)
    old = score_hickman.score(older, base / "keys", base / "dump", tmp_path / "old")
    assert old["r1"] and old["driver_checked"] is False  # and its score says so
    assert "made before the driver's final check" in (tmp_path / "old" / "score.md").read_text(
        encoding="utf-8"
    )
    monkeypatch.undo()
    new = score_hickman.score(run / "results.zip", base / "keys", base / "dump", tmp_path / "new")
    assert new["driver_checked"] is True
    assert "final check" not in (tmp_path / "new" / "score.md").read_text(encoding="utf-8")


def test_a_refused_zip_leaves_an_earlier_score_in_place(scored, tmp_path):
    # CodeRabbit on #269: the zip is checked and scored on a temporary copy, so a refused one
    # never replaces scored.db or leaves it beside another run's score files
    run, _ = scored
    base, out = run.parent, tmp_path / "out"
    score_hickman.score(run / "results.zip", base / "keys", base / "dump", out)
    before = {n: (out / n).read_bytes() for n in ("scored.db", "score.json", "score.md")}

    def other_build(r: dict) -> None:
        r["build_id"] = "another"

    swapped = _rezip(run, tmp_path / "swapped.zip", other_build)
    with pytest.raises(SystemExit, match="run.json names build another"):
        score_hickman.score(swapped, base / "keys", base / "dump", out)
    assert {n: (out / n).read_bytes() for n in before} == before
    assert sorted(p.name for p in out.iterdir()) == sorted(before)
    # a refused --repeat zip leaves nothing behind either: it is read from a private copy
    with pytest.raises(SystemExit, match="run.json names build another"):
        score_hickman.score(run / "results.zip", base / "keys", base / "dump", out, swapped)
    assert {n: (out / n).read_bytes() for n in before} == before
    assert sorted(p.name for p in out.iterdir()) == sorted(before)


def test_a_failed_render_leaves_an_earlier_score_in_place(scored, tmp_path, monkeypatch):
    # Claude review on #269: the score files are written in full before scored.db is put in
    # place, so a render that fails leaves the earlier scored.db beside its own score files
    run, _ = scored
    base, out = run.parent, tmp_path / "out"
    score_hickman.score(run / "results.zip", base / "keys", base / "dump", out)
    before = {n: (out / n).read_bytes() for n in ("scored.db", "score.json", "score.md")}

    def broken(_result: dict) -> str:
        raise RuntimeError("render failed")

    monkeypatch.setattr(score_hickman, "render", broken)
    with pytest.raises(RuntimeError, match="render failed"):
        score_hickman.score(run / "results.zip", base / "keys", base / "dump", out)
    assert {n: (out / n).read_bytes() for n in before} == before
    assert sorted(p.name for p in out.iterdir()) == sorted(before)


@pytest.mark.parametrize("fails_on", ["score.md", "scored.db"])
def test_a_move_that_fails_partway_puts_the_earlier_score_back(
    scored, tmp_path, monkeypatch, fails_on
):
    # CodeRabbit on #269: the three files are moved in one at a time, so a move that fails
    # after score.json is in place must put every earlier file back, not leave a mix
    import os

    run, _ = scored
    base, out = run.parent, tmp_path / "out"
    score_hickman.score(run / "results.zip", base / "keys", base / "dump", out)
    before = {n: f"earlier {n}".encode() for n in ("scored.db", "score.json", "score.md")}
    for n, b in before.items():
        (out / n).write_bytes(b)  # marked, so a new file in its place shows
    real = os.replace

    def failing(src, dst):  # noqa: ANN001, ANN202
        if Path(dst).name == fails_on and Path(src).name.endswith(".part"):
            raise PermissionError("[WinError 32] in use")
        return real(src, dst)

    monkeypatch.setattr(score_hickman.os, "replace", failing)
    with pytest.raises(PermissionError, match="in use"):
        score_hickman.score(run / "results.zip", base / "keys", base / "dump", out)
    assert {n: (out / n).read_bytes() for n in before} == before
    assert sorted(p.name for p in out.iterdir()) == sorted(before)


def test_an_earlier_scored_db_is_put_back_with_its_journal(scored, tmp_path, monkeypatch):
    # CodeRabbit on #269: a journal beside the earlier scored.db moves aside and back with it,
    # so a failed publish leaves the pair SQLite needs to recover, and a good one leaves none
    import os

    run, _ = scored
    base, out = run.parent, tmp_path / "out"
    score_hickman.score(run / "results.zip", base / "keys", base / "dump", out)
    journal = out / "scored.db-journal"
    journal.write_bytes(_hot_journal(tmp_path / "killed"))
    before = {n: (out / n).read_bytes() for n in ("scored.db", "scored.db-journal")}
    real = os.replace

    def failing(src, dst):  # noqa: ANN001, ANN202
        if Path(dst).name == "scored.db" and Path(src).name.endswith(".part"):
            raise PermissionError("[WinError 32] in use")
        return real(src, dst)

    monkeypatch.setattr(score_hickman.os, "replace", failing)
    with pytest.raises(PermissionError, match="in use"):
        score_hickman.score(run / "results.zip", base / "keys", base / "dump", out)
    assert {n: (out / n).read_bytes() for n in before} == before
    assert not list(out.glob("*.old"))


def test_a_put_back_that_fails_says_the_folder_may_be_mixed(scored, tmp_path, monkeypatch):
    import os

    run, _ = scored
    base, out = run.parent, tmp_path / "out"
    score_hickman.score(run / "results.zip", base / "keys", base / "dump", out)
    real = os.replace

    def failing(src, dst):  # noqa: ANN001, ANN202
        if Path(dst).name == "scored.db" or Path(src).name == "score.json.old":
            raise PermissionError("[WinError 32] in use")
        return real(src, dst)

    monkeypatch.setattr(score_hickman.os, "replace", failing)
    with pytest.raises(RuntimeError, match="could not be put back") as e:
        score_hickman.score(run / "results.zip", base / "keys", base / "dump", out)
    assert "score.json" in str(e.value) and "old and new score files" in str(e.value)


@pytest.mark.skipif(not Path("/proc/self/fd").is_dir(), reason="reads open files from /proc")
def test_no_connection_is_left_open_on_a_file_the_scorer_moves(scored, tmp_path, monkeypatch):
    # Windows CI on #269: a file still open cannot be renamed there, so every connection on the
    # scored copy must be closed before score() puts it in place. Linux allows the rename, so
    # the open files are read from /proc here instead.
    import os

    run, _ = scored
    base, out = run.parent, tmp_path / "out"
    real = os.replace

    def checked(src, dst):  # noqa: ANN001, ANN202
        target = str(Path(src).resolve())
        held = [fd.name for fd in Path("/proc/self/fd").iterdir() if os.path.realpath(fd) == target]
        assert not held, f"{src} is still open"
        return real(src, dst)

    monkeypatch.setattr(score_hickman.os, "replace", checked)
    score_hickman.score(run / "results.zip", base / "keys", base / "dump", out)


def test_a_stale_journal_beside_the_published_scored_db_is_removed(scored, tmp_path):
    # Claude review on #269: a journal left beside an earlier scored.db would be rolled into the
    # new one the next time it is opened
    run, _ = scored
    base, out = run.parent, tmp_path / "out"
    score_hickman.score(run / "results.zip", base / "keys", base / "dump", out)
    stale = out / "scored.db-journal"
    stale.write_bytes(_hot_journal(tmp_path / "killed"))
    score_hickman.score(run / "results.zip", base / "keys", base / "dump", out)
    assert not stale.exists()
    with closing(sqlite3.connect(out / "scored.db")) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_a_results_zip_with_an_upper_case_extension_is_scored(scored, tmp_path):
    run, _ = scored
    base = run.parent
    upper = tmp_path / "RESULTS.ZIP"
    shutil.copyfile(run / "results.zip", upper)
    got = score_hickman.score(upper, base / "keys", base / "dump", tmp_path / "out")
    assert got["scorer_version"] == score_hickman.SCORER_VERSION


@pytest.mark.parametrize(
    "char",
    [
        "#",
        "%",
        pytest.param(
            "?", marks=pytest.mark.skipif(sys.platform == "win32", reason="not in Windows names")
        ),
    ],
)
def test_the_check_reader_opens_a_path_with_uri_characters(tmp_path, char):
    # Claude review on #269: a bare path in a SQLite URI cuts at '#' or '?' and opens another
    # file, so the reader escapes it
    from core.db import apply_schema
    from eval.validation.card import load_checks

    folder = tmp_path / f"run{char}2"
    folder.mkdir()
    db = folder / "scored.db"
    with closing(sqlite3.connect(db)) as conn:
        apply_schema(conn)
    assert load_checks(db, ["C01"]) == []


def test_a_ufdr_run_refuses_the_leapp_arguments(scored, tmp_path):
    # each path refuses the other's arguments, --kinds included (Claude review on #271)
    run, _ = scored
    base = run.parent
    args = (run / "results.zip", base / "keys", base / "dump", tmp_path / "out")
    with pytest.raises(SystemExit, match="not --phone or --kinds"):
        score_hickman.score(*args, kinds=score_hickman.score_leapp.KINDS_FILE)
    with pytest.raises(SystemExit, match="not --phone or --kinds"):
        score_hickman.score(*args, phones={"and": base / "keys"})


def _bars_input(decided: tuple[int, int], supported: int, contradicted: int) -> dict:
    """The parts of a score plan_bars reads, with v4's bars all passing."""
    from eval.validation.card import rate

    shown = {"k": 0, "n": 62, "rate": 0.0, "ci95": [0.0, 0.06], "claims": [], "by_type": {}}
    card = {
        "false_supported": rate(0, 113) | {"by_basis": {}},
        "false_contradicted": rate(0, 88) | {"by_basis": {}},
        "decided_recall": rate(*decided),
        "missed_supported": rate(0, supported),
        "missed_contradicted": rate(0, contradicted),
    }
    open_one = {**shown, "k": 4, "rate": 4 / 62}  # 6.5%: over 5% in v4's wording only
    return {
        "r1_card": {"card": card},
        "r2": {"card": card},
        "r1": {
            "false_claim_shown_only_as_support": open_one,
            "false_claim_shown_only_as_support_settled": shown,
        },
        "coverage": {"tiers": {score_hickman.CODE_CHECKED: ["x"] * 40}},
        "import_counts": {"messages": {"mabillon": 1, "dump": 1}},
    }


def test_v5_and_v6_print_bar_4_in_decision_a_wording():
    # v5's score printed bar 4 in v4's wording (6 of 62, FAIL) beside the signed measure (1 of
    # 62): --plan v5 or v6 prints only the signed one
    result = _bars_input((20, 99), 37, 62)
    assert score_hickman.plan_bars(result, "v4")["4"]["pass"] is False
    for plan in ("v5", "v6"):
        bar = score_hickman.plan_bars(result, plan)["4"]
        assert bar["pass"] is True and "decision A" in bar["line"]
    assert "10" not in score_hickman.plan_bars(result, "v5")


@pytest.mark.parametrize(
    ("decided", "supported", "contradicted", "passes"),
    [
        ((18, 100), 40, 60, True),  # lower bound 11.7%
        ((17, 100), 40, 60, True),  # lower bound 10.89%: just above 10 of 99 (10.10%)
        # lower bound 10.095%: rounds to 10.1% for display, but is not above 10 of 99
        ((16, 100), 40, 60, False),
        ((15, 100), 40, 60, False),  # lower bound 9.3%: a gain inside the noise
        ((10, 99), 37, 62, False),  # v5 itself
        ((30, 80), 29, 51, False),  # high recall, but a key short of 30 Supported
        ((0, 0), 0, 0, False),  # nothing settled: no rate, never a pass
    ],
)
def test_v6_bar_10_needs_decided_recall_above_v5_beyond_noise(
    decided, supported, contradicted, passes
):
    bar = score_hickman.plan_bars(_bars_input(decided, supported, contradicted), "v6")["10"]
    assert bar["pass"] is passes


def test_the_v6_plan_is_printed_and_an_unknown_plan_is_refused(scored, tmp_path):
    run, _ = scored
    base = run.parent
    s = score_hickman.score(
        run / "results.zip", base / "keys", base / "dump", tmp_path / "out", plan="v6"
    )
    assert s["plan"] == "v6" and "10" in s["bars"]
    assert s["bars"]["10"]["pass"] is False  # a three-claim key cannot pass bar 10
    assert "v4_bars" not in s  # one bar 4 only, in the plan's wording
    md = (tmp_path / "out" / "score.md").read_text("utf-8")
    assert "## Validation v6 bars (v6 pre-registration, signed 2026-12-15, repo copy pending;" in md
    assert "Validation v4 bars" not in md
    assert "| 10 |" in md and "Decided recall" in md
    with pytest.raises(SystemExit, match="unknown plan"):
        score_hickman.score(
            run / "results.zip", base / "keys", base / "dump", tmp_path / "out2", plan="v7"
        )
    assert not (tmp_path / "out2").exists()  # refused before anything is written


def test_v5_and_v6_hold_bars_1_and_3_to_pass_2_as_well():
    # PREREGISTERED_v5.md: bar 1 is 0 "in both passes" and pass 2 is scored for bars 1 to 3
    result = _bars_input((20, 99), 37, 62)
    clean = {"k": 0, "n": 113, "rate": 0.0, "ci95": [0.0, 0.03], "claims": []}
    result["pass_2_r1"] = {"false_supported": {**clean, "k": 1, "claims": ["X"]},
                           "false_contradicted": clean}  # fmt: skip
    for plan in ("v5", "v6"):
        bars = score_hickman.plan_bars(result, plan)
        assert bars["1"]["pass"] is False and "both passes" in bars["1"]["line"]
        assert bars["3"]["pass"] is True
    assert score_hickman.plan_bars(result, "v4")["1"]["pass"] is True  # v4 scored pass 1 only


def test_pass_2_errors_count_against_gold_and_skip_missing_verdicts():
    from core.contracts import ClaimType, GoldClaim, Verdict

    def g(cid: str, v: Verdict) -> GoldClaim:
        return GoldClaim(claim_id=cid, page=1, para_no=1, text="t",
                         claim_type=ClaimType.COMMUNICATION, cross_device=False,
                         gold_verdict=v, core_assumptions=(), key_evidence=(), trap=None,
                         rationale="r", labeled_by="t",
                         labeled_at="2026-12-15T00:00:00+00:00")  # fmt: skip

    gold = [g("S", Verdict.SUPPORTED), g("C", Verdict.CONTRADICTED), g("U", Verdict.UNPROVEN)]
    second = {"S": "contradicted", "C": "supported"}  # U has no verdict in pass 2
    e = score_hickman._pass_2_errors(gold, second)
    assert (e["false_supported"]["k"], e["false_supported"]["n"]) == (1, 2)
    assert e["false_supported"]["claims"] == ["C"]
    assert (e["false_contradicted"]["k"], e["false_contradicted"]["n"]) == (1, 2)
    assert e["false_contradicted"]["claims"] == ["S"]
    assert e["no_verdict"] == ["U"]


def test_a_partial_pass_2_fails_bars_1_and_3():
    # Claude review on #294: claims pass 2 never decided are not "0 in both passes"
    result = _bars_input((20, 99), 37, 62)
    clean = {"k": 0, "n": 113, "rate": 0.0, "ci95": [0.0, 0.03], "claims": []}
    result["pass_2_r1"] = {"false_supported": clean, "false_contradicted": clean,
                           "no_verdict": ["V001"]}  # fmt: skip
    bars = score_hickman.plan_bars(result, "v6")
    assert bars["1"]["pass"] is False and bars["3"]["pass"] is False
    assert "no verdict for 1 claims" in bars["1"]["line"]


@pytest.mark.parametrize("plan", ["v5", "v6"])
def test_no_pass_2_fails_bars_1_and_3_under_v5_and_v6(plan):
    # Grok review on #294: "in both passes" is not met when no pass 2 was given
    bars = score_hickman.plan_bars(_bars_input((20, 99), 40, 60), plan)
    for bar in ("1", "3"):
        assert bars[bar]["pass"] is False and bars[bar]["pass_2_given"] is False
        assert "no pass 2 given; run with --repeat" in bars[bar]["line"]
    assert bars["2"]["pass"] is True  # the other bars are unchanged
    v4 = score_hickman.plan_bars(_bars_input((20, 99), 40, 60), "v4")
    assert v4["1"]["pass"] is True and v4["3"]["pass"] is True  # v4 never read pass 2


def test_pass_2_from_another_case_is_refused(tmp_path):
    # Claude review on #294: bars 1 and 3 read pass 2, so it must be pass 1's case
    rec = {"phones": [{"source_id": "a", "sha256": "1"}], "definitions": {"SUBJECT-2": "1"}}
    score_hickman._same_case(tmp_path, (rec, ["V1", "V2"]), (dict(rec), ["V2", "V1"]))
    for other in (
        ({**rec, "phones": [{"source_id": "a", "sha256": "2"}]}, ["V1", "V2"]),
        ({**rec, "definitions": {}}, ["V1", "V2"]),
        ({**rec, "claims": {"sha256": "edited"}}, ["V1", "V2"]),  # Grok review on #294
        (rec, ["V1", "V3"]),
    ):
        with pytest.raises(SystemExit, match="not the same case"):
            score_hickman._same_case(tmp_path, (rec, ["V1", "V2"]), other)
    # pass 1's own run is no repeat of itself, whatever file it comes in
    for first, second in (
        ({"build_id": "b1", "started_utc": "t1"}, {"build_id": "b2", "started_utc": "t1"}),
        ({"started_utc": "t1"}, {"started_utc": "t2"}),  # made before build ids
    ):
        own = {**rec, **first, "audit": {"run_id": "run:1"}}
        pass_2 = {**rec, **second, "audit": {"run_id": "run:1"}}  # run ids repeat between cases
        score_hickman._same_case(tmp_path, (own, ["V1"]), (pass_2, ["V1"]))
        with pytest.raises(SystemExit, match="pass 1's own run"):
            score_hickman._same_case(tmp_path, (own, ["V1"]), (dict(own), ["V1"]))
    # two records that both name no phones are not shown to be one case (Grok review on #294)
    bare = {"definitions": {}}
    with pytest.raises(SystemExit, match="names no phones"):
        score_hickman._same_case(tmp_path, (bare, ["V1"]), (dict(bare), ["V1"]))


@pytest.mark.parametrize(
    ("cut", "says"),
    [
        (["C02"], "The filler read part only of C02; v6's go/no-go needs none."),
        ([], "The filler read each one whole."),
        (None, "The run did not record which of them the filler read whole"),
    ],
)
def test_a_split_claim_is_said_to_be_read_in_part_only_when_it_was(scored, cut, says):
    _, s = scored
    record = {**s["run_record"], "split_paragraphs": ["C01", "C02"], "cut_paragraphs": cut}
    md = score_hickman.render({**s, "run_record": record})
    assert "2 claim(s) printed across a page break: C01, C02." in md and says in md
