"""Set up asks for every claim's pointers (core/claims/pointers.py), so one claim may not read the
dates of the whole document."""

from __future__ import annotations

from core.claims.pointers import pointers
from core.timeline import stated
from tests.test_claim_pointers import _at, _doc

DEFINED = 'On May 4, 2026, agents searched the storage unit (the "UNIT SEARCH").'


def test_the_documents_dates_are_read_once_for_all_claims(monkeypatch):
    """The only date stands at the start, so every claim looks back over the whole document."""
    rows = [(str(i), f"At 3:10 p.m., VANN texted ROSS {i} words.") for i in range(2, 300)]
    doc = _doc([("1", DEFINED), *rows, ("300", "At 9:15 p.m., ROSS called VANN twice.")])
    read = []
    spans = stated.date_spans
    monkeypatch.setattr(stated, "date_spans", lambda t: read.append(t) or spans(t))
    claims = {
        "At 9:15 p.m., ROSS called VANN.": "date_before",
        "ROSS called VANN after the shop closed at 9:15 p.m.": "date_before",
        "ROSS called VANN two days after the UNIT SEARCH.": "defined",
    }
    dates = {}
    for text, kind in list(claims.items()) * 20:
        (p,) = pointers(text, _at(300), doc, (), dates)
        assert (p.kind, p.paragraph_id) == (kind, _at(1))
    in_doc = {p.text for p in doc}
    assert sum(t in in_doc for t in read) <= len(doc)


def test_a_label_in_a_paragraph_with_no_date_is_passed_over():
    undated = 'Agents searched the storage unit (the "UNIT SEARCH").'
    doc = _doc([("1", undated), ("2", DEFINED), ("3", "ROSS left.")])
    (p,) = pointers("ROSS called after the UNIT SEARCH.", _at(3), doc)
    assert (p.kind, p.paragraph_id) == ("defined", _at(2))
