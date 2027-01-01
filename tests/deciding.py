"""A decision a test sends by hand, with what its page would send if it were drawn now.

A form that decides a verdict, a record or a part of a claim carries what its page showed
(core/review/as_shown.py), and nothing is recorded without it. So does one that answers who a
phone's new user is (core/identity/phone_users.py). tests/test_verdict_signoff.py,
tests/test_parts_of_claim.py and tests/test_phone_user_forms.py press the pages themselves."""

from __future__ import annotations

import sqlite3
from contextlib import closing

from core import pipeline
from core.audit import search_card
from core.db import connect
from core.identity import phone_users
from core.review import as_shown
from core.review.status import claim_state
from ui import setup_phones
from ui.app import App, _claim_of

CARD = ("/claim-search/decide", "/claim-search/same-event")
DECIDES = ("/verdict", "/evidence/decide", "/evidence/confirm", *CARD)


def _on_the_card(conn: sqlite3.Connection, form: dict[str, str]) -> str:
    st = claim_state(conn, form["claim"])
    card = search_card.shown(conn, pipeline.view_run(conn), form["claim"])
    if not st or not card:
        return ""
    if "part" not in form:
        return as_shown.of_question(st, card)
    return next((as_shown.of_part(st, p) for p in card.parts if p.read.id == form["part"]), "")


def drawn_now(app: App, path: str, form: dict[str, str]) -> dict[str, str]:
    answers = path == "/stipulate" and "who" in form and "asked" not in form
    decides = path in DECIDES and "seen" not in form
    if not answers and not decides:
        return form
    assert app.case is not None
    with closing(connect(app.case.db)) as conn:
        if answers:
            people = phone_users.question(conn, form["device"], form["person"]).people
            return {**form, "asked": setup_phones.to_ask(people)}
        if path in CARD:
            seen = _on_the_card(conn, form)
        elif path == "/verdict":
            st = claim_state(conn, form["claim"])
            seen = as_shown.of_verdict(st) if st else ""
        else:
            st = _claim_of(conn, form["id"])
            seen = as_shown.of_item(conn, st, form["id"]) if st else ""
    return {**form, "seen": seen}
