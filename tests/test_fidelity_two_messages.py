"""The tracer's own reading of which equal words on two files are two messages.

It is held against every case the product's rule is tested with, and against the product on random
cases, where the two were written apart and must agree.
"""

from __future__ import annotations

import random

import pytest

from core.audit.checks._common import written_number
from core.selection.picks import facts, same_message
from eval.fidelity.phone_numbers import may_be_one
from eval.fidelity.two_messages import TwoMessages, named, pairs, two_apps
from tests import test_two_senders as t

ALEX, DANA, KIM = t.ALEX, t.DANA, t.KIM


def two(*said, own=None, users=None) -> bool:
    x = TwoMessages(t.used(t.case(*said, own=own), users or {}))
    assert x("msg:0", "msg:1") == x("msg:1", "msg:0")
    return x("msg:0", "msg:1")


# Every test of the product's rule runs here too, with the tracer asked the same each time.
globals().update(
    {
        name: test
        for name, test in vars(t).items()
        if name.startswith("test_") and "one" in test.__code__.co_names
    }
)


@pytest.fixture(autouse=True)
def the_tracer_is_asked_too(monkeypatch):
    product = t.one

    def both(*said, own=None, users=None) -> bool:
        one = product(*said, own=own, users=users)
        assert two(*said, own=own, users=users) != one, (said, own, users)
        return one

    monkeypatch.setattr(t, "one", both)


def test_a_group_reaches_both_phones() -> None:
    own = {"p1": [("SMS", KIM)], "p2": [("SMS", DANA)]}
    a, b = t.got(ALEX, KIM, file="p1"), t.got(ALEX, DANA)
    assert not two(a, b, own=own)  # no file lists who else each went to
    assert two(t.got(DANA, KIM, file="p1"), b, own=own)


def test_it_agrees_with_the_product_on_random_cases() -> None:
    """Written apart, from what each sentence says; a difference is a fault in one of them."""
    rng = random.Random(20261231)  # noqa: S311 - a seeded sample, not a secret
    people = {
        "SMS": [
            "+12125550111",
            "(212) 555-0122",
            "2125550133",
            "555-0111",
            "dana@example.com",
            "Dana Kim",
        ],
        "WhatsApp": ["12125550111@s.whatsapp.net", "+12125550122", "12125550133@s.whatsapp.net"],
        "Snapchat": [
            "alex.s",
            "t.me/alex.s",
            "dana_k",
            "08d481bd-b007-4d47-9e9f-10fd38f3dd0e",
            "Dana",
        ],
        "Telegram": ["7001001", "7001002", "alex_s", "dana_k"],
        "Messages": ["+12125550111", "212-555-0122"],
        "unknown": ["2125550111", "+12125550122"],
    }
    seen = {True: 0, False: 0}
    for _ in range(1500):
        said, more, mine = [], [], {}
        for f in ("p1", "p2"):
            app = rng.choice(list(people))
            mine[f] = [
                (x, rng.choice(people[x])) for x in rng.sample(list(people), rng.randint(0, 2))
            ]
            way = rng.choice(("outgoing", "incoming", "unknown"))
            by = rng.choice([None, *people[app]])
            to = tuple(rng.sample(people[app], rng.randint(0, 2)))
            said.append(make(f, app, by, to, way))
            for _ in range(rng.randint(0, 2)):  # what else its conversation holds
                way = rng.choice(("outgoing", "outgoing", "incoming"))
                to = tuple(rng.sample(people[app], rng.randint(0, 2)))
                by = rng.choice([None, *people[app]])
                more.append(make(f, app, by, to, way)._replace(text="ok", at=600))
        users = {f: rng.choice(("Alex", "Dana")) for f in mine if rng.random() < 0.2}
        c = t.used(t.case(*said, *more, own=mine), users)
        f = facts(c, ["msg:0", "msg:1"])
        one = same_message(f["msg:0"], f["msg:1"])
        assert TwoMessages(c)("msg:0", "msg:1") == (not one), (said, more, mine, users)
        seen[one] += 1
    assert min(seen.values()) > 200, seen


def make(f, app, by, to, way):
    base = t.out(by, *to, app=app, file=f)
    return base._replace(way=way)


def test_the_most_pairs() -> None:
    assert pairs([[0, 1], [0]]) == 2  # the first gives up the one the second needs
    assert pairs([[0], [0], []]) == 1


def test_ids_are_held_only_where_they_are_of_one_kind() -> None:
    a, b = named("SMS", "+1 (212) 555-0111"), named("WhatsApp", "12125550111@s.whatsapp.net")
    assert a and b and a[0] == b[0] == "number" and may_be_one(a[1], b[1])
    assert named("Threema", "Dana") is None and named("Threema", "dana") == ("user name", "dana")
    assert not two_apps("Messenger", "Facebook Messenger") and two_apps("Signal", "WhatsApp")


def test_two_numbers_that_may_be_one_are_read_as_the_product_reads_them() -> None:
    rng = random.Random(20261230)  # noqa: S311 - a seeded sample, not a secret
    base = "9195550103 447700900123 07700900123 5531912340002 553112340002 5550102 555010".split()
    base += "22997120002 2290197120002 79161234567 12025550199".split()
    after = ("", "", "@s.whatsapp.net", ":12@s.whatsapp.net", "@g.us", " x3", " home", "/03")

    def written(d: str) -> str:
        out = "".join(c + (rng.choice(" -./(") if rng.random() < 0.3 else "") for c in d)
        out = out.replace(rng.choice("0123456789"), rng.choice("0123456789OlB"), 1)
        return rng.choice(("", "+", "00", "0", "1", "tel:+")) + out + rng.choice(after)

    seen = {True: 0, False: 0}
    for _ in range(20_000):
        a, b = written(rng.choice(base)), written(rng.choice(base))
        may = written_number(a).may_be(written_number(b))
        assert may_be_one(a, b) == may, (a, b)
        seen[may] += 1
    assert min(seen.values()) > 1000, seen
