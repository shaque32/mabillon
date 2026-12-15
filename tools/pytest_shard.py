"""Run one part of the test suite, split by test file the same way on every machine, so CI can
run the parts at once (.github/workflows/checks.yml), and check afterwards that the parts ran
every test exactly once.

As a pytest plugin (only when asked for; a plain `make test` runs everything, as before):

    python -m pytest -p tools.pytest_shard --shard 2/4 --shard-out shard-2.json

Every part collects the whole suite, then keeps the test files given to it. A file is never
split, so a module's fixtures run once. Files go to parts by their recorded run time
(tools/test_shard_weights.json, seconds per file): the slowest file first, each to the part with
the least time so far, ties to the lowest part. A file with no recorded time counts as the
median. The split depends only on the collected files and that table, so every part computes the
same one. The table only balances the parts: an old or missing time can make a part slower, never
drop or repeat a test.

--shard-out writes what this part saw: every collected test id, the ones it kept, the ones that
ran (each test that reached setup, skipped ones included) and seconds per file.

    python tools/pytest_shard.py check DIR      # every part ran, together the whole suite, once
    python tools/pytest_shard.py weights DIR    # a new time table from the parts' seconds

Standard library only: the check runs on a machine with nothing installed.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

WEIGHTS = Path(__file__).with_name("test_shard_weights.json")
FORMAT = "mabillon-test-shard/1"


# ---------------------------------------------------------------- the split


def file_of(nodeid: str) -> str:
    """A test id's file, as pytest writes it (forward slashes on every OS)."""
    return nodeid.split("::", 1)[0]


def parse_shard(value: str) -> tuple[int, int]:
    """'2/4' -> (2, 4); parts count from 1."""
    try:
        k_s, n_s = value.split("/")
        k, n = int(k_s), int(n_s)
    except ValueError:
        raise ValueError(f"--shard takes K/N, such as 2/4, not {value!r}") from None
    if n < 1 or not 1 <= k <= n:
        raise ValueError(f"--shard {value}: need 1 <= K <= N")
    return k, n


def assign(files: Iterable[str], n: int, weights: Mapping[str, float]) -> dict[str, int]:
    """Each file's part, 1..n: longest recorded time first, to the part with the least time so
    far (ties to the lowest part). Files with no time count as the median recorded time."""
    names = sorted(set(files))
    known = [float(weights[f]) for f in names if f in weights]
    default = statistics.median(known) if known else 1.0
    cost = {f: float(weights.get(f, default)) for f in names}
    load = [0.0] * n
    out: dict[str, int] = {}
    for f in sorted(names, key=lambda f: (-cost[f], f)):
        i = min(range(n), key=lambda j: (load[j], j))
        out[f] = i + 1
        load[i] += cost[f]
    return out


def load_weights(path: Path = WEIGHTS) -> dict[str, float]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {str(k): float(v) for k, v in data["seconds"].items()}


# ---------------------------------------------------------------- the plugin


def pytest_addoption(parser: Any) -> None:
    g = parser.getgroup("shard", "run one part of the suite (tools/pytest_shard.py)")
    g.addoption("--shard", default=None, help="K/N: run part K of N, split by test file")
    g.addoption("--shard-out", default=None, help="write what this part saw to this JSON file")


def pytest_configure(config: Any) -> None:
    value = config.getoption("--shard")
    if value is None:
        if config.getoption("--shard-out"):
            raise SystemExit("--shard-out needs --shard")
        return
    try:
        k, n = parse_shard(value)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    config.pluginmanager.register(_Shard(k, n, config.getoption("--shard-out")), "mabillon-shard")


def _trylast(fn: Any) -> Any:
    """Run after the other collection hooks (-k, -m), so a part splits what is left to run."""
    try:
        import pytest
    except ImportError:  # the check and weights commands run without pytest
        return fn
    return pytest.hookimpl(trylast=True)(fn)


class _Shard:
    def __init__(self, k: int, n: int, out: str | None) -> None:
        self.k, self.n, self.out = k, n, out
        self.collected: list[str] = []
        self.selected: list[str] = []
        self.ran: list[str] = []
        self.seconds: dict[str, float] = {}

    @_trylast
    def pytest_collection_modifyitems(self, config: Any, items: list[Any]) -> None:
        self.collected = [it.nodeid for it in items]
        part = assign((file_of(i) for i in self.collected), self.n, load_weights())
        keep = [it for it in items if part[file_of(it.nodeid)] == self.k]
        drop = [it for it in items if part[file_of(it.nodeid)] != self.k]
        if drop:
            config.hook.pytest_deselected(items=drop)
        items[:] = keep
        self.selected = [it.nodeid for it in keep]
        files = len({file_of(i) for i in self.selected})
        sys.stderr.write(
            f"shard {self.k}/{self.n}: {files} test files, "
            f"{len(keep)} of {len(self.collected)} tests\n"
        )

    def pytest_runtest_logreport(self, report: Any) -> None:
        if report.when == "setup":
            self.ran.append(report.nodeid)
        f = file_of(report.nodeid)
        self.seconds[f] = self.seconds.get(f, 0.0) + float(report.duration)

    def pytest_sessionfinish(self, exitstatus: int) -> None:
        if not self.out:
            return
        record = {
            "format": FORMAT,
            "platform": platform.system(),
            "shard": self.k,
            "of": self.n,
            "exitstatus": int(exitstatus),
            "collected": self.collected,
            "selected": self.selected,
            "ran": self.ran,
            "seconds": {f: round(s, 3) for f, s in sorted(self.seconds.items())},
        }
        path = Path(self.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- check and weights


def _records(paths: Iterable[Path]) -> list[dict[str, Any]]:
    out = []
    for p in paths:
        for f in sorted(p.rglob("*.json")) if p.is_dir() else [p]:
            data = json.loads(f.read_text(encoding="utf-8"))
            if data.get("format") == FORMAT:
                data["_file"] = str(f)
                out.append(data)
    return out


def check(records: list[dict[str, Any]], expect: Mapping[str, int] | None = None) -> list[str]:
    """Problems with a set of part records, grouped by platform; [] when every platform's parts
    all ran, collected the same suite, each ran just what it kept, and together ran every
    collected test exactly once. expect: platform -> part count that must be there."""
    problems: list[str] = []
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        groups.setdefault(r["platform"], []).append(r)
    for plat, want in (expect or {}).items():
        if plat not in groups:
            problems.append(f"{plat}: no part records")
        elif {r["of"] for r in groups[plat]} != {want}:
            have = sorted({r["of"] for r in groups[plat]})
            problems.append(f"{plat}: parts say N={have}, want {want}")
    for plat, rs in sorted(groups.items()):
        ns = {r["of"] for r in rs}
        if len(ns) != 1:
            problems.append(f"{plat}: parts disagree on N: {sorted(ns)}")
            continue
        n = ns.pop()
        ks = sorted(r["shard"] for r in rs)
        if ks != list(range(1, n + 1)):
            problems.append(f"{plat}: want parts 1..{n} once each, have {ks}")
        full = rs[0]["collected"]
        if len(set(full)) != len(full):
            problems.append(f"{plat}: the collected list repeats a test id")
        for r in rs:
            if r["collected"] != full:
                problems.append(f"{plat} part {r['shard']}: collected a different suite")
            if sorted(r["ran"]) != sorted(r["selected"]):
                missing = sorted(set(r["selected"]) - set(r["ran"]))
                extra = sorted(set(r["ran"]) - set(r["selected"]))
                problems.append(
                    f"{plat} part {r['shard']}: ran differs from kept "
                    f"(not run {len(missing)} {missing[:3]}, unexpected {len(extra)} {extra[:3]})"
                )
            if r["exitstatus"] != 0:
                problems.append(f"{plat} part {r['shard']}: pytest exit status {r['exitstatus']}")
        seen: dict[str, int] = {}
        for r in rs:
            for t in r["ran"]:
                if t in seen:
                    problems.append(f"{plat}: {t} ran in parts {seen[t]} and {r['shard']}")
                seen[t] = r["shard"]
        missing = [t for t in full if t not in seen]
        extra = [t for t in seen if t not in set(full)]
        if missing:
            problems.append(f"{plat}: {len(missing)} collected tests ran in no part: {missing[:5]}")
        if extra:
            problems.append(f"{plat}: {len(extra)} tests ran that were not collected: {extra[:5]}")
    return problems


def merged_seconds(records: list[dict[str, Any]], platform_name: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for r in records:
        if r["platform"] == platform_name:
            for f, s in r["seconds"].items():
                out[f] = out.get(f, 0.0) + float(s)
    return {f: round(s, 1) for f, s in sorted(out.items())}


def _expect(values: list[str]) -> dict[str, int]:
    out = {}
    for v in values:
        plat, _, n = v.partition("=")
        out[plat] = int(n)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="every part ran, together the whole suite, once")
    c.add_argument("paths", nargs="+", type=Path)
    c.add_argument(
        "--expect", action="append", default=[], metavar="PLATFORM=N",
        help="a platform whose N parts must all be there, e.g. Windows=4",
    )  # fmt: skip
    w = sub.add_parser("weights", help="print a time table from the parts' seconds")
    w.add_argument("paths", nargs="+", type=Path)
    w.add_argument("--platform", default="Windows", help="whose times to use (default Windows)")
    a = ap.parse_args(argv)
    records = _records(a.paths)
    if a.cmd == "check":
        problems = check(records, _expect(a.expect))
        for p in problems:
            print(f"FAIL {p}")
        if problems:
            return 1
        by: dict[str, list[dict[str, Any]]] = {}
        for r in records:
            by.setdefault(r["platform"], []).append(r)
        for plat, rs in sorted(by.items()):
            sizes = ", ".join(
                f"part {r['shard']} {len(r['ran'])} tests {sum(r['seconds'].values()):.0f} s"
                for r in sorted(rs, key=lambda r: r["shard"])
            )
            print(f"ok {plat}: {len(rs[0]['collected'])} tests, each run once ({sizes})")
        return 0
    seconds = merged_seconds(records, a.platform)
    if not seconds:
        print(f"no part records for {a.platform}", file=sys.stderr)
        return 1
    table = {"platform": a.platform, "seconds": seconds}
    sys.stdout.write(json.dumps(table, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
