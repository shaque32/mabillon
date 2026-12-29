"""Count check 1.3.0: rows one message may be stored as twice (v5 failure hunt, 2026-11-16).
Count 1.4.1: rows with no words group too (import check, 2026-12-19).

On Android 13 a TikTok chat of 12 messages is 17 rows: five live messages also stored as a
recovered copy, with the same sender, words and time and no copy number. "Exactly 12" then
failed, a false contradiction. Rows that repeat another's words within TWIN_S seconds, on any
app and from any sender, keep the count from passing or failing."""

from datetime import UTC, datetime, timedelta

import pytest

from core.audit.checks._common import Row
from core.audit.checks.count import (
    TWIN_S,
    each_way_rests_on_look_alikes,
    fewest_messages,
    look_alike,
    look_alike_groups,
    look_alikes_matter,
)

T0 = datetime(2021, 12, 13, 0, 14, 17, tzinfo=UTC)


def row(i: int, text: str | None, at: datetime | None, sender: str = "acct:a", **kw) -> Row:
    return Row(f"m{i}", "message", "src", kw.get("app", "TikTok"), sender, ("acct:b",), at, None,
               text, direction=kw.get("direction", "incoming"))  # fmt: skip


def test_a_recovered_copy_of_a_message_is_a_look_alike() -> None:
    rows = [row(1, "Do I even know you?", T0), row(2, "Do I even know you?", T0)]
    assert look_alike(rows) == 1


def test_the_sms_store_and_google_messages_a_millisecond_apart_are_look_alikes() -> None:
    rows = [row(1, "I know. Lol. ", T0), row(2, "i know.  lol.", T0 + timedelta(milliseconds=1))]
    assert look_alike(rows) == 1


def test_the_same_words_sent_again_later_are_two_messages() -> None:
    later = T0 + timedelta(seconds=TWIN_S + 1)
    assert look_alike([row(1, "ok", T0), row(2, "ok", later)]) == 0


def test_copies_with_other_labels_are_still_look_alikes() -> None:
    # Android 13: one text is "+19198887386" in one store and "9198887386" in the other, or
    # has no sender at all; another export may name the app another way (CodeRabbit on #265).
    # A look-alike only holds a count open, so a rare true pair costs a pass, never a verdict.
    near = T0 + timedelta(milliseconds=12)
    assert look_alike([row(1, "ok", T0), row(2, "ok", near, sender="acct:9198887386")]) == 1
    assert look_alike([row(1, "ok", T0), row(2, "ok", near, sender=None)]) == 1
    assert look_alike([row(1, "ok", T0), row(2, "ok", near, app="SMS")]) == 1
    assert look_alike([row(1, "ok", T0), row(2, "ok", near, direction="unknown")]) == 1


def test_three_copies_count_twice_and_far_apart_ones_never() -> None:
    rows = [row(i, "ok", T0 + timedelta(milliseconds=i)) for i in range(3)]
    assert look_alike(rows) == 2
    spread = [row(i, "ok", T0 + timedelta(seconds=i * (TWIN_S + 1))) for i in range(4)]
    assert look_alike(spread) == 0


def test_rows_with_no_time_are_never_look_alikes() -> None:
    assert look_alike([row(1, "ok", None), row(2, "ok", None)]) == 0
    assert look_alike([row(1, "", None), row(2, None, None)]) == 0


def test_one_picture_message_stored_twice_never_passes_at_least_two() -> None:
    # import check 2026-12-19: Alice's picture-only MMS held twice with the same time, sender
    # and direction and no text; "Alice sent at least 2 messages" passed on n = 2, twins = 0
    rows = [row(1, "", T0), row(2, None, T0)]
    assert look_alike(rows) == 1
    twins = len(rows) - fewest_messages(rows, rows)
    assert twins == 1
    assert look_alikes_matter(len(rows), twins, 2, "ge")


def test_rows_with_no_words_far_apart_or_beside_words_stay_apart() -> None:
    later = T0 + timedelta(seconds=TWIN_S + 1)
    assert look_alike([row(1, "", T0), row(2, "", later)]) == 0
    assert look_alike([row(1, "", T0), row(2, "ok", T0)]) == 0


@pytest.mark.parametrize(
    ("n", "twins", "want", "op", "matters"),
    [
        (17, 5, 12, "eq", True),  # Android 13: 12 messages stored as 17 rows
        (17, 5, 11, "eq", False),  # more than 11 however the rows are merged: a FAIL stands
        (10, 2, 5, "ge", False),  # at least 5 however merged (Claude review on #265)
        (10, 2, 9, "ge", True),
        (17, 5, 20, "le", False),  # merging only lowers the count
        (17, 5, 14, "le", True),
        (17, 5, 10, "le", False),  # more than 10 however merged
        (12, 0, 12, "eq", False),
    ],
)
def test_look_alikes_hold_a_count_open_only_when_merging_them_could_change_it(
    n: int, twins: int, want: int, op: str, matters: bool
) -> None:
    assert look_alikes_matter(n, twins, want, op) is matters


def test_a_message_each_way_on_a_look_alike_pair_alone_is_held_open() -> None:
    # "A to B 'ok'" and "B to A 'ok'" a second apart may be one message from A with the other
    # label: B's only message is one of the pair (CodeRabbit on #265).
    a, b = {"acct:a"}, {"acct:b"}
    later = T0 + timedelta(seconds=10)
    pair = [row(1, "ok", T0), row(2, "ok", T0 + timedelta(seconds=1), sender="acct:b")]
    assert each_way_rests_on_look_alikes([*pair, row(3, "other", later)], a, b)
    # B also sent a message of its own: a message each way stands
    own = row(4, "sure", later, sender="acct:b")
    assert not each_way_rests_on_look_alikes([*pair, row(3, "other", later), own], a, b)
    # no look-alikes at all
    assert not each_way_rests_on_look_alikes([row(1, "ok", T0), own], a, b)


def test_two_copies_of_one_sides_message_still_hold_a_message_from_it() -> None:
    # A's two "ok" rows a second apart are at most one message, but one from A all the same:
    # with B's own message, a message each way stands (CodeRabbit on #265).
    a, b = {"acct:a"}, {"acct:b"}
    later = T0 + timedelta(seconds=10)
    copies = [row(1, "ok", T0), row(2, "ok", T0 + timedelta(seconds=1))]
    own = row(3, "sure", later, sender="acct:b")
    assert not each_way_rests_on_look_alikes([*copies, own], a, b)
    assert fewest_messages(copies, [*copies, own]) == 1


def test_a_sides_rows_are_read_for_look_alikes_beside_the_other_sides() -> None:
    # "A to B 'ok'" and "B to A 'ok'" a second apart may be B's message alone, so A's row may
    # hold none of A's; B's own other message still counts (CodeRabbit on #265).
    mine = row(1, "ok", T0)
    theirs = row(2, "ok", T0 + timedelta(seconds=1), sender="acct:b")
    other = row(3, "sure", T0 + timedelta(seconds=10), sender="acct:b")
    rows = [mine, theirs, other]
    assert fewest_messages([mine], rows) == 0
    assert fewest_messages([theirs, other], rows) == 1
    assert fewest_messages(rows, rows) == 2  # the pair is one message, whoever sent it


def test_a_sides_rows_are_read_beside_rows_that_name_no_receiver() -> None:
    # A's "ok" may be a copy of B's "ok" that names no receiver, so A's two rows may hold one
    # message of A's; with other words they hold two (CodeRabbit on #265).
    mine = [row(1, "ok", T0), row(2, "sure", T0 + timedelta(seconds=30))]
    peer = Row("m9", "message", "src", "TikTok", "acct:b", (), T0 + timedelta(seconds=1), None,
               "ok", direction="outgoing")  # fmt: skip
    assert fewest_messages(mine, [*mine, peer]) == 1
    other = Row("m9", "message", "src", "TikTok", "acct:b", (), T0 + timedelta(seconds=1), None,
                "fine", direction="outgoing")  # fmt: skip
    assert fewest_messages(mine, [*mine, other]) == 2


def test_a_record_of_two_texts_repeats_a_row_with_either_of_them() -> None:
    """A message stored once whole and once with a second text is still one message."""
    near = T0 + timedelta(seconds=1)
    for both in ("ok\n|\nsee you", "see you\n|\nOK"):
        assert look_alike([row(1, "ok", T0), row(2, both, near)]) == 1
        assert look_alike([row(1, both, T0), row(2, "ok", near)]) == 1
    assert look_alike([row(1, "see", T0), row(2, "ok\n|\nsee you", near)]) == 0
    # it may be either of two rows, so the three are one group, in time order
    rows = [row(1, "ok", T0), row(2, "see you", T0), row(3, "ok\n|\nsee you", near)]
    (group,) = look_alike_groups(rows)
    assert [r.id for r in group] == ["m1", "m2", "m3"]
    # one text written in both is no second copy of itself
    assert look_alike([row(1, "ok\n|\nOK ", T0)]) == 0
