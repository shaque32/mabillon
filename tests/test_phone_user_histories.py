"""Any history of who used two phones, each statement typed as a command or filled in on the page
(core/identity/phone_users.py). "Another person" is always somebody new, whom neither the case nor
its log ever had. Somebody chosen from the list is that person. And whoever was named for the phone
by that name before is in the list, also when they left the case since.

The test keeps its own record of who there was, from the case's own rows and the text of its log.
Synthetic case01."""

from __future__ import annotations

import random
import re
import sqlite3

import pytest

from cli.main import main
from core.contracts import IdentityLinkStatus
from core.review import actions
from tests.test_phone_user import _replayed
from tests.test_phone_user_forms import (  # noqa: F401 - app, conn, made and inputs are fixtures
    EXPERT,
    ONE,
    TELEGRAM,
    TWO,
    _Fields,
    _people,
    _send,
    _users,
    app,
    conn,
    inputs,
    made,
)
from tests.test_setup_page import message, post, said, step
from ui.app import App

STEPS = 12
NAMES = ["Daniel Petrov", "Daniel Petrov", "DANIEL PETROV", "Dan Petrov", "Marcus Webb", "Ann Lee"]
ANOTHER, NOT_ASKED = "new", ""
AN_ID = re.compile(r"person:[\w:.-]+")


def _alike(one: str, other: str) -> bool:
    return re.sub(r"\W", "", one).casefold() == re.sub(r"\W", "", other).casefold()


class History:
    """One case, stated about step by step, and what the test knows of it."""

    def __init__(self, app: App, conn: sqlite3.Connection, capsys, seed: int) -> None:  # noqa: F811
        self.app, self.conn, self.capsys = app, conn, capsys
        self.rnd = random.Random(seed)  # noqa: S311
        self.ever: set[str] = set()  # every id a row or a log entry ever held
        self.called: dict[str, str] = {}  # id -> the last name they had
        self.of: dict[str, list[str]] = {ONE: [], TWO: []}  # phone -> whom it was said to be of
        self.told: list[str] = []  # the history, for a failure
        self.others = 0  # answers "another person", where the phone had a user of the name before
        self.back = 0  # people chosen who had left the case

    def look(self) -> None:
        people = _people(self.conn)
        self.called |= people
        self.ever |= set(people)
        for (payload,) in self.conn.execute("SELECT payload_json FROM audit_log"):
            self.ever |= set(AN_ID.findall(payload))

    def step(self) -> None:
        what = self.rnd.choice(["name"] * 6 + ["withdraw", "add", "remove", "hold", "let go"])
        {
            "name": self.name,
            "withdraw": self.withdraw,
            "add": self.add,
            "remove": self.remove,
            "hold": self.hold,
            "let go": self.let_go,
        }[what]()
        self.look()

    # ---- a statement of who used a phone

    def name(self) -> None:
        device, name = self.rnd.choice((ONE, TWO)), self.rnd.choice(NAMES)
        before, here = set(self.ever), set(_people(self.conn))
        own, theirs = _users(self.conn).get(device, ("", ""))
        way = self.rnd.choice((self.typed, self.filled_in))
        done = way(device, name)
        if done is None:  # refused: an answer that does not go with the name
            return
        answer, listed = done
        pid, now = _users(self.conn)[device]
        self.told.append(f"{way.__name__} {device} {name!r} {answer or 'not asked'} -> {pid}")
        used = {p for p in self.of[device] if _alike(self.called[p], name)}
        if answer == ANOTHER:
            assert pid not in before, self.told
            self.others += bool(used)
        elif answer:
            assert pid == answer, self.told
            self.back += pid not in here
        else:  # the name told who it is: somebody the phone was said to be of by it, or a new one
            assert pid in used or pid not in before, self.told
        if answer and listed is not None and not (answer == own and _alike(theirs, name)):
            assert used <= listed <= before, self.told  # else the name they had already
        assert _alike(now, name) or answer == pid, self.told
        self.of[device].append(pid)

    def typed(self, device: str, name: str) -> tuple[str, set[str] | None] | None:
        """As a command: run, and when it asks, run again with one of the lines it prints. Now and
        then the answer comes unasked."""
        how = self.rnd.choice([(), (), ("--another-person",), ("--same-as", self._anybody())])
        code, err = self._run(device, name, *how)
        if code == 0:
            return (how[-1] if how[:1] == ("--same-as",) else ANOTHER if how else NOT_ASKED), None
        assert code == 2
        if how:
            assert "is not a name of" in err and how[0] == "--same-as", (err, self.told)
            return None
        listed = re.findall(r"^  --same-as (\S+)  ", err, re.M)
        assert listed and "  --another-person  " in err, err
        answer = self.rnd.choice([*listed, ANOTHER, ANOTHER])
        flags = ("--another-person",) if answer == ANOTHER else ("--same-as", answer)
        assert self._run(device, name, *flags) == (0, ""), self.told
        return answer, set(listed)

    def _anybody(self) -> str:
        return self.rnd.choice(sorted(self.ever) or ["person:nobody"])

    def _run(self, device: str, name: str, *how: str) -> tuple[int, str]:
        assert self.app.case is not None
        of = ["--db", str(self.app.case.db), "--device", device, "--person", name, "--by", EXPERT]
        code = main(["stipulate", *of, *how])
        return code, self.capsys.readouterr().err

    def filled_in(self, device: str, name: str) -> tuple[str, set[str]]:
        """On the page: the form for this phone filled in, and answered for as long as it asks."""
        page, users = step(self.app, "owners"), _users(self.conn)
        if device in users:  # "Change the name", with what changes
            nth, who, answer = sorted(users).index(device), "who", ANOTHER
            if self.rnd.random() < 0.3:
                answer = users[device][0]
            typed = {"person": name, "who": answer}
            listed = {users[device][0]}
        else:
            nth, who, answer, listed = -1, f"who.{device}", NOT_ASKED, set()
            typed = {f"person.{device}": name}
        page = _send(self.app, page, nth, **typed)
        for _again in range(3):
            if said(page).startswith("Saved."):
                message(self.app)
                return answer, listed
            assert "Say who it is." in said(page), (said(page), self.told)
            message(self.app)
            part = page.split(f"id='dev-{device}'", 1)[1].split("</section>", 1)[0]
            each = [value for value, _text, _on in _Fields(part).choices[who]]
            assert each[-1] == ANOTHER
            listed = set(each[:-1])
            answer = self.rnd.choice([*each, ANOTHER])
            page = _send(self.app, page, nth, **{who: answer})
        raise AssertionError(f"it goes on asking: {self.told}")

    # ---- what else happens to people

    def withdraw(self) -> None:
        if users := _users(self.conn):
            device = self.rnd.choice(sorted(users))
            _send(self.app, step(self.app, "owners"), sorted(users).index(device),
                  "/stipulation/withdraw")  # fmt: skip
            message(self.app)
            self.told.append(f"withdrawn {device}")
            assert device not in _users(self.conn)

    def add(self) -> None:
        """A name the document gives, answered on People and accounts: a person not listed there."""
        name, here = self.rnd.choice(NAMES), set(_people(self.conn))
        post(self.app, "/person/add", name=name, who="new")
        message(self.app)
        if added := set(_people(self.conn)) - here:
            (pid,) = added
            self.told.append(f"added {name!r} -> {pid}")
            assert pid not in self.ever, self.told

    def remove(self) -> None:
        if people := sorted(_people(self.conn)):
            pid = self.rnd.choice(people)
            post(self.app, "/person/remove", id=pid)  # refused for a phone's user
            message(self.app)
            if pid not in _people(self.conn):
                self.told.append(f"removed {pid}")

    def hold(self) -> None:
        """An account confirmed for somebody, who then stays in the case."""
        if people := sorted(_people(self.conn)):
            pid = self.rnd.choice(people)
            actions.link_account(self.conn, TELEGRAM, pid, EXPERT, "He gives his name here.")
            self.told.append(f"account confirmed for {pid}")

    def let_go(self) -> None:
        links = self.conn.execute("SELECT id FROM identity_links WHERE status = 'confirmed'")
        if held := sorted(r[0] for r in links):
            lid = self.rnd.choice(held)
            no = IdentityLinkStatus.REJECTED
            actions.decide_identity_link(self.conn, lid, no, EXPERT, "Not theirs.")
            self.told.append(f"rejected {lid}")


def walk(app: App, conn: sqlite3.Connection, capsys, seed: int) -> History:  # noqa: F811
    h = History(app, conn, capsys, seed)
    h.look()
    for _step in range(STEPS):
        h.step()
    assert _replayed(conn) == [], h.told
    return h


@pytest.mark.parametrize("seed", range(30))
def test_another_person_is_new_and_a_chosen_one_is_theirs(app, conn, capsys, seed):  # noqa: F811
    walk(app, conn, capsys, seed)
