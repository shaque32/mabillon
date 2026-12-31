"""Step 4 of Set up and run, when a name does not tell who it is (ui/setup_phones.py,
ui/setup_forms.py): one person with two phones, a name put right, somebody else named in a user's
place, and a page that stayed open while the phone's user changed. The rules themselves are in
test_phone_user.py. Synthetic case01."""

from __future__ import annotations

import sqlite3
from html.parser import HTMLParser

import pytest

from core.contracts import CheckOutcome, ClaimType
from core.identity.phone_users import STATED
from core.review import actions
from tests.test_phone_user import _decided
from tests.test_setup_page import (  # noqa: F401 - app, conn, made and inputs are fixtures
    FOUR,
    app,
    conn,
    fresh,
    inputs,
    logged,
    made,
    message,
    post,
    propose,
    said,
    step,
    words,
)
from ui.app import App

EXPERT = "expert:Test Expert"
ONE, TWO = "dev:item1", "dev:item2"
IPHONE, GALAXY = "Apple iPhone 13", "Samsung Galaxy S22"
TELEGRAM = "acct:item1:Telegram:5551234"
ASKS = "Not recorded: this name could mean somebody already named in this case. Say who it is."


class _Fields(HTMLParser):
    """The fields a browser would send with each form of a page, by the form's address or, for the
    form under the phones, its id; and the choices each group of radios gives."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.sent: dict[str, list[dict[str, str]]] = {}
        self.choices: dict[str, list[tuple[str, str, bool]]] = {}
        self.required: set[str] = set()
        self._form: dict[str, str] | None = None
        self._who: dict[str, str] = {}  # the form named by the form attribute
        self._label: list[str] | None = None
        self._radio: tuple[str, str, bool] | None = None
        self.legends: list[str] = []
        self._legend: list[str] | None = None
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "form":
            self._form = self._who if a.get("id") == "who" else {}
            self.sent.setdefault(a["action"], []).append(self._form)
        elif tag == "input":
            to = self._who if a.get("form") == "who" else self._form
            if a.get("type") == "radio":
                self._radio = (a["name"], a["value"], "checked" in a)
                if "required" in a:
                    self.required.add(a["name"])
                if "checked" in a and to is not None:
                    to[a["name"]] = a["value"]
            elif a.get("type") != "checkbox" and to is not None and "name" in a:
                to[a["name"]] = a.get("value", "")
        elif tag == "label":
            self._label = []
        elif tag == "legend":
            self._legend = []
        elif tag == "small":
            self.handle_data(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self._form = None
        elif tag == "label" and self._label is not None:
            if self._radio is not None:
                name, value, on = self._radio
                text = " ".join("".join(self._label).split())
                self.choices.setdefault(name, []).append((value, text, on))
            self._label = self._radio = None
        elif tag == "legend" and self._legend is not None:
            self.legends.append(" ".join("".join(self._legend).split()))
            self._legend = None

    def handle_data(self, data: str) -> None:
        for into in (self._label, self._legend):
            if into is not None:
                into.append(data)


def _send(app: App, page: str, nth: int = -1, action: str = "/stipulate", **typed: str) -> str:  # noqa: F811
    """Fill in a form as the page draws it, all its fields sent, and press its button. Returns the
    page that follows."""
    form = _Fields(page).sent[action][nth]
    r = post(app, action, **{**form, **typed})
    assert r.status == 303
    return step(app, "owners")


def _people(conn: sqlite3.Connection) -> dict[str, str]:  # noqa: F811
    return dict(conn.execute("SELECT id, name FROM persons ORDER BY id"))


def _users(conn: sqlite3.Connection) -> dict[str, tuple[str, str]]:  # noqa: F811
    """Phone -> its user's id and name, where one stands confirmed."""
    return {
        d: (pid, name)
        for d, pid, name in conn.execute(
            "SELECT s.subject_id, p.id, p.name FROM stipulations s JOIN persons p"
            " ON p.id = s.person_id WHERE s.status = 'confirmed' ORDER BY s.subject_id"
        )
    }


def _whose(conn: sqlite3.Connection) -> list[str]:  # noqa: F811
    """Whom each confirmed account is tied to."""
    return [
        name
        for (name,) in conn.execute(
            "SELECT p.name FROM identity_links l JOIN persons p ON p.id = l.person_id"
            " WHERE l.status = 'confirmed'"
        )
    ]


# ---------------------------------------------------------------- one name, two phones


def _twice(app: App, name: str = "Marcus Reyes", again: str = "") -> str:  # noqa: F811
    """Both phones' users named in one press, the same person."""
    both = {f"person.{ONE}": name, f"person.{TWO}": again or name}
    return _send(app, step(app, "owners"), **both)


def test_the_same_name_on_two_phones_is_asked_about_and_nothing_saved(app, conn):  # noqa: F811
    page = _twice(app)
    assert said(page) == f"{ASKS} Go to the phone"
    assert f"/setup?open=owners#dev-{TWO}" in page
    assert _people(conn) == {} and logged(conn, "stipulation.confirm") == []
    form = _Fields(page)
    assert form.legends == ["Who is Marcus Reyes?"]  # only the second one waits for an answer
    each = form.choices[f"who.{TWO}"]
    assert [(text, on) for _value, text, on in each] == [
        (f"Marcus Reyes Who used the {IPHONE}.", False),
        ("Another person Whom this case does not have yet.", False),
    ]
    assert form.required == {f"who.{TWO}"}
    sent = form.sent["/stipulate"][-1]
    assert (sent[f"person.{ONE}"], sent[f"person.{TWO}"]) == ("Marcus Reyes", "Marcus Reyes")


def test_yes_makes_one_person_with_two_phones(app, conn):  # noqa: F811
    propose(conn, ("4", "communication", "REYES sent a message."))
    page = _twice(app)
    (same, _text, _on), _other = _Fields(page).choices[f"who.{TWO}"]
    _send(app, page, **{f"who.{TWO}": same})
    assert message(app) == ""  # said once
    users = _users(conn)
    assert users[ONE] == users[TWO] and list(_people(conn).values()) == ["Marcus Reyes"]
    page = step(app, "owners")
    for other in (GALAXY, IPHONE):  # each phone names the other one
        said_of = f"Marcus ReyesREYES in 1 claim. Also used the {other}. Stipulated by Test Expert"
        assert words(page).count(said_of) == 1


def test_no_makes_two_people_of_one_name(app, conn):  # noqa: F811
    page = _twice(app)
    page = _send(app, page, **{f"who.{TWO}": "new"})
    assert said(page) == (f"Saved. Marcus Reyes used the {IPHONE}, Marcus Reyes used the {GALAXY}.")
    users = _users(conn)
    assert users[ONE][0] != users[TWO][0] and len(_people(conn)) == 2
    for other in (GALAXY, IPHONE):
        assert f"Not the person of that name who used the {other}." in words(page)
    assert "Who is" not in words(step(app, "owners"))


UNTOLD = "The audit cannot tell which one {} means, so it does not check who it was."


def test_a_name_that_fits_two_people_is_nobodys(app, conn):  # noqa: F811
    """The audit gives such a name to neither of them, so no line may say whose it is."""
    propose(
        conn,
        ("4", "communication", "REYES sent a message."),
        ("4", "communication", "PETROV wrote to REYES."),
    )
    page = _send(app, _twice(app), **{f"who.{TWO}": "new"})
    assert said(page) == f"Saved. Marcus Reyes used the {IPHONE}, Marcus Reyes used the {GALAXY}."
    fits = "REYES, in ¶4.1 and ¶4.2, fits more than one person here. "
    fits += "The audit cannot tell which one these 2 claims mean, so it does not check who it was."
    assert words(page).count(fits) == 1
    same = _users(conn)[ONE][0]
    page = _send(app, page, 1, person="Marcus Reyes", who="new")  # asks who that is
    page = _send(app, page, 1, who=same)  # one person after all
    assert said(page) == "Saved. REYES in 2 claims is Marcus Reyes."
    assert "more than one person" not in words(page)


def test_a_surname_two_users_share_is_nobodys_and_a_full_name_is(app, conn):  # noqa: F811
    propose(conn, ("4", "communication", "DANIEL PETROV sent a message."))
    page = _twice(app, "Daniel Petrov", "Ivan Petrov")
    if f"who.{TWO}" in _Fields(page).choices:
        page = _send(app, page, **{f"who.{TWO}": "new"})
    assert [name for _id, name in _users(conn).values()] == ["Daniel Petrov", "Ivan Petrov"]
    # the claim writes the whole name, which is not Ivan's
    assert said(page) == f"Saved. Daniel Petrov used the {IPHONE}, Ivan Petrov used the {GALAXY}."
    assert "more than one person" not in words(page)
    propose(conn, ("4", "communication", "PETROV sent a message."))
    page = step(app, "owners")
    fits = "PETROV, in ¶4.2, fits more than one person here. "
    assert words(page).count(fits + UNTOLD.format("this claim")) == 1


@pytest.mark.parametrize("third", [False, True])
def test_an_answer_can_be_changed_either_way(app, conn, third):  # noqa: F811
    """Two people said to be two turn out to be one, and the other way round: then the second one
    is asked about, who had left the case."""
    page = _send(app, _twice(app), **{f"who.{TWO}": "new"})
    first, second = _users(conn)[ONE][0], _users(conn)[TWO][0]
    page = _send(app, page, 1, person="Marcus Reyes", who="new")
    each = _Fields(page).choices["who"]
    assert [text for _v, text, _on in each if "Who used" in text] == [
        f"Marcus Reyes Who used the {IPHONE}."
    ]
    _send(app, page, 1, who=first)
    assert _users(conn)[TWO] == _users(conn)[ONE] == (first, "Marcus Reyes")
    assert len(_people(conn)) == 1
    page = _send(app, step(app, "owners"), 1, person="Marcus Reyes", who="new")
    assert [(v, text) for v, text, _on in _Fields(page).choices["who"][-3:]] == [
        (first, "Still Marcus Reyes Only the name changes: the same person used this phone."),
        (second, f"Marcus Reyes Named before as the user of the {GALAXY}."),
        ("new", "Another person Whom this case does not have yet."),
    ]
    _send(app, page, 1, who="new" if third else second)
    users = _users(conn)
    assert users[ONE][0] == first != users[TWO][0] and len(_people(conn)) == 2
    assert (users[TWO][0] == second) is not third


def test_an_answer_left_out_is_asked_for_again(app, conn):  # noqa: F811
    page = _send(app, _twice(app))  # a browser stops it, a page sent by hand does not
    assert said(page).startswith(ASKS) and f"who.{TWO}" in _Fields(page).choices
    assert _people(conn) == {}


def test_a_name_that_fits_nobody_is_saved_without_a_question(app, conn):  # noqa: F811
    page = _twice(app, "Daniel Petrov", "Marcus Reyes")
    assert said(page).startswith("Saved.")
    assert _Fields(page).legends == ["What changes?"] * 2  # of the forms that change them
    assert [name for _id, name in _users(conn).values()] == ["Daniel Petrov", "Marcus Reyes"]


def _third(conn: sqlite3.Connection) -> str:  # noqa: F811
    """A third phone, the model of the first one: another report of it, or its twin."""
    with conn:
        conn.execute(
            "INSERT INTO sources (id, kind, fidelity, extraction_type, file_name, sha256,"
            " imported_at_utc) SELECT 'item3', kind, fidelity, extraction_type, 'item3.xlsx', ?,"
            " imported_at_utc FROM sources WHERE id = 'item1'",
            ("3" * 64,),
        )
        conn.execute(
            "INSERT INTO devices (id, source_id, locator, label, model, os_version, timezone)"
            " SELECT 'dev:item3', 'item3', locator, label, model, os_version, timezone FROM devices"
            " WHERE id = ?",
            (ONE,),
        )
    return "dev:item3"


def test_three_phones_are_asked_about_together_and_an_answer_given_stays(app, conn):  # noqa: F811
    """Phones of one model are told apart by their files."""
    three = _third(conn)
    names = {f"person.{d}": "Marcus Reyes" for d in (ONE, TWO, three)}
    page = _send(app, step(app, "owners"), **names)
    form = _Fields(page)
    assert set(form.choices) == {f"who.{TWO}", f"who.{three}"}
    for d in (TWO, three):
        assert form.choices[f"who.{d}"][0][1] == (
            f"Marcus Reyes Who used the {IPHONE} in item1.xlsx."
        )
    # the second phone was another man's, so the third may be his too: asked again, with him in it
    page = _send(app, page, **{f"who.{TWO}": "new", f"who.{three}": "new"})
    form = _Fields(page)
    assert _people(conn) == {}
    assert [on for _v, _text, on in form.choices[f"who.{TWO}"]] == [False, True]  # it stays given
    each = form.choices[f"who.{three}"]
    assert [text for _v, text, _on in each] == [
        f"Marcus Reyes Who used the {IPHONE} in item1.xlsx.",
        f"Marcus Reyes Who used the {GALAXY}.",
        "Another person Whom this case does not have yet.",
    ]
    assert not any(on for _v, _text, on in each)
    page = _send(app, page, **{f"who.{three}": each[1][0]})
    assert said(page).startswith("Saved.")
    users = _users(conn)
    assert users[TWO] == users[three] != users[ONE]


def test_a_refused_time_zone_brings_an_answer_back_as_it_was(app, conn):  # noqa: F811
    with conn:
        conn.execute("UPDATE devices SET timezone = NULL WHERE id = ?", (ONE,))
    page = _twice(app)
    same = _Fields(page).choices[f"who.{TWO}"][0][0]
    page = _send(app, page, **{f"who.{TWO}": same, f"zone.{ONE}": "EST"})
    assert "enter the zone as a place name" in said(page) and _people(conn) == {}
    assert _Fields(page).choices[f"who.{TWO}"][0][2] is True
    page = _send(app, page, **{f"zone.{ONE}": "America/New_York"})
    assert said(page).startswith("Saved.") and len(_people(conn)) == 1


def test_a_name_changed_after_the_question_does_not_take_its_answer(app, conn):  # noqa: F811
    page = _twice(app)
    same = _Fields(page).choices[f"who.{TWO}"][0][0]
    page = _send(app, page, **{f"who.{TWO}": same, f"person.{TWO}": "Ann Vale"})
    assert said(page) == (
        "Not recorded: the name and the person you chose do not go together. Check the name, then "
        "save again. Go to the phone"
    )
    assert _people(conn) == {}
    page = _send(app, page)  # the name tells, so nothing is asked
    assert [name for _id, name in _users(conn).values()] == ["Marcus Reyes", "Ann Vale"]


def test_a_person_the_document_names_can_be_a_phones_user(app, conn):  # noqa: F811
    actions.add_person(conn, "ELENA REYES", EXPERT)
    page = _send(app, step(app, "owners"), **{f"person.{ONE}": "Elena Reyes"})
    each = _Fields(page).choices[f"who.{ONE}"]
    assert each[0][1] == "ELENA REYES Already in this case, under People and accounts."
    _send(app, page, **{f"who.{ONE}": each[0][0]})
    assert _users(conn) == {ONE: ("person:elena-reyes", "ELENA REYES")}


# ---------------------------------------------------------------- a user changed


def _petrov(app: App, conn: sqlite3.Connection) -> str:  # noqa: F811
    """Daniel Petrov used the first phone, and an account was confirmed for him."""
    _send(app, step(app, "owners"), **{f"person.{ONE}": "Daniel Petrov"})
    ((person, _name),) = _users(conn).values()
    actions.link_account(conn, TELEGRAM, person, EXPERT, "He gives his name in this chat.")
    return person


def test_the_form_that_changes_a_user_asks_what_changes(app, conn):  # noqa: F811
    _petrov(app, conn)
    page = step(app, "owners")
    assert "<summary>Change the name<span class='vh'> for the " in page
    form = _Fields(page)
    assert form.legends == ["What changes?"] and form.required == {"who"}
    assert [(text, on) for _v, text, on in form.choices["who"]] == [
        ("Only the name The same person used this phone.", False),
        (
            "The person Someone else used it. What you confirmed for Daniel Petrov stays with "
            "them.",
            False,
        ),
    ]
    assert form.sent["/stipulate"][0]["person"] == ""


def test_only_the_name_keeps_what_was_confirmed(app, conn):  # noqa: F811
    person = _petrov(app, conn)
    page = _send(app, step(app, "owners"), 0, person="Daniel J. Petrov", who=person)
    assert said(page) == f"Saved. Daniel J. Petrov used the {IPHONE}."
    assert _users(conn) == {ONE: (person, "Daniel J. Petrov")}
    assert _whose(conn) == ["Daniel J. Petrov"]


def test_the_person_leaves_what_was_confirmed_with_the_one_before(app, conn):  # noqa: F811
    first = _petrov(app, conn)
    page = _send(app, step(app, "owners"), 0, person="Marcus Reyes", who="new")
    assert said(page) == (
        f"Saved. Marcus Reyes used the {IPHONE}. What you confirmed for Daniel Petrov stays with "
        "them."
    )
    ((second, name),) = _users(conn).values()
    assert name == "Marcus Reyes" and second != first
    assert _whose(conn) == ["Daniel Petrov"]


def test_an_earlier_user_who_left_the_case_can_be_chosen_again(app, conn):  # noqa: F811
    """Nothing was confirmed for the two Petrovs, so each left when the next user was named. Whoever
    is another person is neither of them."""
    for name, who in (("Daniel Petrov", ""), ("Daniel Petrov", "new"), ("Marcus Reyes", "new")):
        page = step(app, "owners")
        if who:
            _send(app, page, 0, person=name, who=who)
        else:
            _send(app, page, **{f"person.{ONE}": name})
    had = [pid for pid in dict.fromkeys(x[1]["person_id"] for x in logged(conn, STATED))]
    assert len(had) == 3 and list(_people(conn).values()) == ["Marcus Reyes"]
    first, second, reyes = had
    asks = _send(app, step(app, "owners"), 0, person="Daniel Petrov", who="new")
    assert said(asks) == f"{ASKS} Go to the phone"
    before = f"Daniel Petrov Named before as the user of the {IPHONE}"
    assert [(v, text) for v, text, _on in _Fields(asks).choices["who"]] == [
        (reyes, "Still Marcus Reyes Only the name changes: the same person used this phone."),
        (second, f"{before}, the second of 2 of that name."),
        (first, f"{before}, the first of 2 of that name."),
        ("new", "Another person Whom this case does not have yet."),
    ]
    page = _send(app, asks, 0, who=first)
    assert said(page) == f"Saved. Daniel Petrov used the {IPHONE}."
    assert _users(conn) == {ONE: (first, "Daniel Petrov")} == {ONE: (*_people(conn).items(),)[0]}
    # and another one, whom the same page asks about
    page = _send(app, step(app, "owners"), 0, person="Daniel Petrov", who="new")
    assert said(page) == f"{ASKS} Go to the phone"
    page = _send(app, page, 0, who="new")
    assert said(page) == f"Saved. Daniel Petrov used the {IPHONE}."
    assert _users(conn)[ONE][0] not in had


def test_with_nothing_confirmed_the_form_says_nothing_of_it(app, conn):  # noqa: F811
    _send(app, step(app, "owners"), **{f"person.{ONE}": "Dnaiel Petrof"})
    page = step(app, "owners")
    assert _Fields(page).choices["who"][1][1] == "The person Someone else used it."
    page = _send(app, page, 0, person="Marcus Reyes", who="new")
    assert said(page) == f"Saved. Marcus Reyes used the {IPHONE}."
    assert list(_people(conn).values()) == ["Marcus Reyes"]


def test_a_second_name_without_an_answer_is_asked_about(app, conn):  # noqa: F811
    person = _petrov(app, conn)
    page = _send(app, step(app, "owners"), 0, person="Marcus Reyes")
    assert said(page) == (
        "Not recorded: choose what changes: only the name, or the person Go to the phone"
    )
    assert _users(conn) == {ONE: (person, "Daniel Petrov")}
    fold = page.split("<details open><summary>Change the name", 1)[1].split("</details>", 1)[0]
    assert "value='Marcus Reyes'" in fold and "What changes?" in words(fold)


def test_somebody_else_who_may_be_the_other_phones_user_is_asked_about(app, conn):  # noqa: F811
    first = _petrov(app, conn)
    page = _send(app, step(app, "owners"), **{f"person.{TWO}": "Marcus Reyes"})
    reyes = _users(conn)[TWO][0]
    page = _send(app, page, 0, person="Marcus Reyes", who="new")
    assert said(page).startswith(ASKS)
    form = _Fields(page)
    assert form.legends == ["Who is Marcus Reyes?", "What changes?"]  # the second phone's own
    assert [(v, text) for v, text, _on in form.choices["who"][:3]] == [
        (first, "Still Daniel Petrov Only the name changes: the same person used this phone."),
        (reyes, f"Marcus Reyes Who used the {GALAXY}."),
        ("new", "Another person Whom this case does not have yet."),
    ]
    page = _send(app, page, 0, who=reyes)
    assert said(page).startswith("Saved.")
    assert _users(conn) == {ONE: (reyes, "Marcus Reyes"), TWO: (reyes, "Marcus Reyes")}
    assert _whose(conn) == ["Daniel Petrov"]


@pytest.mark.parametrize("tied", [True, False], ids=["an account confirmed", "nothing confirmed"])
def test_two_users_named_the_wrong_way_round_are_put_right(app, conn, tied):  # noqa: F811
    """Each is offered as the person the case has, so one Petrov is left, with what was confirmed
    for him, and a claim about him is tested. Two of the name would leave it untested."""
    page = _send(
        app, step(app, "owners"), **{f"person.{ONE}": "Marcus Reyes", f"person.{TWO}": "Dan Petrov"}
    )
    reyes, petrov = (person for person, _name in _users(conn).values())
    if tied:
        actions.link_account(conn, TELEGRAM, reyes, EXPERT, "He gives his name in this chat.")

    page = _send(app, page, 0, person="Dan Petrov", who="new")
    assert said(page).startswith(ASKS)
    form = _Fields(page)
    assert form.legends[0] == "Who is Dan Petrov?"
    assert [text for _v, text, _on in form.choices["who"][:3]] == [
        "Still Marcus Reyes Only the name changes: the same person used this phone.",
        f"Dan Petrov Who used the {GALAXY}.",
        "Another person Whom this case does not have yet.",
    ]
    page = _send(app, page, 0, who=petrov)
    kept = " What you confirmed for Marcus Reyes stays with them." if tied else ""
    assert said(page) == f"Saved. Dan Petrov used the {IPHONE}.{kept}"

    page = _send(app, page, 1, person="Marcus Reyes", who="new")
    if tied:  # with nothing confirmed for him he had left, and is new
        assert said(page).startswith(ASKS)
        assert [text for _v, text, _on in _Fields(page).choices["who"][-3:]] == [
            "Still Dan Petrov Only the name changes: the same person used this phone.",
            f"Marcus Reyes Named before as the user of the {IPHONE}.",
            "Another person Whom this case does not have yet.",
        ]
        page = _send(app, page, 1, who=reyes)
    assert said(page).startswith(f"Saved. Marcus Reyes used the {GALAXY}.")
    assert [name for _person, name in _users(conn).values()] == ["Dan Petrov", "Marcus Reyes"]
    assert sorted(_people(conn).values()) == ["Dan Petrov", "Marcus Reyes"]
    assert _whose(conn) == (["Marcus Reyes"] if tied else [])

    (words_sent,) = conn.execute(
        "SELECT MIN(m.body) FROM messages m JOIN accounts a ON a.id = m.sender_account_id"
        " WHERE a.device_id = ? AND LENGTH(m.body) > 20"
        " AND (SELECT COUNT(*) FROM messages x WHERE x.body = m.body) = 1",
        (ONE,),
    ).fetchone()
    answer = {"template_id": "sender", "quoted_text": words_sent, "people": ["PETROV"]}
    claim = f'PETROV wrote "{words_sent}".'
    _verdict, checks, dropped = _decided(conn, claim, answer, ClaimType.COMMUNICATION)
    assert not dropped
    assert [c.outcome for c in checks if c.check_name == "sender"] == [CheckOutcome.PASS]


def test_a_withdrawn_user_named_again_a_little_differently_is_asked_about(app, conn):  # noqa: F811
    person = _petrov(app, conn)
    page = _send(app, step(app, "owners"), 0, "/stipulation/withdraw")
    assert "You withdrew Daniel Petrov." in words(page)
    page = _send(app, page, **{f"person.{ONE}": "Dan Petrov"})
    each = _Fields(page).choices[f"who.{ONE}"]
    assert [text for _v, text, _on in each] == [
        "Daniel Petrov Whom you withdrew. Only the name changes.",
        "Another person Whom this case does not have yet.",
    ]
    _send(app, page, **{f"who.{ONE}": person})
    assert _users(conn) == {ONE: (person, "Dan Petrov")} and _whose(conn) == ["Dan Petrov"]


@pytest.mark.parametrize("same", [True, False])
def test_a_withdrawn_users_own_name_goes_with_them_once_it_is_put_right(app, conn, same):  # noqa: F811
    """The question was asked for a name a little different, and the name is put right with the
    answer: it is the withdrawn user's own."""
    person = _petrov(app, conn)
    page = _send(app, step(app, "owners"), 0, "/stipulation/withdraw")
    page = _send(app, page, **{f"person.{ONE}": "Dan Petrov"})
    answer = person if same else "new"
    page = _send(app, page, **{f"person.{ONE}": "Daniel Petrov", f"who.{ONE}": answer})
    assert said(page).startswith("Saved.")
    ((now, name),) = _users(conn).values()
    assert name == "Daniel Petrov" and (now == person) is same
    assert _whose(conn) == ["Daniel Petrov"]


# ---------------------------------------------------------------- a page left open


def test_a_page_opened_before_the_phone_had_a_user_names_nobody_over_them(app, conn):  # noqa: F811
    old = step(app, "owners")
    _send(app, step(app, "owners"), **{f"person.{ONE}": "Daniel Petrov"})
    message(app)
    page = _send(app, old, **{f"person.{ONE}": "Marcus Reyes"})
    changed = (
        f"Not recorded: who used the {IPHONE} changed after the page opened. Read it as it stands "
        "now, then save again. Go to the phone"
    )
    assert said(page) == changed
    assert [name for _id, name in _users(conn).values()] == ["Daniel Petrov"]
    # what was typed stands in the form that changes them now, with nothing chosen
    fold = page.split("<details open><summary>Change the name", 1)[1].split("</details>", 1)[0]
    assert "value='Marcus Reyes'" in fold and not any(
        on for *_x, on in _Fields(fold).choices["who"]
    )


def test_a_page_opened_before_the_user_changed_changes_and_withdraws_nobody_else(app, conn):  # noqa: F811
    first = _petrov(app, conn)
    old = step(app, "owners")
    _send(app, step(app, "owners"), 0, person="Marcus Reyes", who="new")
    said_before = len(logged(conn, "stipulation.confirm"))
    why = "changed after the page opened. Read it as it stands now, then"
    page = _send(app, old, 0, person="Dan Petrov", who=first)
    assert said(page) == f"Not recorded: who used the {IPHONE} {why} save again. Go to the phone"
    page = _send(app, old, 0, "/stipulation/withdraw")
    assert said(page) == f"Not recorded: who used this phone {why} decide"
    assert [name for _id, name in _users(conn).values()] == ["Marcus Reyes"]
    assert len(logged(conn, "stipulation.confirm")) == said_before
    assert logged(conn, "stipulation.withdraw") == []


def test_a_page_still_true_after_a_change_elsewhere_saves(app, conn):  # noqa: F811
    old = step(app, "owners")
    _send(app, step(app, "owners"), **{f"person.{TWO}": "Marcus Reyes"})
    _send(app, old, **{f"person.{ONE}": "Daniel Petrov"})
    assert [name for _id, name in _users(conn).values()] == ["Daniel Petrov", "Marcus Reyes"]


# ---------------------------------------------------------------- the words of a name


@pytest.mark.parametrize("name", ["Sam Leader", "<b>Sam</b> O'Reyes", 'Sam "Deleted" Vale'])
def test_a_question_prints_any_name_as_it_was_typed(app, conn, name):  # noqa: F811
    page = _twice(app, name)
    form = _Fields(page)
    assert form.legends == [f"Who is {name}?"]
    assert form.choices[f"who.{TWO}"][0][1] == f"{name} Who used the {IPHONE}."
    page = _send(app, page, **{f"who.{TWO}": form.choices[f"who.{TWO}"][0][0]})
    assert set(_users(conn).values()) == {(next(iter(_people(conn))), name)}
    # their successor, and the pages that still name them
    person = next(iter(_people(conn)))
    actions.link_account(conn, TELEGRAM, person, EXPERT, "He gives his name in this chat.")
    page = _send(app, step(app, "owners"), 0, person="Ann Lee", who="new")
    assert said(page).startswith("Saved") and "Ann Lee" in words(page)


def test_the_accounts_proposed_for_a_name_go_with_it(app, conn):  # noqa: F811
    """A renamed or new user may carry other names, so the accounts are looked through again."""

    def proposed() -> list[tuple[str, str]]:
        return conn.execute(
            "SELECT p.name, l.account_id FROM identity_links l JOIN persons p"
            " ON p.id = l.person_id WHERE l.status = 'proposed' ORDER BY 2"
        ).fetchall()

    _send(app, step(app, "owners"), **{f"person.{TWO}": "Alex Moore"})
    assert ("Alex Moore", TELEGRAM) in proposed()  # its name is @alex92
    person = _users(conn)[TWO][0]
    _send(app, step(app, "owners"), 0, person="Ann Moore", who=person)
    assert proposed() == []
    _send(app, step(app, "owners"), 0, person="Alex Moore", who=person)
    assert ("Alex Moore", TELEGRAM) in proposed()
    _send(app, step(app, "owners"), 0, person="Ann Lee", who="new")
    assert proposed() == [] and list(_people(conn).values()) == ["Ann Lee"]
    ((_by, gone),) = logged(conn, "person.remove")
    assert gone["name"] == "Alex Moore" and gone["links_removed"]
