"""The fast phone-zone hold (traced judging) against the hold as signed and first built, on a
fixed set of invented logs (eval/zone_hold_random.py), so a later check that reads a window in a
new way cannot pass unnoticed (overseer, 2026-12-25). SYNTHETIC: every value is invented."""

from __future__ import annotations

import pytest

from eval import zone_hold_random


@pytest.mark.parametrize(
    "args",
    [
        ["--logs", "200", "--seed", "20261225"],
        ["--logs", "100", "--seed", "20261226", "--file-zone", "UTC"],
        ["--logs", "100", "--seed", "20261227", "--file-zone", "UTC", "--answer", "kept"],
    ],
)
def test_the_fast_hold_gives_what_every_zone_and_pair_gives(args, capsys) -> None:
    assert zone_hold_random.main([*args, "--jobs", "2"]) == 0
    out = capsys.readouterr().out
    assert "logs that differ: 0 []" in out
    if "--answer" not in args:
        held = int(out.split(" held,")[0].rsplit(" ", 1)[1])
        assert held > 0  # the logs exercise the hold
