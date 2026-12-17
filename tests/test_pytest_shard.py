"""CI splits the tests into parts by test file (tools/pytest_shard.py, workflow `checks`).
These check that every split gives each file exactly one part, the same on every machine, and that
the check after the parts catches a test run twice, run nowhere or not run at all."""

from __future__ import annotations

import json
import os
import random
import subprocess
import sys
from pathlib import Path

import pytest

from tools import pytest_shard as ps

ROOT = Path(__file__).resolve().parents[1]
FILES = [f"tests/test_{c}.py" for c in "abcdefghijklmnopqrstuvwxyz"]
PYTEST = [
    sys.executable,
    "-m",
    "pytest",
    "-q",
    "-p",
    "no:cacheprovider",
    "-p",
    "tools.pytest_shard",
]


@pytest.mark.parametrize("n", [1, 2, 3, 4, 7, 26, 40])
def test_every_file_gets_exactly_one_part_in_range(n: int) -> None:
    weights = {f: float(i % 5 + 1) for i, f in enumerate(FILES[:20])}  # six files have no time
    part = ps.assign(FILES, n, weights)
    assert sorted(part) == sorted(FILES)
    assert set(part.values()) <= set(range(1, n + 1))
    if n <= len(FILES):
        assert set(part.values()) == set(range(1, n + 1))  # no part is left empty


def test_the_split_does_not_depend_on_collection_order_or_repeats() -> None:
    weights = {f: float(len(f) * i % 11) for i, f in enumerate(FILES)}
    want = ps.assign(FILES, 4, weights)
    for seed in range(5):
        shuffled = FILES * 3
        random.Random(seed).shuffle(shuffled)  # noqa: S311 - fixed draws, not security
        assert ps.assign(shuffled, 4, weights) == want


def test_slow_files_are_spread_and_unknown_files_count_as_the_median() -> None:
    weights = {"tests/test_a.py": 100.0, "tests/test_b.py": 90.0, "tests/test_c.py": 10.0}
    files = ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py", "tests/new.py"]
    part = ps.assign(files, 2, weights)
    assert part["tests/test_a.py"] != part["tests/test_b.py"]
    # The new file counts as 90 (the median), not as nothing: it goes beside test_b (90 + 90),
    # and test_c fills up the other part (100 + 10).
    assert part["tests/new.py"] == part["tests/test_b.py"]
    assert part["tests/test_c.py"] == part["tests/test_a.py"]


@pytest.mark.parametrize("bad", ["", "4", "0/4", "5/4", "1/0", "a/b", "1/2/3", "-1/4"])
def test_a_bad_shard_value_is_refused(bad: str) -> None:
    with pytest.raises(ValueError):
        ps.parse_shard(bad)


def test_the_checked_in_time_table_reads() -> None:
    table = ps.load_weights()
    assert table, "tools/test_shard_weights.json is missing or empty"
    assert all(k.startswith("tests/") and k.endswith(".py") for k in table)
    assert all(v >= 0 for v in table.values())


# ---------------------------------------------------------------- the check after the parts


def _records(n: int = 3, plat: str = "Windows") -> list[dict]:
    tests = [f"{f}::t{i}" for f in FILES[:9] for i in range(3)]
    part = ps.assign((ps.file_of(t) for t in tests), n, {})
    out = []
    for k in range(1, n + 1):
        kept = [t for t in tests if part[ps.file_of(t)] == k]
        out.append(
            {
                "format": ps.FORMAT, "platform": plat, "shard": k, "of": n, "exitstatus": 0,
                "collected": list(tests), "selected": list(kept), "ran": list(kept),
                "seconds": {},
            }
        )  # fmt: skip
    return out


def test_parts_that_ran_everything_once_pass() -> None:
    assert ps.check(_records() + _records(2, "Linux"), {"Windows": 3, "Linux": 2}) == []


def test_a_missing_part_fails() -> None:
    rs = _records()[:-1]
    assert any("want parts 1..3" in p for p in ps.check(rs))
    assert any("ran in no part" in p for p in ps.check(rs))


def test_a_missing_platform_or_a_different_part_count_fails() -> None:
    assert any("Linux: no part records" in p for p in ps.check(_records(), {"Linux": 2}))
    assert any("want 4" in p for p in ps.check(_records(), {"Windows": 4}))


def test_a_test_run_in_two_parts_fails() -> None:
    rs = _records()
    stray = rs[0]["ran"][0]
    rs[1]["ran"].append(stray)
    rs[1]["selected"].append(stray)
    assert any(f"{stray} ran in parts 1 and 2" in p for p in ps.check(rs))


def test_a_kept_test_that_did_not_run_fails() -> None:
    rs = _records()
    rs[2]["ran"].pop()
    problems = ps.check(rs)
    assert any("part 3: ran differs from kept" in p for p in problems)
    assert any("ran in no part" in p for p in problems)


def test_parts_that_collected_different_suites_fail() -> None:
    rs = _records()
    rs[1]["collected"] = rs[1]["collected"][:-1]
    assert any("part 2: collected a different suite" in p for p in ps.check(rs))


def test_a_part_whose_tests_failed_fails() -> None:
    rs = _records()
    rs[0]["exitstatus"] = 1
    assert any("part 1: pytest exit status 1" in p for p in ps.check(rs))


# ---------------------------------------------------------------- the plugin, end to end


def _write_suite(root: Path) -> None:
    for i in range(5):
        body = "\n".join(f"def test_{j}():\n    assert True\n" for j in range(i + 1))
        (root / f"test_m{i}.py").write_text(body, encoding="utf-8")
    (root / "test_skip.py").write_text(
        "import pytest\n\n@pytest.mark.skip(reason='kept on purpose')\ndef test_s():\n    pass\n",
        encoding="utf-8",
    )


def test_real_parts_together_run_the_whole_suite_once(tmp_path: Path) -> None:
    suite = tmp_path / "suite"
    suite.mkdir()
    _write_suite(suite)
    env = {**os.environ, "PYTHONPATH": str(ROOT) + os.pathsep + os.environ.get("PYTHONPATH", "")}
    out = tmp_path / "out"
    for k in (1, 2, 3):
        res = subprocess.run(  # noqa: S603 - fixed code, this interpreter
            [*PYTEST, "--shard", f"{k}/3", "--shard-out", str(out / f"p{k}.json"), str(suite)],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
        )  # fmt: skip
        assert res.returncode == 0, res.stdout + res.stderr
        assert f"shard {k}/3:" in res.stderr
    records = [json.loads((out / f"p{k}.json").read_text(encoding="utf-8")) for k in (1, 2, 3)]
    assert ps.check(records, {records[0]["platform"]: 3}) == []
    assert len(records[0]["collected"]) == 16  # 1+2+3+4+5 tests and the skipped one
    assert sum(len(r["ran"]) for r in records) == 16
    assert ps.main(["check", str(out), "--expect", f"{records[0]['platform']}=3"]) == 0


def test_shard_out_without_shard_is_refused(tmp_path: Path) -> None:
    env = {**os.environ, "PYTHONPATH": str(ROOT) + os.pathsep + os.environ.get("PYTHONPATH", "")}
    res = subprocess.run(  # noqa: S603 - fixed code, this interpreter
        [*PYTEST, "--shard-out", str(tmp_path / "x.json"), "--collect-only", str(tmp_path)],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert res.returncode != 0
    assert "--shard-out needs --shard" in res.stdout + res.stderr
