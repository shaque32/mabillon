"""The menu on every page, read whole, and the words for a file's kind and coverage.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

from eval.fidelity.case_standing import stack
from eval.fidelity.page_tree import Node
from eval.fidelity.phone_zones import ANSWERS, ON_CASE_PAGE, QUESTION, WHY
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


@rule(SCREEN, "a.pill, span.pill")
def _where_the_ai_ran(r: PageReader, n: Node) -> None:
    """The bar: the pages are drawn with no cloud key, so it says that every step runs on this
    computer, and only when the log holds no question sent to the cloud."""
    sent = any(action == "cloud.sent" for _, _, _, action, *_ in r.words.log)
    r.same(
        n,
        "⟦Questions from this case were sent to Anthropic.⟧Cloud AI used"
        if sent
        else "⟦Every model step runs on this computer⟧On this computer",
    )


def zone_question(r: PageReader, n: Node) -> None:
    """The question about each phone's time zone, once for a phone whose file states one: the form
    with its three answers, or the answer given with the form folded under it."""
    z = r.zones
    why = f" {WHY}" if z.stated.keys() - z.now.keys() else ""
    kids = stack(r, n, [("div.k-gh", f"Each phone's time zone{why}"), ("div.zq-list", None)])
    if len(kids) != 2:
        return
    choices = " ".join(f"⟦{k}⟧{v}" for k, v in ANSWERS.items())  # what each saves, and says
    applies = (
        "A change applies when you run the audit again."
        if r.words.run
        else "It applies when you run the audit."
    )
    boxes = stack(r, kids[1], [("div.zone-phone", None)] * len(z.stated))
    for (i, zone), box in zip(z.stated.items(), boxes, strict=False):
        label = r.facts.phones[i].label
        want = [("p.zq-phone", f"{label} {i}"), ("p.zq-ask", QUESTION.format(zone))]
        if i in z.now:
            answer, by, at = z.now[i]
            by = by.removeprefix("expert:")
            want.append(("p.zone-answer", f"{ANSWERS[answer]}, answered by {by} on {r.stamp(at)}."))
            if means := ON_CASE_PAGE.get(answer):
                want.append(("div.k-limit", means))
            fold = f"Change the answer for {label} You can change it. {applies} {choices} Save"
            want.append(("details.zq-change", fold))
        else:
            want.append(("form.zq-form", f"{choices} Save"))
        stack(r, box, want)
        named = [x.attrs.get("value") for x in box.find("input") if x.attrs.get("name") == "device"]
        if named != [i] or box.attrs.get("id") != f"zone-{i}":
            r.fault("wrong text", box, ", ".join(map(str, named)), f"a form for {i}")
