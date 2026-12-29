"""What the phone-zone hold (core/audit/zone_hold.py) costs on a large phone. One command, no
model, no key, no network:

    python -m eval.zone_hold_timing

It builds the scripted demo case with eval.large_phone's 200,000 invented messages and 20,000
calls on its first phone (a phone whose zone only its file states, America/New_York), adds
three claims over those records (two a whole month long, one a day long), and audits them and
the demo's own claims model-free (the demo's scripted labels), once with the hold and once
without, each in a fresh copy of the case and a fresh program. It prints seconds per claim:
the whole audit's with the hold on and off, and the hold's own work (the time it spends judging
other zones and pairs, ZoneHold.seconds). The bars, on the hold's own work: under 2 seconds a
claim on the demo's claims and on the day-long one, under 10 seconds on a month-long window.
Nothing here is a gate: `make check` does not run it.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

from core.casework import cases
from core.contracts import ClaimType
from core.db import connect
from eval import demo, large_phone

ACTOR = "expert:Mabillon timing setup"
BAR_S = 2.0
MONTH_BAR_S = 10.0
MODES = ("on", "off")
# The invented records fall in 2024 and 2025 (eval/large_phone.py); acc:big:0 is the busiest
# contact. Month windows are read in the zone the file states, as a claim with no zone is.
NY_JUNE = {
    "start_utc": "2025-06-01T04:00:00Z",
    "end_utc": "2025-07-01T03:59:59.999999Z",
    "raw": "in June 2025",
    "tz": "America/New_York",
}
NY_DAY = {
    "start_utc": "2025-06-15T04:00:00Z",
    "end_utc": "2025-06-16T03:59:59.999999Z",
    "raw": "on June 15, 2025",
    "tz": "America/New_York",
}
# claim id -> (text, claim type, template, params); person:petrov maps to the phone's owner
CLAIMS: dict[str, tuple[str, ClaimType, str, dict]] = {
    "M01": (
        "PETROV had no contact with the busiest number in June 2025.",
        ClaimType.ABSENCE,
        "no_contact",
        {"account_ids": ["acc:big:0"], "person_ids": ["person:petrov"], "window": NY_JUNE},
    ),
    "M02": (
        "PETROV exchanged at least one message with the busiest number in June 2025.",
        ClaimType.COUNT,
        "message_count",
        {
            "account_ids": ["acc:big:0"],
            "person_ids": ["person:petrov"],
            "count_op": "ge",
            "device_ids": ["dev:item1"],
            "expected_count": 1,
            "window": NY_JUNE,
        },
    ),
    "M03": (
        "PETROV exchanged at least one message with the busiest number on June 15, 2025.",
        ClaimType.COUNT,
        "message_count",
        {
            "account_ids": ["acc:big:0"],
            "person_ids": ["person:petrov"],
            "count_op": "ge",
            "device_ids": ["dev:item1"],
            "expected_count": 1,
            "window": NY_DAY,
        },
    ),
}
MONTH, DAY = ("M01", "M02"), ("M03",)


def build(root: Path) -> None:
    # unanswered: the demo answers "Yes, it kept this zone" at setup, and with that answer the
    # hold never runs, so the timing would time nothing (overseer's probe, 2026-12-25)
    home = demo.cases_dir(root / "base")
    home.mkdir(parents=True, exist_ok=True)
    demo.build_scripted(home, zone_answer=None)
    (case,) = cases.list_cases(home)
    large_phone.fill(case.db)
    conn = connect(case.db)
    try:
        (para,) = conn.execute("SELECT id FROM govdoc_paragraphs ORDER BY id LIMIT 1").fetchone()
        from core.review import actions

        for cid, (text, kind, _template, _params) in CLAIMS.items():
            actions.add_claim(conn, cid, para, text, kind, ACTOR)
    finally:
        conn.close()


def _components(conn, mode: str):  # noqa: ANN001, ANN202 - pipeline.Components
    from core.audit.assumptions import Proposal
    from eval.run_pipeline import sheet_people

    comps = demo._components(conn, demo.load_gold())
    people = sheet_people(conn)
    mine = {}
    for cid, (_text, _kind, template, params) in CLAIMS.items():
        p = dict(params, person_ids=[people.get(x, x) for x in params["person_ids"]])
        mine[cid] = [Proposal(template, p, True)]
    builder = comps.assumptions  # core.audit.assumptions.TemplateAssumptionBuilder
    inner = builder._filler

    class Filler:
        @property
        def drops(self) -> list:
            return inner.drops

        def __call__(self, claim, allowed):  # noqa: ANN001, ANN204
            return mine.get(claim.id) or inner(claim, allowed)

    builder._filler = Filler()
    return dataclasses.replace(comps, zone_hold=mode == "on")


def run_mode(root: Path, mode: str, claim_ids: list[str] | None = None) -> dict[str, object]:
    """Audit the claims (every claim when none are named) in a fresh copy of the case, in this
    process; seconds per claim."""
    from core import pipeline
    from core.audit import zone_hold
    from core.review.status import claim_states

    folder = root / f"{mode}-{'-'.join(claim_ids or ['all'])}"
    shutil.rmtree(folder, ignore_errors=True)
    shutil.copytree(root / "base", folder)
    (case,) = cases.list_cases(demo.cases_dir(folder))
    conn = connect(case.db)
    comps = _components(conn, mode)
    took: dict[str, float] = {}
    hold_s: dict[str, list[float]] = {}  # claim -> [the hold's own seconds, judged, runs]
    last = [time.perf_counter(), 0.0, 0, 0]
    holds: list[zone_hold.ZoneHold] = []
    build = zone_hold.ZoneHold.build.__func__  # type: ignore[attr-defined]

    def keep_build(cls, c):  # noqa: ANN001, ANN202
        holds.append(build(cls, c))
        return holds[-1]

    zone_hold.ZoneHold.build = classmethod(keep_build)  # type: ignore[method-assign]

    def progress(done: int, total: int, decision) -> None:  # noqa: ANN001
        now = time.perf_counter()
        took[decision.claim_id] = now - last[0]
        spent = [sum(h.seconds for h in holds), sum(h.reruns for h in holds)]
        spent.append(sum(h.ran for h in holds))
        hold_s[decision.claim_id] = [a - b for a, b in zip(spent, last[1:], strict=True)]
        last[:] = [now, *spent]

    t = time.perf_counter()
    pipeline.run_audit(
        conn, comps, claim_ids=claim_ids, config={"demo": "scripted"}, progress=progress
    )
    whole = time.perf_counter() - t
    states = {
        s.claim.id: (
            s.decision.verdict.value if s.decision else None,
            len(zone_hold.held_results(s.checks)),
        )
        for s in claim_states(conn)
        if s.claim.id in took
    }
    conn.close()
    shutil.rmtree(folder, ignore_errors=True)
    return {"mode": mode, "took": took, "hold": hold_s, "whole": whole, "states": states}


def table(rows: dict[str, dict]) -> str:
    def group(name: str, ids: list[str]) -> str:
        cells = []
        for mode in MODES:
            took = rows[mode]["took"]
            cells.append(sum(took[i] for i in ids) / len(ids))
        extra = cells[0] - cells[1]
        own = [rows["on"]["hold"].get(i, [0.0, 0, 0]) for i in ids]
        mine = sum(x[0] for x in own) / len(ids)
        bar = MONTH_BAR_S if set(ids) <= set(MONTH) else BAR_S
        met = "met" if mine < bar else "MISSED"
        return (
            f"| {name} ({len(ids)}) | {cells[0]:.2f} | {cells[1]:.2f} | {extra:+.2f} | "
            f"{mine:.2f} | {sum(x[1] for x in own)} / {sum(x[2] for x in own)} | "
            f"{bar:g} s: {met} |"
        )

    took = rows["on"]["took"]
    ordinary = sorted(i for i in took if i not in CLAIMS)
    out = [
        "| Claims | Hold on (s/claim) | Hold off (s/claim) | On less off (s/claim) |"
        " The hold's own work (s/claim) | Zones and pairs judged / check runs | Bar, own work |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for cid in (*MONTH, *DAY):
        if cid in took:
            kind = "month" if cid in MONTH else "day"
            out.append(group(f"{cid}, {CLAIMS[cid][2]}, {kind}", [cid]))
    if ordinary:
        out.append(group("Demo's own claims", ordinary))
        out += [group(f"  {cid}", [cid]) for cid in ordinary]
    return "\n".join(out)


def estimate(root: Path, claim_ids: list[str] | None = None) -> list[dict[str, object]]:
    """Without running the hold: for each check result the hold would read (a pass or fail in a
    zone only the file states), one plain run's seconds and how many reruns the hold makes at
    most (one per other offset, then one per pair), so the most it can add."""
    from core import pipeline
    from core.audit import zone_hold

    (case,) = cases.list_cases(demo.cases_dir(root / "base"))
    conn = connect(case.db)
    comps = _components(conn, "on")
    hold = zone_hold.ZoneHold.build(conn)
    out = []
    for claim in pipeline.load_claims(conn):
        if claim_ids and claim.id not in claim_ids:
            continue
        for a in comps.assumptions.build(claim):
            w = a.params.window
            for chk in comps.checks:
                applies = getattr(chk, "applies_to", None)
                if applies is not None and not applies(a):
                    continue
                t = time.perf_counter()
                r = chk.run(a, conn)
                took = time.perf_counter() - t
                read = r.outcome.value in ("pass", "fail") and bool(hold.phones(a))
                reruns = len(hold.others(w)) + len(hold.pairs(w)) if read and w else 0
                out.append(
                    {
                        "claim": claim.id,
                        "check": chk.name,
                        "outcome": r.outcome.value,
                        "run_s": round(took, 3),
                        "reruns_at_most": reruns,
                        "adds_at_most_s": round(took * reruns, 1),
                    }
                )
    conn.close()
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--mode", nargs=2, metavar=("FOLDER", "MODE"), help=argparse.SUPPRESS)
    ap.add_argument("--claims", nargs="*", help="audit only these claims (default: all)")
    ap.add_argument("--base", help="a folder this script built and kept (--keep), to reuse")
    ap.add_argument("--keep", help="build the case into this folder and keep it")
    ap.add_argument(
        "--estimate",
        action="store_true",
        help="time one plain run of each check and count the hold's reruns, without the hold",
    )
    a = ap.parse_args(argv)
    if a.mode:
        print(json.dumps(run_mode(Path(a.mode[0]), a.mode[1], a.claims or None)))
        return 0
    with tempfile.TemporaryDirectory(prefix="mabillon-zone-hold-") as tmp:
        root = Path(a.base or a.keep or tmp)
        if not a.base:
            print("Building the large phone (about a minute)...", flush=True)
            build(root)
        print(f"{platform.platform()}, Python {platform.python_version()}, {date.today()}")
        if a.estimate:
            for row in estimate(root, a.claims or None):
                print(json.dumps(row), flush=True)
            return 0
        rows: dict[str, dict] = {}
        for mode in MODES:
            print(f"  audit, hold {mode}...", flush=True)
            done = subprocess.run(  # noqa: S603
                [
                    sys.executable,
                    "-m",
                    "eval.zone_hold_timing",
                    "--mode",
                    str(root),
                    mode,
                    *(["--claims", *a.claims] if a.claims else []),
                ],
                stdout=subprocess.PIPE,
                text=True,
                check=True,
            )
            rows[mode] = json.loads(done.stdout.splitlines()[-1])
    judged = sum(x[1] for x in rows["on"]["hold"].values())
    if judged == 0:
        raise SystemExit(
            "zone_hold_timing: the hold judged no zone or pair, so it timed nothing (is the "
            "zone question answered in the case?)"
        )
    print(table(rows))
    for cid in rows["on"]["states"]:
        on, off = rows["on"]["states"][cid], rows["off"]["states"][cid]
        print(f"{cid}: hold on (verdict, results held) {on}, off {off}")
    print(f"whole audit: on {rows['on']['whole']:.1f} s, off {rows['off']['whole']:.1f} s")
    print(
        "The hold's own work is the time ZoneHold spends judging other zones and pairs (and the"
        " near miss's), beyond each check's one plain run. On less off holds it and the rest of"
        " the audit: a claim whose result now waits is no longer settled by its checks alone, so"
        " its records are retrieved and labeled as well."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
