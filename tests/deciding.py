"""A decision a test sends by hand, with what its page would send if it were drawn now.

A form that decides a verdict or a record carries what its page showed (core/review/as_shown.py),
and nothing is recorded without it. tests/test_verdict_signoff.py presses the pages themselves."""

from __future__ import annotations

from contextlib import closing

from core.db import connect
from core.review import as_shown
from core.review.status import claim_state
from ui.app import App, _claim_of


def drawn_now(app: App, path: str, form: dict[str, str]) -> dict[str, str]:
    if path not in ("/verdict", "/evidence/decide", "/evidence/confirm") or "seen" in form:
        return form
    assert app.case is not None
    with closing(connect(app.case.db)) as conn:
        if path == "/verdict":
            st = claim_state(conn, form["claim"])
            seen = as_shown.of_verdict(st) if st else ""
        else:
            st = _claim_of(conn, form["id"])
            seen = as_shown.of_item(conn, st, form["id"]) if st else ""
    return {**form, "seen": seen}
