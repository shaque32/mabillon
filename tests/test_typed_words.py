"""An examiner types what they like: a word Mabillon never prints, in any box of any form, never
costs them a page, the report, the request letter or a bundle, and Mabillon's own sentences still
never say it (core/report/record_names.py). Synthetic case01 only."""

from __future__ import annotations

import html
import json
import re
import sqlite3
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

from core.audit.invariants import FORBIDDEN_WORDS
from core.claims import extract, propose
from core.claims.whole import job as whole_job
from core.identity.links import link_id
from core.ingest import govdoc
from core.review import actions
from tests.test_record_words import (
    _audit,
    _case,
    _open_everywhere,
    _own,
    _pages,
    only_word_refusals,
)
from tests.test_start_case import get, post
from ui.app import App

__all__ = ["only_word_refusals"]

NAMES = (
    "Deleted messages",
    "DELETED",
    "the leader",
    "Leader",
    "innocent, or so",
    "(guilty)",
    "Leader's phone",
    "undeleted leadership",
    "deleted_chat.txt",
    "deleted.chat-Leader.txt",
    "“Not guilty”",
)

# Where each form's words are kept, and in how many rows at least.
KEPT = (
    ("exhibits", "label", 3),
    ("persons", "name", 1),
    ("person_aliases", "alias", 1),
    ("case_events", "name", 1),
    ("evidence_reviews", "reason", 2),
    ("verdicts", "override_note", 1),
    ("claims", "text", 2),
)


def _one(conn: sqlite3.Connection, sql: str, *args: str) -> str:
    return conn.execute(sql, args).fetchone()[0]


def _forms(conn: sqlite3.Connection, name: str) -> list[tuple[str, dict[str, str]]]:
    """Every form with a box for the examiner's own words, each filled with the name."""
    para, words = conn.execute("SELECT id, text FROM govdoc_paragraphs ORDER BY id").fetchone()
    claim, other, third = (
        r[0] for r in conn.execute("SELECT DISTINCT claim_id FROM verdicts ORDER BY 1 LIMIT 3")
    )
    items = [r[0] for r in conn.execute("SELECT id FROM evidence_items ORDER BY id LIMIT 3")]
    account, person = conn.execute(
        "SELECT a.id, p.id FROM accounts a, persons p WHERE NOT EXISTS (SELECT 1 FROM"
        " identity_links l WHERE l.account_id = a.id AND l.person_id = p.id) ORDER BY 1, 2"
    ).fetchone()
    held = _one(conn, "SELECT body FROM messages WHERE length(body) > 20 ORDER BY id")
    event = {"first_day": "2026-03-14", "paragraph": para}
    exhibit = {"split": "block", "paragraph": para}
    # added as written: "messages" in a claim makes the page ask which one it means
    typed = {"type": "event", "paragraph": para, "as_written": "1"}
    device = _one(conn, "SELECT id FROM devices")
    return [
        ("/exhibit/add", exhibit | {"label": name, "text": "we never spoke of this at all"}),
        ("/exhibit/add", exhibit | {"label": f"{name} 2", "text": f"{name}: {held}"}),
        ("/exhibit/add", exhibit | {"label": f"Ex. {name}", "text": f"{name}\n\n{held} 8:03 PM"}),
        ("/person/aliases", {"id": person, "aliases": name}),
        ("/person/add", {"name": f"Ann {name} Quinn"}),
        ("/event/add", event | {"name": f"{name} day", "defined_as": " ".join(words.split()[:6])}),
        ("/device/names", {"device": device, "names": name}),
        ("/stipulate", {"device": device, "person": f"Kim {name} Vale", "note": name}),
        ("/device/zone", {"device": device, "zone": "America/New_York", "note": name}),
        ("/evidence/decide", {"id": items[0], "status": "accepted", "reason": name}),
        ("/evidence/decide", {"id": items[1], "status": "dismissed", "reason": name}),
        ("/identity/link", {"account": account, "person": person, "note": name}),
        ("/identity/decide", {"id": link_id(account, person), "status": "rejected", "note": name}),
        ("/flag/add", {"claim": claim, "kind": "missed_record", "note": name, "record": name}),
        ("/verdict", {"claim": claim, "action": "confirm", "note": name}),
        ("/verdict", {"claim": other, "verdict": "unproven", "note": name}),
        ("/claim/edit", {"claim": third, "status": "edited", "text": f"They said {name}."}),
        ("/claim/add", typed | {"id": name, "text": f"He is {name}."}),
        # other words than the claim before it, which can be in the case by now
        ("/claim/add", typed | {"id": "D1", "text": f"He was {name}."}),
        ("/redecide", {}),
    ]


@pytest.mark.parametrize("name", NAMES)
def test_a_word_typed_in_any_form_refuses_no_page(tmp_path, only_word_refusals, name):  # noqa: F811
    conn = _case(tmp_path)
    conn.execute("DELETE FROM case_events")  # `_case` writes it straight in, with no log entry
    _audit(conn)
    forms = _forms(conn, name)
    app = App(tmp_path / "case01.db", "Dana Reyes", 8765, model_check=None)
    bad = []
    for path, form in forms:
        r = post(app, path, **form)
        to = urlsplit(r.header("Location") or "/")
        said = get(app, to.path, **dict(parse_qsl(to.query)))
        text = said.body.decode()
        if said.status != 200 or FORBIDDEN_WORDS.search(_own(text)):
            bad.append((path, form, said.status, text[:200]))
    r = get(app, "/claims", q=name)
    if r.status != 200:
        bad.append(("/claims?q", {}, r.status, r.body.decode()[:200]))
    assert not bad, json.dumps(bad, indent=1)
    for table, column, n in KEPT:  # each form was taken, not refused
        like = f"SELECT COUNT(*) FROM {table} WHERE instr({column}, ?) > 0"
        assert conn.execute(like, (name.split(",")[0],)).fetchone()[0] >= n, (table, column)
    ids = [r[0] for r in conn.execute("SELECT id FROM claims")]
    assert "D1" in ids
    # Every page calls a claim by its id, so one that holds a word is not taken.
    assert (name in ids) is not bool(FORBIDDEN_WORDS.search(name))
    letter = get(app, "/request-letter.txt")
    assert letter.status == 200, letter.body[:200]
    _open_everywhere(conn, tmp_path, "Dana Reyes")


@pytest.mark.parametrize("name", ["the leader", "Leader", "Deleted messages.", "“Not guilty”"])
def test_a_word_in_the_reason_for_removing_a_file_or_a_backups_folder(tmp_path, name):
    home = tmp_path / "cases"
    (home / "one").mkdir(parents=True)
    conn = _case(home / "one")
    for table in ("stipulations", "exhibit_matches", "exhibit_excerpts", "exhibits", "case_events"):
        conn.execute(f"DELETE FROM {table}")  # noqa: S608 - what would keep the file in the case
    conn.commit()
    conn.close()
    db = (home / "one" / "case01.db").rename(home / "one" / "case.db")
    conn = sqlite3.connect(db)
    app = App(home=home, expert="Dana Reyes", port=8765, model_check=None)
    post(app, "/case/open", case="one")
    post(app, "/case/backup", to=f"{tmp_path / name}/")  # the answer prints it with no slash
    said = get(app, "/")
    assert said.status == 200 and "Backed up" in _own(said.body.decode())
    assert list((tmp_path / name).iterdir())  # the backup was made
    post(app, "/case/remove_file", source="item2", reason=name)
    assert get(app, "/").status == 200
    assert conn.execute("SELECT 1 FROM sources WHERE id = 'item2'").fetchone() is None
    log = html.unescape(get(app, "/log").body.decode())
    assert name in log and not FORBIDDEN_WORDS.search(_own(log))
    assert _pages(app, each=1)[1] == []


def test_no_claim_gets_an_id_that_holds_a_word() -> None:
    """The three places a claim enters a case. Typed: `add_claim` refuses it (above). Proposed, from
    one paragraph or from the whole document (off as shipped): code makes the id from the
    paragraph's id, a hash and numbers, and no word of a document or a model goes in. Nothing
    takes a claim in from a file or a bundle."""
    root = Path(actions.__file__).parents[2]
    files = [p for part in ("core", "ui") for p in (root / part).rglob("*.py")]
    into = {p for p in files if re.search(r"INSERT[^\"]* INTO claims\b", p.read_text("utf-8"))}
    assert into == {Path(m.__file__) for m in (actions, propose, whole_job)}
    made = Path(extract.__file__).read_text("utf-8")
    assert 'claim_id, kind = f"claim:{paragraph.id}:{len(out) + 1}"' in made
    assert "id=claim_id," in made
    whole = Path(whole_job.__file__).read_text("utf-8")
    assert 'id=f"claim:{home.id}:{count[home.id]}"' in whole
    assert 'id=f"para:{key}:{r.page}:{r.para_no}"' in Path(govdoc.__file__).read_text("utf-8")
