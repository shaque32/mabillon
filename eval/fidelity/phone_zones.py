"""The question about a phone's time zone: which phones it is asked for, what was answered, which
results of a claim are not used because of it, and every sentence a page says of them.

Part of the citation tracer; imports nothing from core/ or ui/ on purpose. A file states one zone
for a phone. A check read in that zone, whose result another zone would change, is stored as
inconclusive and says so at the end of its detail (HELD).
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from eval.fidelity.case_facts import LONG_MONTHS, Facts, utc
from eval.fidelity.case_words import Assumption, CaseWords, Claim
from eval.fidelity.import_lines import zone_words

QUESTION = "Was this phone in {} on every date its claims name?"
WHY = (
    "A phone's file states one time zone. It does not say whether the phone was in another zone"
    " earlier. A result that another zone would change waits for your answer."
)
YES, NO, UNSURE = "Yes, it kept this zone", "No, it was in another zone", "I don't know"
ANSWERS = {"kept": YES, "other": NO, "unknown": UNSURE}
_UNUSED = "Results that another zone would change are not used"
ON_CASE_PAGE = {
    "other": f"{_UNUSED}: Mabillon cannot read another zone for this phone yet.",
    "unknown": f"{_UNUSED}, and the report lists this phone in its Limitations.",
}
IN_REPORT = {
    "kept": "Results that another zone would change stand as read in that zone.",
    "other": f"{_UNUSED}: Mabillon does not read another zone for the phone.",
    "unknown": f"{_UNUSED}.",
}
HELD = re.compile(
    r"(?P<mark>Waits for the examiner's answer about this phone's time zone|Not used, as the answer"
    r" about this phone's time zone was (?P<said>“[^”]+”(?: and “[^”]+”)?)): read in"
    r" (?P<zone>\S+) it is (?P<was>pass|fail); read (?:in (?P<other>\S+)|(?P<two>with its start"
    r" and its end in two zones)) it would be (?P<would>pass|fail|inconclusive)\.$"
)
# a zone the claim's own words write
WRITTEN = re.compile(
    r"\b(?:UTC|GMT|Zulu|[AECMP][SD]?T|(?:Eastern|Central|Mountain|Pacific)(?: Standard| Daylight)?"
    r" Time)\b|\b\d{4}Z\b"
)


def _day(t: datetime) -> str:
    return f"{LONG_MONTHS[t.month - 1]} {t.day}, {t.year}"


def ends(params: dict) -> tuple[datetime, datetime] | None:
    """A window's two ends."""
    w = params.get("window") or {}
    a, b = utc(str(w.get("start_utc") or "")), utc(str(w.get("end_utc") or ""))
    return (a, b) if a and b and w.get("tz") else None


def reread(a: datetime, b: datetime, tz: str, start: str, end: str) -> tuple[datetime, datetime]:
    """The clock times of a window's two ends, read in these zones."""
    tick = timedelta(microseconds=1)
    x = a.astimezone(ZoneInfo(tz)).replace(tzinfo=None)
    y = (b + tick).astimezone(ZoneInfo(tz)).replace(tzinfo=None)
    return (
        x.replace(tzinfo=ZoneInfo(start)).astimezone(UTC),
        y.replace(tzinfo=ZoneInfo(end)).astimezone(UTC) - tick,
    )


DAY = timedelta(days=1)
LONG_DAY = timedelta(hours=25)  # the night the clocks go back
Held = list[tuple[datetime, datetime]]  # the first and last record of each unbroken stretch


def covers(held: Held, a: datetime, b: datetime) -> bool:
    """The overseer's ruling of 2026-12-30: a dated zone record of the phone at most a day before
    a window starts, one at most a day after it ends, and none of its days without one."""
    if not any(x <= a and a - y <= DAY for x, y in held):
        return False
    if not any(b <= y and x - b <= DAY for x, y in held):
        return False
    known = sorted((max(x, a), min(y, b)) for x, y in held if x <= b and a <= y)
    left = [a, *(y for _, y in known)]
    right = [*(x for x, _ in known), b]
    return all(q - p <= LONG_DAY for p, q in zip(left, right, strict=True))


def phone_files(facts: Facts) -> dict[str, str]:
    """Each phone's id -> the SHA-256 of the file it came from."""
    return dict(
        facts.db.execute(
            "SELECT d.id, s.sha256 FROM devices d JOIN sources s ON s.id = d.source_id"
        )
    )


class PhoneZones:
    def __init__(self, facts: Facts, words: CaseWords) -> None:
        self.facts, self.words = facts, words
        own = dict(facts.db.execute("SELECT id, timezone FROM devices"))
        # the phones whose file states a zone, and that zone, as given to the tracer
        self.stated = {
            i: facts.zone_names[p.source]
            for i, p in facts.phones.items()
            if own.get(i)
            and p.source in facts.zone_names
            and not zone_words(facts.db, p.source)  # else the zone is the examiner's
        }
        given = [
            (json.loads(p), by, at)
            for _, at, by, action, p, _ in words.log
            if action == "device.zone_answer"
        ]
        began = words.run[1] if words.run else ""
        self.covered = self._own_records()
        self.now = self._newest(given)
        self.at_audit = self._newest([x for x in given if x[2] <= began])
        # the zone the examiner gave a phone whose file states none the tool reads, for the file
        # the phone is from now; an entry without one clears it
        self.given: dict[str, str] = {}
        files = phone_files(facts)
        for _, at, _, action, p, _ in words.log:
            if action == "device.timezone":
                d = json.loads(p)
                i = d["device_id"]
                if not d.get("zone"):
                    self.given[i] = ""
                elif i in files and self._file_of(d, at) == files[i]:
                    self.given[i] = d["zone"]

    def denied(self, source: str) -> bool:
        """Whether the examiner said the phone of this file was in another zone."""
        p = self.facts.phone_of.get(source)
        return p is not None and self.now.get(p.id, ("",))[0] == "other"

    def to_set(self, source: str) -> list[str]:
        """The words a file gives for its phone's zone, where they name none that can be read and
        the examiner has given none."""
        p = self.facts.phone_of.get(source)
        done = p is not None and self.given.get(p.id)
        return [] if done else zone_words(self.facts.db, source)

    def file_alone(self, source: str, at: tuple[datetime | None, datetime | None]) -> bool:
        """Whether nothing but its file's one word stands for this phone's zone between two
        times: nobody said it kept it, and its own zone records do not cover them."""
        p = self.facts.phone_of.get(source)
        if (
            p is None
            or p.id not in self.stated
            or self.now.get(p.id, ("",))[0] in ("kept", "other")
        ):
            return False
        a, b = at
        if a is None or b is None or p.id in self.now:
            return True
        return not covers(self.covered.get(p.id, []), a, b)

    def _own_records(self) -> dict[str, Held]:
        """When each LEAPP phone recorded its zone, where it recorded one zone (or names of one
        clock) and no change of zone: the stretches its import lists, or, from an older import,
        only the first and last record of each zone and table. None from before 2000 (a clock not
        set yet)."""

        def when(v: object) -> datetime | None:
            try:
                t = datetime.fromisoformat(str(v or "").replace("Z", "+00:00"))
            except ValueError:
                return None
            return t.astimezone(UTC) if t.tzinfo else t.replace(tzinfo=UTC)

        by_source: dict[str, list[str]] = {}
        for i, p in self.facts.phones.items():
            by_source.setdefault(p.source, []).append(i)
        out: dict[str, Held] = {}
        try:
            rows = self.facts.db.execute(
                "SELECT source_id, payload_json FROM source_coverage WHERE importer = 'leapp'"
            ).fetchall()
        except sqlite3.OperationalError:  # an older case without the table: no phone is covered
            return out
        for source, payload in rows:
            phone = (json.loads(payload).get("leapp") or {}).get("device") or {}
            seen = phone.get("zones_seen") or []
            if not phone.get("timezone") or not seen or "zone_spans" in phone:
                continue
            if "zone_stretches" in phone:
                listed = [(when(x), when(y)) for x, y in phone["zone_stretches"]]
            else:
                rows_ = [*seen, *(phone.get("zone_runs") or [])]
                listed = [(when(x.get(k)),) * 2 for x in rows_ for k in ("first", "last")]
            held = sorted({(x, y) for x, y in listed if x and y and x.year >= 2000})
            out |= {i: held for i in by_source.get(source, ())}
        return out

    def _newest(self, given: list[tuple[dict, str, str]]) -> dict[str, tuple[str, str, str]]:
        """Each phone's newest answer, with who gave it and when: an answer is for the zone the
        question named and the file it was given for (its SHA-256; an answer naming none, for the
        file in the case when it was given)."""
        files = phone_files(self.facts)
        last = {
            d["device_id"]: (d["zone"], self._file_of(d, at), d["answer"], by, at)
            for d, by, at in given
        }
        return {
            i: x[2:]
            for i, x in sorted(last.items())
            if self.stated.get(i) == x[0] and files.get(i) == x[1]
        }

    def _file_of(self, d: dict, at: str) -> str:
        """The file an entry about a phone was made for: the one it names, or, for an entry from
        before entries named one, the one in the case when it was made."""
        if "source_sha256" in d:
            return d["source_sha256"] or ""
        row = self.facts.db.execute(
            "SELECT s.sha256, s.imported_at_utc FROM devices d JOIN sources s"
            " ON s.id = d.source_id WHERE d.id = ?",
            (d["device_id"],),
        ).fetchone()
        came = utc(row[1] or "") if row else None
        made = utc(at)
        return row[0] if came and made and made >= came else ""

    # ---- a result that is not used

    def phones(self, params: dict, answers: dict[str, tuple[str, str, str]]) -> list[str]:
        """The phones whose stated zone a window is read in, less each one said to have kept it
        and each LEAPP phone whose own zone records cover the window (never one said to have been
        in another, or not known of): the named ones; where no named phone states that zone, every
        phone that does, or none if the examiner gave a named phone that zone."""
        zone, named = (params.get("window") or {}).get("tz"), params.get("device_ids") or ()
        mine = [i for i, z in self.stated.items() if z == zone]
        if ours := [i for i in mine if i in named]:
            mine = ours
        elif zone and any(self.given.get(i) == zone for i in named):
            return []
        at = ends(params)

        def covered(i: str) -> bool:
            return bool(at and i not in answers and covers(self.covered.get(i, []), *at))

        return [i for i in mine if answers.get(i, ("",))[0] != "kept" and not covered(i)]

    @staticmethod
    def said(phones: list[str], answers: dict[str, tuple[str, str, str]]) -> str:
        """The answers given for these phones, each once; "" while one has none."""
        got = {answers[i][0] for i in phones if i in answers}
        if any(i not in answers for i in phones):
            return ""
        return " and ".join(f"“{v}”" for k, v in ANSWERS.items() if k in got)

    @staticmethod
    def held(c: Claim) -> list[Assumption]:
        """The parts of a claim with such a result."""
        ids = {k.assumption for k in c.checks if HELD.search(k.detail or "")}
        return [a for a in c.assumptions if a.id in ids]

    def line(self, a: Assumption) -> tuple[str, bool] | None:
        """What a page says beside a window with such a result, and whether it waits for an
        answer."""
        at, mine = ends(a.params), self.phones(a.params, self.now)
        if at is None or not mine:
            return None
        zone = a.params["window"]["tz"]
        x, y = (t.astimezone(ZoneInfo(zone)) for t in at)
        days = _day(x)
        if (x.year, x.month) != (y.year, y.month):
            days += f" to {_day(y)}"
        elif x.day != y.day:
            days = f"{LONG_MONTHS[x.month - 1]} {x.day} to {y.day}, {y.year}"
        head = f"The file states one time zone for this phone, {zone}. "
        would = f"This result would be different if the phone had been in another zone on {days}"
        if said := self.said(mine, self.now):
            return (
                f"{head}Times are read in that zone. {would}. The answer about the phone's zone was"
                f" {said}, so this result is not used."
            ), False
        return (
            f"{head}It does not say whether the phone was in another zone earlier. Times are"
            f" read in that zone. {would}, so it waits for your answer about the phone's zone."
        ), True

    def lines(self, parts: list[Assumption]) -> list[tuple[str, bool]]:
        """Those of several parts, each once."""
        return list(dict.fromkeys(x for a in parts if (x := self.line(a)) is not None))

    # ---- the report's limitations

    def limits(self) -> list[str]:
        out = []
        began = self.words.run[1] if self.words.run else ""
        for i, (answer, by, at) in self.now.items():
            means = IN_REPORT[answer]
            if at > began:  # the answer the audit did use comes first
                means = "The audit in this report ran before this answer and did not use it."
                if used := self.at_audit.get(i):
                    out.append(self._answered(i, *used, IN_REPORT[used[0]]))
            out.append(self._answered(i, answer, by, at, means))
        for i in self.waits():
            zone = self.stated[i]
            out.append(
                "A question about a phone's time zone is not answered. The file of"
                f" {self._phone(i)} states one time zone, {zone}. The question"
                f" “{QUESTION.format(zone)}” is not answered. {_UNUSED} until it is."
            )
        return out

    def waits(self) -> list[str]:
        """The phones with no answer yet that a result waits for."""
        held = {
            i
            for c in (self.words.claims[x] for x in self.words.order)
            for a in self.held(c)
            for i in self.phones(a.params, self.now)
        }
        for x in self.words.order:  # and those of a near miss that is not shown
            held |= {*self.words.logged.get(x, {}).get("zone_near_held", ())}
        return [i for i in self.stated if i in held and i not in self.now]

    def _answered(self, i: str, answer: str, by: str, at: str, means: str) -> str:
        return (
            "The answer about a phone's time zone is an expert statement, not a finding. The file"
            f" of {self._phone(i)} states one time zone, {self.stated[i]}. Asked"
            f" “{QUESTION.format(self.stated[i])}”, {by} answered on {at}: “{ANSWERS[answer]}”."
            f" Mabillon did not verify it. {means}"
        )

    def _phone(self, i: str) -> str:
        return f"{self.facts.phones[i].label} ({i})"
