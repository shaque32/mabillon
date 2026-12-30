"""What the audit log holds a page's sentences to: who said what of whom, when, and whether an
audit has used it since.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose. A
row of the case keeps its latest state only, so a sentence made of the row alone can say what
nobody said: that an examiner confirmed an account as a man's who was named as the phone's user
only later, that a claim was audited with a name given after the audit, or that a sign-off was
made on the day the verdicts were run again. The log keeps each statement as it was made.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, replace

type Entry = tuple[int, str, str, str, str, str]  # seq, time, by, action, payload, hash
SIGNED = re.compile(
    r"Verdict (?P<how>confirmed|overridden)(?P<kept> \(kept from the earlier run: nothing it rests"
    r" on changed\))? by (?P<by>.+?), (?P<at>\d{4}-\d\d-\d\d \d\d:\d\d) UTC\."
)


@dataclass(frozen=True)
class SignOff:
    """An examiner's word on a verdict: theirs, on the day they gave it, however often the
    verdicts were run again since. One given in place of the rules' own verdict stays that."""

    how: str  # confirmed, overridden
    by: str
    at: str
    kept: bool = False
    note: str = ""

    @property
    def said(self) -> str:
        kept = " (kept from the earlier run: nothing it rests on changed)" if self.kept else ""
        who, when = person(self.by), self.at[:16].replace("T", " ")
        return f"Verdict {self.how}{kept} by {who}, {when} UTC."


def person(by: str) -> str:
    """An examiner's name as they gave it."""
    return by.removeprefix("expert:")


class CaseLog:
    def __init__(self, c: sqlite3.Connection, log: list[Entry], run: tuple | None) -> None:
        self.log = [(at, by, action, json.loads(p)) for _, at, by, action, p, _ in log]
        started = dict(c.execute("SELECT id, started_at_utc FROM pipeline_runs"))
        config = json.loads(run[5] or "{}") if run else {}
        # when the records were last looked up: running the verdicts again looks nothing up
        self.audited: str = (
            started.get(config.get("evidence_from_run"), run[1] if run else "") if run else ""
        )
        # a case's model jobs all run on its one model, whose file hash a cloud model does not have
        self.cloud = any(
            str(sha).startswith("api:")
            for (sha,) in c.execute("SELECT model_sha256 FROM model_runs")
        )
        self.reviewer = "AI reviewer" if self.cloud else "local AI reviewer"
        # whether a question of the case ever left the computer, and whether an examiner's last
        # word on it lets the next one
        self.sent = self.cloud or any(action == "cloud.sent" for _, _, action, _ in self.log)
        self.allowed = next(
            (
                p.get("allowed") is True and p.get("csam") is not True
                for _, by, action, p in reversed(self.log)
                if action == "set_cloud" and by.startswith("expert:")
            ),
            False,
        )
        # every time an examiner said who used a phone: when, the statement's id, the name
        self.owners = [
            (at, p["stipulation_id"], p["person"])
            for at, _, action, p in self.log
            if action == "stipulation.confirm"
        ]
        self.person = dict(c.execute("SELECT id, person_id FROM stipulations"))
        self.signed = self._signed()
        # each near miss an examiner answered: whether the claim is wrong about it, who, why
        self.answers: dict[str, tuple[bool, str, str]] = {
            p["check_id"]: (action == "near_miss.confirm", by, p.get("reason") or "")
            for _, by, action, p in self.log
            if action in ("near_miss.confirm", "near_miss.leave_open")
        }
        # the reasons with a word Mabillon never prints that an examiner has read in the record
        # who said so, and which entry of the log it is
        self.read: dict[str, tuple[str, int]] = {
            json.loads(x[4]).get("evidence_id", ""): (x[2], x[0])
            for x in log
            if x[3] == "rationale.acknowledge"
        }

    def since(self, at: str) -> bool:
        """Whether something was said after the last audit, which then did not use it."""
        return bool(self.audited) and at > self.audited

    def name_at(self, person: str, at: str) -> str | None:
        """What the person who used a phone was called when an answer about them was given."""
        said = [n for t, s, n in self.owners if t <= at and self.person.get(s) == person]
        return said[-1] if said else None

    def meant(self, link: dict, now: str) -> str:
        """Whom an examiner said an account is used by: the person named at the time."""
        then = self.name_at(link["person_id"], link["decided_at_utc"] or "")
        return now if then in (None, now) else f"{then} (nobody said it of {now})"

    def _signed(self) -> dict[str, SignOff]:
        """Each verdict's sign-off, as the log has it."""
        out: dict[str, SignOff] = {}
        for at, by, action, p in self.log:
            vid = p.get("verdict_id", "")
            if action == "verdict.override":
                out[vid] = SignOff("overridden", by, at, note=p.get("note") or "")
            elif action == "verdict.confirm":
                if vid not in out or out[vid].how != "overridden":
                    out[vid] = SignOff("confirmed", by, at)
            elif action == "verdict.carry" and p.get("from_verdict_id") in out:
                out[vid] = replace(out[p["from_verdict_id"]], kept=True)
        return out


__all__ = ["SIGNED", "CaseLog", "SignOff"]
