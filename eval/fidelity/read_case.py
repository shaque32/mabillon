"""The menu on every page, read whole, and the words for a file's kind and coverage.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

from eval.fidelity.page_tree import Node
from eval.fidelity.read_words import GO, PageReader, rule

KINDS = {
    "ufdr": "Cellebrite UFDR",
    "leapp": "iLEAPP or ALEAPP output",
    "govdoc": "Government document",
}
COVERAGE = {
    "full_extraction": "Full extraction",
    "curated_report": "Curated report",
    "unknown": "Not known (cannot show absence)",
}


def words(s: str) -> str:
    return "Not known" if s == "unknown" else s.replace("_", " ").capitalize()


# ---------------------------------------------------------------- the menu on every screen page

SCREEN = "home claims claim evidence front identities selection timeline gaps"
BAR = ["Claims", "Report", "Set up and run"]
MENU = [
    *["Case", "Claims", "Report", "Request letter", "Identities", "Exhibits", "Selection"],
    *["Timeline", "Gaps", "Set up and run", "Audit log", "Activity", "All cases"],
]


@rule(SCREEN, "nav.tabs")
def _menu(r: PageReader, n: Node) -> object:
    """Every page of the case, once, and the name of the one that is open."""
    r.listed(n, [r.said(a) for a in n.find("a")], BAR + MENU, "the menu")
    here = {"home": "Case", "claim": "Claims", "evidence": "Claims", "front": "Report"}.get(r.kind)
    r.listed(
        n, [r.said(x) for x in n.find("span", "cur")], [here or r.kind.capitalize()], "the menu"
    )
    return GO
