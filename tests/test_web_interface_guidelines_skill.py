"""The vendored web-interface-guidelines skill stays pinned, bundled and script-free."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / ".claude" / "skills" / "web-interface-guidelines"
PINNED_SHA256 = "d246b026f4f29b5823a9cc857f9edf3d2507002e055e32040cadeaf3b38e0234"


def test_vendored_rules_match_the_pinned_upstream_file() -> None:
    data = (SKILL / "references" / "command.md").read_bytes()
    assert hashlib.sha256(data).hexdigest() == PINNED_SHA256


def test_skill_names_the_same_hash_it_is_checked_against() -> None:
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert f"SHA-256: `{PINNED_SHA256}`" in text


def test_skill_frontmatter_scopes_it_to_app_and_report_ui() -> None:
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    front = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert front is not None
    fields = dict(line.split(": ", 1) for line in front.group(1).splitlines())
    assert fields["name"] == "web-interface-guidelines"
    assert "ui/" in fields["description"] and "not for site/" in fields["description"]


def test_skill_ships_only_text_and_runs_nothing() -> None:
    files = sorted(p.relative_to(SKILL).as_posix() for p in SKILL.rglob("*") if p.is_file())
    assert files == ["LICENSE", "SKILL.md", "references/command.md"]


def test_skill_text_cannot_run_commands_or_widen_tools() -> None:
    skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    rules = (SKILL / "references" / "command.md").read_text(encoding="utf-8")
    for text in (skill, rules):
        assert "!`" not in text  # a bang-backtick line would run a shell command on load
        # so would a fenced block opened with a bang (```! or ~~~!)
        assert not re.search(r"^\s*(`{3,}|~{3,})\s*!", text, re.M)
    front = re.match(r"---\n(.*?)\n---\n", skill, re.S)
    assert front is not None
    assert "allowed-tools" not in front.group(1)
