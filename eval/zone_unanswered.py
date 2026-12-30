"""One line for `make eval`: what the runs decide with the phone-zone question unanswered.

Every eval run answers the phone-zone question (core/audit/zone_hold.py) "Yes, it kept this
zone" for every phone at case setup, before the audit, as an examiner would on these synthetic
cases (eval/run_pipeline.run_once). That keeps the numbers `make eval` printed before the hold.
So nobody reads those numbers alone, this runs the same model-free audits with no expert again,
with the question unanswered, and prints one line: how many claims they decide (supported or
contradicted), out of how many the answered runs decided.

The answered runs are the ones `make eval` already wrote: case01's run before the simulated
expert (eval/out/case01/model_free/unreviewed/) and each signed case's run (eval/out/<case>/
signed_sheet/). Run them first. The unanswered runs go to --out and print nothing. Never the
hidden case02.

    python -m eval.zone_unanswered --cases case01 case03 case04 case05 case06
"""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
from pathlib import Path

from core.contracts import Prediction, Verdict
from eval import run_pipeline as rp
from eval.run_eval import load_jsonl

DECIDED = frozenset({Verdict.SUPPORTED, Verdict.CONTRADICTED})
LINE = "With the phone-zone question unanswered: {n} of {m} decided ({scope})."


def answered_predictions(case: str) -> Path:
    """Where `make eval` wrote the case's answered run with no expert decision in it."""
    if case == "case01":
        return Path("eval/out/case01/model_free/unreviewed/predictions.jsonl")
    return Path("eval/out") / case / "signed_sheet" / "predictions.jsonl"


def sheet(case: str) -> Path:
    """The sheet the answered run used: eval/gold/<case>/assumptions.jsonl, as `make eval`."""
    path = Path("eval/gold") / case / "assumptions.jsonl"
    if not path.exists():
        raise SystemExit(f"zone_unanswered: {case} has no signed sheet at {path}")
    return path


def decided(preds: list[Prediction]) -> int:
    return sum(1 for p in preds if p.verdict in DECIDED)


def unanswered(case: str, out: Path) -> list[Prediction]:
    """The same model-free audit with no expert, the phone-zone question left unanswered."""
    with contextlib.redirect_stdout(io.StringIO()):
        return rp.run_once(
            case, "model-free", "accept", out / case, sheet(case), "none", zone_answer=None
        )


def scope(cases: list[str]) -> str:
    names = ["case01 before review" if c == "case01" else c for c in cases]
    return ", ".join(names) + "; model-free, no expert"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", nargs="+", required=True)
    parser.add_argument("--out", type=Path, default=Path("eval/out/zone_unanswered"))
    args = parser.parse_args(argv)
    n = m = 0
    for case in args.cases:
        if case == "case02" or rp.is_hidden(case):
            raise SystemExit(f"zone_unanswered: {case} is hidden; it is never run here")
        path = answered_predictions(case)
        answered = load_jsonl(path, Prediction)
        if not answered:
            raise SystemExit(f"zone_unanswered: no answered run at {path}; run make eval first")
        held = unanswered(case, args.out)
        if len(held) != len(answered):
            raise SystemExit(f"zone_unanswered: {case}: {len(held)} claims, not {len(answered)}")
        m += decided(answered)
        n += decided(held)
    print(LINE.format(n=n, m=m, scope=scope(args.cases)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
