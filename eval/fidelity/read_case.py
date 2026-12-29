"""The menu on every page, read whole, and the words for a file's kind and coverage.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

from eval.fidelity.page_tree import Node
from eval.fidelity.phone_zones import ANSWERS, ON_CASE_PAGE, QUESTION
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


@rule("home", "section.zone-question")
def _zone_question(r: PageReader, n: Node) -> object:
    """The question about each phone's time zone, once for a phone whose file states one, with the
    answer given."""
    z = r.zones
    if n is not r.root.find("section", "zone-question")[0]:
        r.fault("wrong text", n, "the question again", "the question once")
    r.each(n, n.find("h2"), ["Each phone's time zone"])
    choices = " ".join(f"⟦{k}⟧{v}" for k, v in ANSWERS.items())  # what each saves, and says
    want = []
    for i, zone in z.stated.items():
        said = f"{r.facts.phones[i].label} {i} "
        if i in z.now:
            answer, by, at = z.now[i]
            said += (
                f"{ANSWERS[answer]}, answered by {by.removeprefix('expert:')} on {r.stamp(at)}."
                f" {ON_CASE_PAGE.get(answer, '')} You can change it. A change applies when you run"
                " the audit again. "
            )
        want.append(f"{said}{QUESTION.format(zone)} {choices} Save")
    boxes = n.find("div", "zone-phone")
    r.each(n, boxes, want)
    for i, box in zip(z.stated, boxes, strict=False):
        named = [x.attrs.get("value") for x in box.find("input") if x.attrs.get("name") == "device"]
        if named != [i]:
            r.fault("wrong text", box, ", ".join(map(str, named)), f"a form for {i}")
    return GO
