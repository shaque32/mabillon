"""How fast Mabillon is on a large phone. One command, no model, no key, no network:

    python -m eval.large_phone

It builds the scripted demo case, adds 200,000 invented messages, 20,000 calls and 3,000 people
to its first phone in a temporary folder, and times the pages, the report and the audit there,
once as a plain case and once encrypted. Each line is a fresh program, one at a time: "first" is
the first time the page is opened after Mabillon starts, "second" the same page again. The audit
uses the demo's scripted labels, so its time is Mabillon's own, without a model's. The folder is
deleted at the end. Nothing here is a gate: `make check` does not run it.
"""

from __future__ import annotations

import argparse
import json
import platform
import random
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

from core.casework import cases, protect
from core.db import connect
from eval import demo

MESSAGES, CALLS, PEOPLE = 200_000, 20_000, 3_000
SECRET = "correct horse battery staple"  # noqa: S105  (a synthetic case's passphrase)
EXPERT = "expert:Dana Whitfield"
KINDS = ("plain", "encrypted")
# step -> (what it is called, the bar set for it: seconds first, seconds second)
STEPS: dict[str, tuple[str, float | None, float | None]] = {
    "/claims": ("Claims", None, None),
    "/claim?id=D03": ("A claim, untested (D03)", 3, 1),
    "/claim?id=C05": ("A claim, tested (C05)", 3, 1),
    "/selection": ("Selection", None, None),
    "/timeline": ("Timeline", 3, None),
    "/gaps": ("Gaps", 3, None),
    "/identities": ("People", 3, None),
    "/report/read": ("Report", 60, 60),
    "audit": ("Audit of the 23 claims, no model", None, None),
}
AUDIT_BAR_S = 600  # 100 claims, without the model's own time
MEMORY_BAR_MB = 2_000


def fill(db: Path) -> None:
    """Add the invented messages, calls and people. The rows go straight into the tables, so the
    case cannot be exported as a bundle: its log holds no import of them, as it should not."""
    rng = random.Random(5)  # noqa: S311
    conn = connect(db)
    dev, src = conn.execute("SELECT id, source_id FROM devices ORDER BY id").fetchone()
    owner = conn.execute(
        "SELECT id FROM accounts WHERE device_id = ? ORDER BY id", (dev,)
    ).fetchone()[0]

    def word() -> str:
        pairs = rng.randint(1, 4)
        return "".join(rng.choice("bcdfghklmnprstvw") + rng.choice("aeiou") for _ in range(pairs))

    vocabulary = [word() for _ in range(20_000)]
    words = rng.choices(vocabulary, [1 / (i + 3) for i in range(20_000)], k=2_000_000)
    # A few people hold most of the conversation, as on a real phone.
    who = rng.choices(range(PEOPLE), [1 / (i + 5) for i in range(PEOPLE)], k=MESSAGES + CALLS)

    def when() -> str:
        t = datetime(2024, 1, 1) + timedelta(seconds=rng.randrange(2 * 365 * 86_400))
        return t.strftime("%Y-%m-%dT%H:%M:%SZ")

    apps = ("WhatsApp", "Telegram", "Signal", "SMS")
    with conn:
        for i in range(PEOPLE):
            app, number = apps[i % 4], f"+1646{rng.randint(2_000_000, 9_999_999)}"
            name = " ".join(vocabulary[rng.randrange(3_000, 20_000)].title() for _ in range(2))
            conn.execute(
                "INSERT INTO accounts (id, source_id, locator, app, identifier, display_name)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (f"acc:big:{i}", src, f"big/a{i}", app, number, name),
            )
            conn.execute(
                "INSERT INTO threads (id, source_id, locator, device_id, app)"
                " VALUES (?, ?, ?, ?, ?)",
                (f"thr:big:{i}", src, f"big/t{i}", dev, app),
            )
            conn.execute(
                "INSERT INTO contacts (id, source_id, locator, device_id, name, identifier)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (f"contact:big:{i}", src, f"big/k{i}", dev, name, number),
            )
        messages, recipients, at = [], [], 0
        for n in range(MESSAGES):
            other, out, size = f"acc:big:{who[n]}", rng.random() < 0.5, rng.randint(1, 18)
            body, at = " ".join(words[at : at + size]), (at + size) % 1_990_000
            mid, direction = f"msg:big:{n:07d}", "outgoing" if out else "incoming"
            sides = (owner, other) if out else (other, owner)
            thread = f"thr:big:{who[n]}"
            messages.append((mid, src, f"big/m{n}", thread, sides[0], direction, when(), body))
            recipients.append((mid, sides[1]))
        conn.executemany(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, ts_utc, body) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            messages,
        )
        conn.executemany(
            "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)", recipients
        )
        for n in range(CALLS):
            other, out = f"acc:big:{who[MESSAGES + n]}", rng.random() < 0.5
            sides = (owner, other) if out else (other, owner)
            conn.execute(
                "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
                " to_account_id, direction, ts_utc, duration_s)"
                " VALUES (?, ?, ?, ?, 'Phone', ?, ?, ?, ?, ?)",
                (f"call:big:{n:06d}", src, f"big/c{n}", dev, *sides)
                + ("outgoing" if out else "incoming", when(), rng.randint(0, 900)),
            )
    conn.close()


def build(root: Path) -> None:
    demo.reset(root / "plain")
    (case,) = cases.list_cases(demo.cases_dir(root / "plain"))
    fill(case.db)
    shutil.copytree(root / "plain", root / "encrypted")
    (case,) = cases.list_cases(demo.cases_dir(root / "encrypted"))
    protect.encrypt_case(case, SECRET, EXPERT)


def _memory_mb() -> int | None:
    try:
        import resource
    except ImportError:  # Windows
        return None
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak // (1024 * 1024 if sys.platform == "darwin" else 1024)


def run_step(root: Path, kind: str, step: str) -> dict[str, object]:
    """One step in this process: its first and second time in seconds, and the peak memory."""
    from core import encryption, pipeline
    from ui.app import App, Request

    (case,) = cases.list_cases(demo.cases_dir(root / kind))
    if kind == "encrypted":
        encryption.unlock(case.db, SECRET)
    took: list[float] = []
    if step == "audit":  # last, because it writes to the case
        conn = connect(case.db)
        comps = demo._components(conn, demo.load_gold())
        t = time.perf_counter()
        pipeline.run_audit(conn, comps, config={"demo": "scripted"})
        took.append(time.perf_counter() - t)
    else:
        app = App(home=demo.cases_dir(root / kind), port=8766, model_check=None)
        app.open_case(case)
        path, _, query = step.partition("?")
        args = dict(x.split("=") for x in query.split("&") if x)
        for _ in range(2):
            t = time.perf_counter()
            answer = app.handle(Request("GET", path, args, {"host": "127.0.0.1:8766"}))
            took.append(time.perf_counter() - t)
            if answer.status != 200:
                raise SystemExit(f"{step} answered {answer.status}")
    return {"kind": kind, "step": step, "took": took, "mb": _memory_mb()}


def table(rows: list[dict]) -> str:
    out = [
        "| Step | Plain, first / second (s) | Encrypted, first / second (s) | Peak memory (MB) |"
        " Bar (s) | |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    by = {(r["kind"], r["step"]): r for r in rows}
    for step, (name, first, second) in STEPS.items():
        got = [by[k, step] for k in KINDS if (k, step) in by]
        if not got:
            continue
        met = all(
            (r["mb"] is None or r["mb"] < MEMORY_BAR_MB)
            and all(b is None or t <= b for t, b in zip(r["took"], (first, second), strict=False))
            for r in got
        )
        if step == "audit":
            met = all(r["took"][0] * 100 / 23 <= AUDIT_BAR_S for r in got)
            bar = f"{AUDIT_BAR_S} for 100"
        else:
            bar = " / ".join(f"{b:g}" for b in (first, second) if b is not None) or "none set"
        cells = [
            " / ".join(f"{t:.1f}" for t in by[k, step]["took"]) if (k, step) in by else "-"
            for k in KINDS
        ]
        mb = max((r["mb"] for r in got if r["mb"] is not None), default="-")
        out.append(
            f"| {name} | {' | '.join(cells)} | {mb} | {bar} | {'met' if met else 'MISSED'} |"
        )
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--step", nargs=3, metavar=("FOLDER", "KIND", "STEP"), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.step:
        print(json.dumps(run_step(Path(a.step[0]), a.step[1], a.step[2])))
        return 0
    rows = []
    with tempfile.TemporaryDirectory(prefix="mabillon-large-phone-") as tmp:
        print(f"Building a phone with {MESSAGES:,} invented messages (about a minute)...")
        build(Path(tmp))
        for step, (name, _first, _second) in STEPS.items():
            for kind in KINDS:
                print(f"  {name}, {kind}...", flush=True)
                done = subprocess.run(  # noqa: S603
                    [sys.executable, "-m", "eval.large_phone", "--step", tmp, kind, step],
                    stdout=subprocess.PIPE,
                    text=True,
                    check=True,
                )
                rows.append(json.loads(done.stdout.splitlines()[-1]))
    print(f"\n{platform.platform()}, Python {platform.python_version()}\n")
    print(table(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
