"""Keeping the records in memory changes no answer: the search returns what reading every record
for every query returned (tests/retrieval_reference.py), by id, order, score and context, on
random phones. All text is invented."""

from __future__ import annotations

import random
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from core import db, encryption, pipeline
from core.audit import assumption_filler, retrieval
from core.audit.record_index import Records, parse_ts
from core.audit.retrieval import RetrievalQuery, SqlRetriever, query_for, search
from core.contracts import (
    Assumption,
    AssumptionKind,
    AssumptionParams,
    GoldClaim,
    ProvenanceTier,
)
from core.selection import audit as selection
from eval import run_pipeline
from eval.run_eval import load_jsonl
from eval.simulated_expert import GoldKey
from tests import retrieval_reference

WORDS = (
    "move moved mover the package tonight ticket tickets gym привет ещё еще Ёлка посылка ß "
    "STRASSE it's it’s ok ｆｕｌｌ Σας don't 5551234 bring cash and the ﬁne ŉa @north . "
    # The last word folds further the second time it is normalized.
    "?? 👍🏽 \u0345a re-send \u1e9e\u0323\u0307gym"
).split()
APPS = ("Telegram", "WhatsApp", "SMS", "Native Messages", "Skype")
T0 = datetime(2026, 3, 1, tzinfo=UTC)


def _text(rng: random.Random, most: int) -> str:
    return rng.choice([" ", "  ", "\n"]).join(rng.choices(WORDS, k=rng.randint(0, most)))


def _when(rng: random.Random) -> str | None:
    """A stored UTC time, often shared, now and then missing or with a fraction of a second."""
    if rng.random() < 0.08:
        return None
    t = T0 + timedelta(minutes=rng.randrange(0, 60 * 24 * 6, rng.choice([1, 30, 360])))
    return t.strftime("%Y-%m-%dT%H:%M:%S") + (".250Z" if rng.random() < 0.05 else "Z")


def _phones(rng: random.Random, conn: sqlite3.Connection | None = None) -> sqlite3.Connection:
    """Two or three phones: shared accounts, group chats, empty bodies, no sides, no times,
    copies of one message or call on two phones, translations, attachments and contact cards."""
    conn = conn or db.connect(":memory:")
    db.apply_schema(conn)
    conn.execute("PRAGMA foreign_keys = OFF")  # translations without a model run
    sources = [f"s{i}" for i in range(rng.randint(1, 3))]
    accounts: dict[str, list[tuple[str, str]]] = {}
    threads: dict[str, list[tuple[str, str]]] = {}
    for s in sources:
        conn.execute(
            "INSERT INTO sources (id, kind, fidelity, extraction_type, file_name, sha256,"
            " imported_at_utc) VALUES (?, 'synthetic', 'unknown', 'unknown', ?, 'x',"
            " '2026-07-01T00:00:00Z')",
            (s, s),
        )
        conn.execute(
            "INSERT INTO devices (id, source_id, locator, label) VALUES (?, ?, 'd', 'p')",
            (f"d:{s}", s),
        )
        for n in range(6):
            app = rng.choice(APPS)
            ident = rng.choice(["@north", f"@u{n}", f"+1212555010{n}", f"212555010{n}", "User Ёж"])
            if app == "Skype":  # one account under two spellings
                ident = rng.choice(["live:.cid.a1", "8:live:.cid.a1", "live:.cid.b2"])
            aid = f"acc:{s}:{n}"
            conn.execute(
                "INSERT INTO accounts (id, source_id, locator, device_id, app, identifier)"
                " VALUES (?, ?, 'a', ?, ?, ?)",
                (aid, s, f"d:{s}" if n == 0 else None, app, ident),
            )
            accounts.setdefault(s, []).append((aid, ident))
        for n in range(4):
            tid, app = f"thr:{s}:{n}", rng.choice(APPS)
            conn.execute(
                "INSERT INTO threads (id, source_id, locator, app) VALUES (?, ?, 't', ?)",
                (tid, s, app),
            )
            threads.setdefault(s, []).append((tid, app))
    seen: list[tuple[str | None, str]] = []
    for n in range(rng.randint(0, 60)):
        s = rng.choice(sources)
        ts, body = _when(rng), _text(rng, 8)
        if seen and rng.random() < 0.4:  # a copy, up to and past the two minutes copies may differ
            ts, body = rng.choice(seen)
            if ts is not None:
                late = parse_ts(ts) + timedelta(seconds=rng.choice([0, 0, 119, 120, 121]))
                ts = late.strftime("%Y-%m-%dT%H:%M:%SZ")
        seen.append((ts, body))
        mid = f"msg:{s}:{n:03d}"
        sender = rng.choice([None, *(a for a, _ in accounts[s])])
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, ts_utc, body) VALUES (?, ?, ?, ?, ?, 'unknown', ?, ?)",
            (mid, s, f"Chats!{n}", rng.choice(threads[s])[0], sender, ts, body),
        )
        for aid, _ in rng.sample(accounts[s], rng.choice([0, 1, 1, 1, 3])):
            conn.execute(
                "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)", (mid, aid)
            )
        for i in range(rng.choice([0, 0, 0, 1, 2])):
            conn.execute(
                "INSERT INTO translations (id, message_id, target_lang, text, model_run_id)"
                " VALUES (?, ?, 'en', ?, 'r')",
                (f"tr:{mid}:{i}", mid, _text(rng, 5)),
            )
        for i in range(rng.choice([0, 0, 0, 1, 2])):
            conn.execute(
                "INSERT INTO attachments (id, source_id, locator, message_id, file_name)"
                " VALUES (?, ?, 'x', ?, ?)",
                (
                    f"att:{mid}:{i}",
                    s,
                    rng.choice([mid, mid, None]),
                    rng.choice([None, "", _text(rng, 3)]),
                ),
            )
    calls: list[tuple[str | None, int | None, str]] = []
    for n in range(rng.randint(0, 20)):
        s = rng.choice(sources)
        ts, dur, app = (
            rng.choice(calls)
            if calls and rng.random() < 0.4
            else (_when(rng), rng.choice([None, 0, 30, 33, 90]), rng.choice(APPS))
        )
        calls.append((ts, dur, app))
        sides = [rng.choice([None, *(a for a, _ in accounts[s])]) for _ in range(2)]
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, app, from_account_id, to_account_id,"
            " direction, ts_utc, duration_s) VALUES (?, ?, 'c', ?, ?, ?, 'incoming', ?, ?)",
            (f"call:{s}:{n:03d}", s, app, *sides, ts, dur),
        )
    for n in range(rng.randint(0, 10)):
        s = rng.choice(sources)
        ident = rng.choice(accounts[s])[1] if rng.random() < 0.6 else f"+1646555{n:04d}"
        conn.execute(
            "INSERT INTO contacts (id, source_id, locator, name, identifier)"
            " VALUES (?, ?, ?, ?, ?)",
            (f"contact:{s}:{n}", s, f"k{n // 2}", rng.choice([None, _text(rng, 2)]), ident),
        )
    return conn


def _query(rng: random.Random, conn: sqlite3.Connection) -> RetrievalQuery:
    def some(sql: str, most: int) -> tuple[str, ...]:
        ids = [r[0] for r in conn.execute(sql)]
        return tuple(rng.sample(ids, min(len(ids), rng.randint(0, most))))

    accounts = some("SELECT id FROM accounts ORDER BY id", 5)
    a, b = sorted(rng.randint(0, len(accounts)) for _ in range(2))
    sides = tuple(x for x in (accounts[:a], accounts[a:b], accounts[b:]) if x)
    if len(sides) >= 2 and rng.random() < 0.2:
        sides = (sides[0], (*sides[1], sides[0][0]), *sides[2:])  # one account on both sides
    bodies = [r[0] for r in conn.execute("SELECT body FROM messages WHERE body != ''")]
    phrase = retrieval.normalize(rng.choice(bodies)).strip() if bodies else ""
    keywords = [retrieval.normalize(w) for w in rng.choices(WORDS, k=rng.randint(0, 4))]
    if rng.random() < 0.3:
        keywords = [retrieval.normalize(w) for w in keywords]
    quote = phrase if rng.random() < 0.4 else None
    if quote and rng.random() < 0.8:
        keywords.insert(0, quote)
    start = T0 + timedelta(minutes=30 * rng.randrange(0, 288))
    end = start + timedelta(minutes=30 * rng.randrange(0, 100))
    near = [r[0] for r in conn.execute("SELECT ts_utc FROM messages WHERE ts_utc IS NOT NULL")]
    if near and rng.random() < 0.4:  # a window that ends exactly a day before some message
        end = parse_ts(rng.choice(near)) - rng.choice([timedelta(0), retrieval.QUOTE_EDGE])
        start = end - timedelta(hours=rng.randrange(0, 30))
    windowed, claimed = rng.random(), None
    if windowed < 0.5 and rng.random() < 0.4:  # "on or about": the window reaches past the days
        reach = timedelta(hours=rng.choice([1, 24, 72]))
        claimed, start, end = (start, end), start - reach, end + reach
    return RetrievalQuery(
        account_ids=accounts,
        thread_ids=some("SELECT id FROM threads ORDER BY id", 1),
        contact_ids=some("SELECT id FROM contacts ORDER BY id", 1),
        sides=sides if len(sides) > 1 and rng.random() < 0.7 else (),
        source_ids=some("SELECT id FROM sources ORDER BY id", 2) if rng.random() < 0.3 else (),
        apps=tuple(rng.sample([*APPS, "telegram", "call"], rng.randint(1, 3)))
        if rng.random() < 0.3
        else (),
        start_utc=start if windowed < 0.6 else None,
        end_utc=end if windowed < 0.5 or windowed > 0.95 else None,
        claimed=claimed,
        keywords=tuple(keywords),
        quote=quote,
        kinds=retrieval.ALL_KINDS
        if rng.random() < 0.8
        else tuple(rng.sample(retrieval.ALL_KINDS, rng.randint(1, 3))),
    )


def test_random_queries_on_random_phones_get_the_same_answer() -> None:
    rng = random.Random(20261224)  # noqa: S311
    filled = 0
    for _ in range(100):
        conn = _phones(rng)
        records = Records.read(conn)
        for _ in range(20):
            q, k = _query(rng, conn), rng.choice([1, 2, 3, 5, 20])
            want = retrieval_reference.search(conn, q, k, window=3)
            assert search(conn, q, k, 3, records) == want, q
            filled += bool(want)
        conn.close()
    assert filled > 1000  # most answers are not empty


def test_a_call_on_two_phones_comes_with_its_copy_under_the_other_skype_spelling() -> None:
    conn = _phones(random.Random(5))  # noqa: S311
    conn.execute("DELETE FROM calls")
    first, second = (r[0] for r in conn.execute("SELECT id FROM sources ORDER BY id LIMIT 2"))
    for s, own, other in ((first, "live:.cid.a1", "live:.cid.b2"),
                          (second, "8:live:.cid.a1", "8:live:.cid.b2")):  # fmt: skip
        for n, ident in enumerate((own, other)):
            conn.execute(
                "INSERT INTO accounts (id, source_id, locator, app, identifier)"
                " VALUES (?, ?, 'a', 'Skype', ?)",
                (f"acc:{s}:skype{n}", s, ident),
            )
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, app, from_account_id, to_account_id,"
            " direction, ts_utc, duration_s) VALUES (?, ?, 'c', 'Skype', ?, ?, 'incoming',"
            " '2026-03-01T00:00:00Z', 30)",
            (f"call:{s}:skype", s, f"acc:{s}:skype0", f"acc:{s}:skype1"),
        )
    q = RetrievalQuery(account_ids=(f"acc:{first}:skype0",), kinds=("call",))
    got = search(conn, q, 5, 3)
    assert [c.record_id for c in got] == [f"call:{first}:skype", f"call:{second}:skype"]
    assert got == retrieval_reference.search(conn, q, 5, window=3)
    conn.close()


# ---------------------------------------------------------------- how long the records are kept


def _add_message(conn: sqlite3.Connection, n: int, body: str) -> None:
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES (?, 's0', 'x', 'thr:s0:0', 'acc:s0:0', 'unknown',"
        " '2026-03-01T00:00:00Z', ?)",
        (f"msg:s0:new{n}", body),
    )


def _wants(word: str) -> Assumption:
    return Assumption(
        id="A1",
        claim_id="C1",
        kind=AssumptionKind.EVENT,
        template_id="event",
        template_version="1",
        params=AssumptionParams(quoted_text=word),
        text="t",
        is_core=True,
        tier=ProvenanceTier.INFERRED,
    )


@pytest.fixture
def case(tmp_path) -> sqlite3.Connection:
    """A case on disk, so that a second connection can change it."""
    conn = _phones(random.Random(3))  # noqa: S311
    out = db.connect(tmp_path / "case.db")
    conn.commit()
    conn.backup(out)
    out.execute("PRAGMA foreign_keys = OFF")
    yield out
    out.close()


def _found(r: SqlRetriever, conn: sqlite3.Connection, word: str) -> list[str]:
    """The added messages it finds (a quoted message also brings its neighbours)."""
    got = r.retrieve(_wants(word), conn, 5)
    return [c.record_id for c in got if ":new" in c.record_id]


def test_the_records_are_read_once_while_the_audit_writes_its_own_rows(case, monkeypatch) -> None:
    reads = []
    read = Records.read
    monkeypatch.setattr(Records, "read", lambda conn: reads.append(1) or read(conn))
    r = SqlRetriever()
    for n in range(3):
        _found(r, case, "tonight")
        with case:
            case.execute("INSERT INTO persons VALUES (?, 'A', 'expert:a')", (f"p{n}",))
    assert reads == [1]


def test_a_row_added_on_this_connection_is_found(case) -> None:
    r = SqlRetriever()
    assert _found(r, case, "zebra") == []
    with case:
        _add_message(case, 1, "the zebra")
    assert _found(r, case, "zebra") == ["msg:s0:new1"]


def test_an_import_and_a_removal_by_another_connection_are_seen(case, tmp_path) -> None:
    r = SqlRetriever()
    assert _found(r, case, "zebra") == []
    with db.connect(tmp_path / "case.db") as other:
        _add_message(other, 1, "the zebra")
    assert _found(r, case, "zebra") == ["msg:s0:new1"]
    with db.connect(tmp_path / "case.db") as other:
        other.execute("DELETE FROM messages WHERE id = 'msg:s0:new1'")
    assert _found(r, case, "zebra") == []


def test_a_file_removed_and_another_of_the_same_size_imported_is_seen(case) -> None:
    """The counts and the last rowids agree; the files do not."""
    with case:
        _add_message(case, 1, "the zebra")
    r = SqlRetriever()
    assert _found(r, case, "zebra") == ["msg:s0:new1"]
    with case:
        case.execute("DELETE FROM messages WHERE id = 'msg:s0:new1'")
        _add_message(case, 2, "the giraffe")
        case.execute("UPDATE sources SET sha256 = 'y' WHERE id = 's0'")
    assert _found(r, case, "zebra") == []
    assert _found(r, case, "giraffe") == ["msg:s0:new2"]


def test_another_case_gets_its_own_records(case) -> None:
    r = SqlRetriever()
    with case:
        _add_message(case, 1, "the zebra")
    assert _found(r, case, "zebra")
    assert _found(r, _phones(random.Random(4)), "zebra") == []  # noqa: S311


def test_release_lets_go_of_the_text(case) -> None:
    r = SqlRetriever()
    _found(r, case, "tonight")
    r.release()
    assert r._records is None


@pytest.fixture
def locked_later(tmp_path) -> tuple[Path, sqlite3.Connection]:
    """An encrypted case that is unlocked, and an audit's connection to it."""
    path = tmp_path / "case.db"
    encryption.create_key(path, "correct horse battery staple")
    conn = db.connect(path)
    _phones(random.Random(3), conn)  # noqa: S311
    conn.commit()
    yield path, conn
    conn.close()


def test_locking_a_case_lets_go_of_the_text_for_the_rest_of_the_audit(locked_later) -> None:
    path, conn = locked_later
    r, other = SqlRetriever(), SqlRetriever()
    before = r.retrieve(_wants("tonight"), conn, 20)
    assert before and r._records is not None
    encryption.lock(path)
    assert r._records is None
    # the claim in hand is still answered over the open connection, but nothing is kept again
    for again in (r, other):
        assert again.retrieve(_wants("tonight"), conn, 20) == before
        assert again._records is None


@pytest.mark.parametrize("key_file", ["damaged", "unreadable"])
def test_a_lock_whose_key_file_fails_still_lets_go_of_the_text(
    locked_later, monkeypatch, key_file
) -> None:
    path, conn = locked_later
    r = SqlRetriever()
    r.retrieve(_wants("tonight"), conn, 20)
    selection._index(conn)
    assert r._records is not None and selection._INDEXES
    key_id = encryption.read_key_file(encryption.key_path(path)).key_id
    if key_file == "damaged":
        encryption.key_path(path).write_text("{", encoding="utf-8")
    else:

        def refused(path: Path) -> None:
            raise PermissionError(13, "Permission denied", str(path))

        monkeypatch.setattr(encryption, "read_key_file", refused)
    assert encryption.lock(path)  # the key noted when it was unlocked is enough
    assert r._records is None and not selection._INDEXES
    assert encryption.unlocked_key(key_id) is None
    r.retrieve(_wants("tonight"), conn, 20)  # the claim in hand
    assert r._records is None


def test_a_lock_while_the_records_are_read_keeps_nothing(locked_later, monkeypatch) -> None:
    path, conn = locked_later
    r = SqlRetriever()
    read = Records.read

    def read_then_locked(conn: sqlite3.Connection) -> Records:
        records = read(conn)
        encryption.lock(path)
        return records

    monkeypatch.setattr(Records, "read", read_then_locked)
    r.retrieve(_wants("tonight"), conn, 20)
    assert r._records is None


def test_a_lock_that_lands_after_the_check_still_releases_the_records(
    locked_later, monkeypatch
) -> None:
    path, conn = locked_later
    r = SqlRetriever()
    may_keep, screen = retrieval._may_keep, []

    def then_locked(conn: sqlite3.Connection) -> bool:
        kept = may_keep(conn)
        screen.append(threading.Thread(target=encryption.lock, args=(path,)))
        screen[0].start()  # the hook waits until the records are kept, then releases them
        screen[0].join(0.2)
        return kept

    monkeypatch.setattr(retrieval, "_may_keep", then_locked)
    r.retrieve(_wants("tonight"), conn, 20)
    screen[0].join()
    assert r._records is None


def test_locking_another_case_does_not_slow_the_audit_of_this_one(case) -> None:
    r = SqlRetriever()
    _found(r, case, "tonight")
    encryption.forget_all()  # what a lock runs too: every module's on_lock hook
    assert r._records is None
    _found(r, case, "tonight")
    assert r._records is not None  # this case is not encrypted, so nothing locked it


def test_an_audit_can_start_while_a_case_is_locked() -> None:
    kept, stop = [], threading.Event()

    def start_audits() -> None:
        while not stop.is_set():
            kept.append(SqlRetriever())
            del kept[:-50]

    t = threading.Thread(target=start_audits)
    t.start()
    try:
        for _ in range(3000):
            retrieval._release_all()
    finally:
        stop.set()
        t.join()


class _OldRetriever(SqlRetriever):
    """Reads every record for every search, as before."""

    def retrieve(self, assumption: Assumption, conn: sqlite3.Connection, k: int) -> list:
        q = query_for(assumption, conn)
        return retrieval_reference.search(conn, q, k, self.window)


def _stopped_and_started_again(path: Path, retriever: SqlRetriever) -> tuple[list, list]:
    """case01's audit: messages are added while it runs, it is stopped, more are added, and it
    runs again with the same components. Returns every evidence row and every verdict."""
    root = Path(__file__).parent.parent / "eval/gold/case01"
    conn = run_pipeline.build_case("case01", path)
    gold = GoldKey(load_jsonl(root / "gold.jsonl", GoldClaim))
    comps = run_pipeline.model_free_components(conn, root / "assumptions.jsonl", gold)
    comps.retriever = retriever

    def add(batch: str) -> None:
        """A second copy of every message, a minute later."""
        rows = conn.execute(
            "SELECT id, source_id, locator, thread_id, sender_account_id, direction, ts_utc, body"
            " FROM messages WHERE id NOT LIKE '%:added:%' AND ts_utc IS NOT NULL"
        ).fetchall()
        for mid, src, loc, thread, sender, direction, ts, body in rows:
            new, at = f"{mid}:added:{batch}", datetime.fromisoformat(ts) + timedelta(minutes=1)
            conn.execute(
                "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
                " direction, ts_utc, body) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (new, src, f"{loc}:{batch}", thread, sender, direction)
                + (at.strftime("%Y-%m-%dT%H:%M:%SZ"), body),
            )
            conn.execute(
                "INSERT INTO message_recipients (message_id, account_id)"
                " SELECT ?, account_id FROM message_recipients WHERE message_id = ?",
                (new, mid),
            )
        conn.commit()

    def progress(done: int, _total: int, _decision: object) -> None:
        assumption_filler._identifier_patterns("synthetic_dana")
        assumption_filler._plain_main_clause_re(("Synthetic Dana",))
        if done == 3:
            add("during")
        if done == 9:
            raise pipeline.RunStopped("stopped here")

    def clock() -> datetime:
        return datetime(2026, 12, 24, tzinfo=UTC)

    with pytest.raises(pipeline.RunStopped):
        pipeline.run_audit(conn, comps, clock=clock, progress=progress)
    assert retriever._records is None  # nothing is kept from the stopped run
    assert assumption_filler._identifier_patterns.cache_info().currsize == 0
    assert assumption_filler._plain_main_clause_re.cache_info().currsize == 0
    add("between")
    pipeline.run_audit(conn, comps, clock=clock)
    assert retriever._records is None
    evidence = conn.execute("SELECT * FROM evidence_items ORDER BY rowid").fetchall()
    verdicts = conn.execute("SELECT * FROM verdicts ORDER BY rowid").fetchall()
    conn.close()
    return evidence, verdicts


def test_an_audit_stopped_and_started_again_uses_no_old_record(tmp_path) -> None:
    new = _stopped_and_started_again(tmp_path / "new.db", SqlRetriever())
    old = _stopped_and_started_again(tmp_path / "old.db", _OldRetriever())
    assert new == old
    text = str(new[0])
    assert ":added:during" in text and ":added:between" in text
