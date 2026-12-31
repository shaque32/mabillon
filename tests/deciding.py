"""A decision a test sends by hand, with what its page would send if it were drawn now.

A form that decides a verdict or a record carries what its page showed (core/review/as_shown.py),
and nothing is recorded without it. So does one that answers who a phone's new user is
(core/identity/phone_users.py). tests/test_verdict_signoff.py and tests/test_phone_user_forms.py
press the pages themselves."""

from __future__ import annotations

from contextlib import closing

from core.db import connect
from core.identity import phone_users
from core.review import as_shown
from core.review.status import claim_state
from ui import setup_phones
from ui.app import App, _claim_of


def drawn_now(app: App, path: str, form: dict[str, str]) -> dict[str, str]:
    answers = path == "/stipulate" and "who" in form and "asked" not in form
    decides = path in ("/verdict", "/evidence/decide", "/evidence/confirm") and "seen" not in form
    if not answers and not decides:
        return form
    assert app.case is not None
    with closing(connect(app.case.db)) as conn:
        if answers:
            people = phone_users.question(conn, form["device"], form["person"]).people
            return {**form, "asked": setup_phones.to_ask(people)}
        if path == "/verdict":
            st = claim_state(conn, form["claim"])
            seen = as_shown.of_verdict(st) if st else ""
        else:
            st = _claim_of(conn, form["id"])
            seen = as_shown.of_item(conn, st, form["id"]) if st else ""
    return {**form, "seen": seen}
