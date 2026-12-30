"""The phone-zone hold made fast gives the same results: every stored check result (outcome,
detail, searched, records) and near miss of every claim, from one code tree and another. No
model, no key, no network. Each run takes the code tree to read as its first argument, so the
same script runs on this tree and on the commit before the hold was made fast:

    python eval/zone_hold_same.py signed REPO OUT.json         # case01, case03 to case06
    python eval/zone_hold_same.py dev REPO CASE.db OUT.json    # a development phone's stored run
    python eval/zone_hold_same.py compare A.json B.json

`signed` builds each signed case and audits it model-free with the hold on, as
eval/run_pipeline.py's model-free run does on its signed sheet. `dev` opens a development
phone's case database read-only and replays its stored assumption-filler answers (no model),
then runs each claim's checks and near miss with the hold as core/pipeline.py does. `compare`
prints the claims compared and every difference. Never case02.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

SIGNED = ("case01", "case03", "case04", "case05", "case06")


def _use(repo: str) -> None:
    sys.path.insert(0, repo)
    os.chdir(repo)  # the eval reads its synthetic cases by relative path
    import core

    if not str(Path(core.__file__).resolve()).startswith(str(Path(repo).resolve())):
        raise SystemExit(f"core is read from {core.__file__}, not {repo}")


def _stored(conn: sqlite3.Connection) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for cid, verdict in conn.execute(
        "SELECT claim_id, verdict FROM verdicts ORDER BY rowid"
    ).fetchall():
        out[cid] = {"verdict": verdict, "checks": []}
    for cid, rid, name, outcome, searched, recs, srcs, detail in conn.execute(
        "SELECT a.claim_id, c.id, c.check_name, c.outcome, c.searched, c.record_ids_json,"
        " c.source_ids_json, c.detail FROM check_results c JOIN assumptions a"
        " ON a.id = c.assumption_id ORDER BY a.claim_id, c.id"
    ):
        out.setdefault(cid, {"verdict": None, "checks": []})["checks"].append(
            [rid, name, outcome, searched, json.loads(recs), json.loads(srcs), detail]
        )
    return out


def signed(repo: str, out: str) -> None:
    _use(repo)
    import eval.run_pipeline as rp
    from core import pipeline
    from eval.simulated_expert import GoldKey

    res: dict[str, dict] = {}
    t0 = time.time()
    for case in SIGNED:
        with tempfile.TemporaryDirectory(prefix="zone-same-") as d:
            conn = rp.build_case(case, Path(d) / "x.db")
            gold = GoldKey(rp.load_jsonl(rp.gold_path(case), rp.GoldClaim))
            comps = rp.model_free_components(conn, rp.assumption_sheet(case), gold)
            pipeline.run_audit(conn, comps)
            for cid, rec in _stored(conn).items():
                res[f"{case}:{cid}"] = rec
            conn.close()
    Path(out).write_text(json.dumps(res, indent=0, sort_keys=True))
    print(out, len(res), "claims", round(time.time() - t0, 1), "s")


def dev(repo: str, db: str, out: str) -> None:
    """As /tmp/zs/dev4.py replayed a stored run: the filler's stored answers, no model."""
    _use(repo)
    from core.audit import checks as checks_mod
    from core.audit import zone_hold
    from core.audit.assumption_filler import LocalAssumptionFiller
    from core.audit.assumptions import TemplateAssumptionBuilder
    from core.pipeline import load_claims

    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    stored = dict(
        conn.execute(
            "SELECT prompt, raw_output FROM model_calls WHERE model_run_id LIKE 'mr:assumptions%'"
            " AND outcome != 'error'"
        )
    )
    by_claim = dict(
        conn.execute(
            "SELECT json_extract(a.payload_json, '$.claim_id'), m.raw_output FROM audit_log a,"
            " json_each(json_extract(a.payload_json, '$.model_calls.ids')) j JOIN model_calls m"
            " ON m.id = j.value WHERE a.action = 'pipeline.claim'"
            " AND j.value LIKE 'mc:mr:assumptions%'"
        )
    )

    class Replay:
        run_id = "mr:replay"
        claim: str | None = None

        def generate(self, prompt: str, schema: object) -> str:
            if prompt in stored:
                return stored[prompt]
            if self.claim in by_claim:
                return by_claim[self.claim]
            raise RuntimeError("no stored answer")

    model = Replay()
    builder = TemplateAssumptionBuilder(LocalAssumptionFiller(model, conn))  # type: ignore[arg-type]
    checks = checks_mod.create(conn)
    hold = zone_hold.ZoneHold.build(conn)
    judge = getattr(hold, "judge", None)
    try:
        from core.audit.checks._common import reads_kept
    except ImportError:  # the tree before the hold was made fast
        from contextlib import nullcontext

        def reads_kept(conn: sqlite3.Connection):  # type: ignore[no-redef]  # noqa: ANN202, ARG001
            return nullcontext()

    def run_all(made: list) -> list:
        got = []
        for a in made:
            for chk in checks:
                applies = getattr(chk, "applies_to", None)
                if applies is None or applies(a):
                    got.append(judge(chk, a, conn) if judge else chk.run(a, conn))
        return got

    res: dict[str, dict] = {}
    t0 = time.time()
    for claim in load_claims(conn):
        model.claim = claim.id
        try:
            made = list(builder.build(claim))
        except Exception as exc:  # noqa: BLE001  (a stored answer that no longer replays)
            res[claim.id] = {"skip": type(exc).__name__}
            continue
        rows = []
        with reads_kept(conn):
            done = []
            for a in made:
                for chk in checks:
                    applies = getattr(chk, "applies_to", None)
                    if applies is not None and not applies(a):
                        continue
                    done.append(hold.check(chk, a, conn))
            near = []
            for chk in checks:
                if getattr(chk, "after", None) is not None:
                    near += hold.after(chk, made, tuple(done), conn, run_all)
        for r in [*done, *near]:
            rows.append(
                [r.id, r.check_name, r.outcome.value, r.searched, list(r.record_ids),
                 list(r.source_ids), r.detail]
            )  # fmt: skip
        res[claim.id] = {"checks": rows}
    Path(out).write_text(json.dumps(res, indent=0, sort_keys=True))
    print(out, len(res), "claims", hold.reruns, "judged", round(time.time() - t0, 1), "s")


def compare(a_path: str, b_path: str) -> int:
    a, b = json.loads(Path(a_path).read_text()), json.loads(Path(b_path).read_text())
    diffs = [k for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]
    results = sum(len(v.get("checks", [])) for v in a.values())
    near = sum(1 for v in a.values() for c in v.get("checks", []) if c[1] == "nearest_record")
    held = sum(
        1 for v in a.values() for c in v.get("checks", []) if "Waits for the examiner" in c[6]
    )
    print(
        f"{a_path} vs {b_path}: {len(a)} claims, {results} check results ({held} held, "
        f"{near} near misses); claims that differ: {len(diffs)} {diffs[:10]}"
    )
    return 1 if diffs else 0


def main(argv: list[str]) -> int:
    # paths as given, before a run reads from its code tree's folder
    argv = [argv[0], argv[1], *(str(Path(x).resolve()) for x in argv[2:])] if argv else argv
    if argv[:1] == ["signed"]:
        signed(argv[1], argv[2])
    elif argv[:1] == ["dev"]:
        dev(argv[1], argv[2], argv[3])
    elif argv[:1] == ["compare"]:
        return compare(argv[1], argv[2])
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
