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

# what an audit reads beside the records of the phones: a kind of entry, and the words for it
AUDITED = (
    ("stipulation.", "who used a phone changed"),
    ("identity.", "an account's link to a person changed"),
    ("person.", "a person or their other names changed"),
    ("device.names", "a phone's names changed"),
    ("account.names", "an account's names changed"),
    ("device.timezone", "a phone's time zone changed"),
    ("device.zone_answer", "a phone's time zone changed"),
    ("case.event.", "an event the document defines changed"),
)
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
    since: tuple[tuple[str, str], ...] = ()  # who confirmed an override after it was made, when

    @property
    def said(self) -> str:
        kept = " (kept from the earlier run: nothing it rests on changed)" if self.kept else ""
        who, when = person(self.by), self.at[:16].replace("T", " ")
        return f"Verdict {self.how}{kept} by {who}, {when} UTC."

    @property
    def confirmed_since(self) -> list[str]:
        """A line for each examiner who confirmed the override, with the last time they did."""
        last = {by: at for by, at in sorted(self.since, key=lambda x: x[1])}
        return [
            SignOff("confirmed", by, at).said for by, at in sorted(last.items(), key=lambda x: x[1])
        ]


@dataclass(frozen=True)
class Again:
    """A decision on a record that an audit asks for again, because the claim read otherwise when
    it was made: what the claim said then, where that is not what the audit read."""

    text: str | None  # its words then
    kind: str | None  # its type then

    @property
    def since(self) -> str:
        """What was done to the claim after the decision."""
        return "the claim was reworded" if self.text else "the claim's type was changed"

    @property
    def then(self) -> str:
        said = f"The claim read then: “{self.text}”" if self.text else ""
        listed = f"It was listed as {self.kind.replace('_', ' ')} then." if self.kind else ""
        return f"{said} {listed}".strip()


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
        self.changes = self._changes(c)
        # what was done to a claim's own words or type since the run its verdict is of
        began = run[1] if run else ""
        self.edited: dict[str, str] = {}
        for at, _, action, p in self.log:
            did = "type" if action == "claim.type" else "text"
            said = action == "claim.type" or (action == "claim.status" and p.get("text"))
            if said and began and at > began:
                had = self.edited.get(p["claim_id"], did)
                self.edited[p["claim_id"]] = did if had == did else "text and type"
        # the claims an examiner answered about a near miss on, or decided a record of, since then
        self.answered = {
            p.get("claim_id", "")
            for at, _, action, p in self.log
            if action.startswith("near_miss.") and began and at > began
        }
        # each decision on a record: its entry, and whether an audit made it to ask again
        self.decide = {
            d["review_id"]: (seq, "claim_changed" in d)
            for seq, _, _, action, p, _ in log
            if action == "evidence.decide" and "review_id" in (d := json.loads(p))
        }
        self.reads = self._reads(log)
        # who was ever said to have used each phone that is still in the case: phone, person, name.
        # An older entry names no person, and each phone then had one id, whoever used it
        self.users: list[tuple[str, str, str]] = []
        # such older statements: when, the statement's id, the name
        self.owners: list[tuple[str, str, str]] = []
        # the people an examiner added by a name the document gives, whoever's phone they used
        self.added: set[str] = set()
        for at, _, action, p in self.log:
            phone = str(p.get("stipulation_id", "")).removeprefix("stip:device_owner:")
            if action == "stipulation.confirm":
                who = p.get("person_id") or f"person:{phone}:owner"
                self.users.append((phone, who, p["person"]))
                if not p.get("person_id"):
                    self.owners.append((at, p["stipulation_id"], p["person"]))
            elif action == "case.remove_file":
                gone = {
                    str(x).rpartition("device_owner:")[2] for x in p.get("stipulations_removed", ())
                }
                self.users = [("" if x[0] in gone else x[0], *x[1:]) for x in self.users]
            elif action == "person.add":
                self.added.add(p["person_id"])
            elif action == "person.remove":
                self.added.discard(p.get("person_id", ""))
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

    def _changes(self, c: sqlite3.Connection) -> list[str]:
        """What an audit reads that changed after the last one, in words, each kind once. With it
        changed, only another audit can tell whether a verdict still stands."""
        late = [(action, p) for at, _, action, p in self.log if self.since(at)]
        out = [
            words
            for kind, words in AUDITED
            # somebody taken out with the statement about their phone is that change, said once
            if any(a.startswith(kind) and p.get("user_of") is None for a, p in late)
        ]
        files = c.execute("SELECT imported_at_utc FROM sources WHERE kind != 'govdoc'")
        if any(self.since(at) for (at,) in files):
            out.append("a phone report was added")
        return list(dict.fromkeys(out))

    @staticmethod
    def _reads(log: list[Entry]) -> dict[str, list[tuple[int, str, str]]]:
        """Each claim's words and type, from which entry on."""
        out: dict[str, list[tuple[int, str, str]]] = {}
        for seq, _, _, action, payload, _ in log:
            if action not in ("claim.add", "claim.status", "claim.type"):
                continue
            p = json.loads(payload)
            had = out.setdefault(p["claim_id"], [])
            _, text, kind = had[-1] if had else (0, p.get("was_text") or "", "")
            if not had and action != "claim.add":
                had.append((0, text, p.get("was", "") if action == "claim.type" else ""))
            new = p.get("claim_type") or kind if action != "claim.status" else kind
            had.append((seq, p.get("text") or text, new))
        return out

    def again(self, claim: str, asked: str, before: str) -> Again | None:
        """What an audit asks a decision again for: the claim read otherwise when it was made than
        when the audit read it. asked, before: the two decisions' ids."""
        (at, by_audit), (then, _) = (self.decide.get(x, (0, False)) for x in (asked, before))
        if not (at and then and by_audit):
            return None
        new, old = (
            next((x for x in reversed(self.reads.get(claim, ())) if x[0] < n), (0, "", ""))
            for n in (at, then)
        )
        text = old[1] if old[1] != new[1] else None
        kind = old[2] if old[2] != new[2] else None
        return Again(text, kind) if text or kind else None

    @property
    def changed(self) -> str:
        """What an audit reads that changed since: "who used a phone changed"."""
        *most, last = self.changes or [""]
        return f"{', '.join(most)} and {last}" if most else last

    def since(self, at: str) -> bool:
        """Whether something was said after the last audit, which then did not use it."""
        return bool(self.audited) and at > self.audited

    def once_of(self, person: str) -> list[str] | None:
        """The phones somebody was said to have used, for a person the case has for that alone;
        "" stands for one that is no longer in it."""
        phones = [phone for phone, who, _ in self.users if who == person]
        return list(dict.fromkeys(phones)) if phones and person not in self.added else None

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
                else:
                    out[vid] = replace(out[vid], since=(*out[vid].since, (by, at)))
            elif action == "verdict.carry" and p.get("from_verdict_id") in out:
                out[vid] = replace(out[p["from_verdict_id"]], kept=True)
        return out


__all__ = ["SIGNED", "Again", "CaseLog", "SignOff"]
