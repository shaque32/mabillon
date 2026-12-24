"""The advisories the dependency-audit workflow ignores, and the facts each ignore rests on.

An ignored advisory is a known fault in a package Mabillon installs, let through because Mabillon
never runs the faulty part. These tests fail when that stops being true, or when the workflow
ignores one that is not listed here."""

from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "dependency-audit.yml"

# Advisory -> why it cannot be reached. Adding one is a security decision: it needs Arsh.
IGNORED = {
    "CVE-2026-137940": "Pillow's ImageMath, on a pixel from an opened image file; neither is used",
}
# The files that take a Pillow image, and from where: pdfium's own drawing of a PDF page. The one
# in eval/ draws synthetic pages only.
PILLOW_USED_IN = {"core/ingest/govdoc.py": "to_pil", "eval/synthetic/govdocs.py": "to_pil"}
# Every directory of Python that the installer ships.
SCANNED = ("account", "cli", "core", "eval", "ui")


def _shipped() -> list[Path]:
    """The Python files in those directories. Files of case02, the held-out case, are never
    opened (CLAUDE.md)."""
    files = []
    for d in SCANNED:
        here = [p for p in sorted((ROOT / d).rglob("*.py")) if "case02" not in p.as_posix()]
        assert here, d
        files += here
    return files


def _pillow_uses(source: str) -> set[str]:
    """Every way the source reaches Pillow: an import of it, by name or by import_module, and
    pdfium's to_pil."""
    uses: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            uses |= {a.name for a in node.names if a.name.split(".")[0] == "PIL"}
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "PIL":
            uses |= {f"{node.module}.{a.name}" for a in node.names}
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if re.fullmatch(r"PIL(\.\w+)*", node.value):
                uses.add(node.value)
        elif isinstance(node, ast.Attribute) and node.attr == "to_pil":
            uses.add("to_pil")
    return uses


def test_the_workflow_ignores_only_the_listed_advisories() -> None:
    steps = [
        line
        for line in WORKFLOW.read_text("utf-8").splitlines()
        if not line.lstrip().startswith("#")
    ]
    found = re.findall(r"--ignore-vuln[ =]+(\S+)", "\n".join(steps))
    assert sorted(found) == sorted(IGNORED)
    assert "\n".join(steps).count("--ignore") == len(IGNORED)
    assert "continue-on-error" not in "\n".join(steps)
    assert "||" not in "\n".join(steps) and "set +e" not in "\n".join(steps)


def test_every_directory_of_python_the_installer_ships_is_scanned() -> None:
    path = ROOT / "packaging" / "windows" / "stage.py"
    spec = importlib.util.spec_from_file_location("windows_stage_for_audit", path)
    assert spec and spec.loader
    stage = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(stage)
    top = {s.rstrip("/") for s in stage.SHIP}
    assert not {s for s in top if s.endswith(".py")}
    assert {d for d in top if any((ROOT / d).rglob("*.py"))} == set(SCANNED)


def test_pillow_is_reached_only_through_pdfiums_page_image() -> None:
    uses = {
        p.relative_to(ROOT).as_posix(): u
        for p in _shipped()
        if (u := _pillow_uses(p.read_text("utf-8")))
    }
    assert uses == {f: {how} for f, how in PILLOW_USED_IN.items()}


def test_every_way_to_reach_pillow_is_seen() -> None:
    for line, use in (
        ("from PIL import ImageMath", "PIL.ImageMath"),
        ("import PIL.ImageMath as m", "PIL.ImageMath"),
        ("from PIL.ImageMath import lambda_eval", "PIL.ImageMath.lambda_eval"),
        ("from PIL import Image", "PIL.Image"),
        ("m = import_module('PIL.ImageMath')", "PIL.ImageMath"),
        ("page.render().to_pil()", "to_pil"),
    ):
        assert _pillow_uses(line) == {use}, line
    assert _pillow_uses("x = 'a PIL of notes'") == set()
