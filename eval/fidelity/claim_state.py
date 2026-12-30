"""What a claim's verdict says and waits for, worked out from the stored verdict, coverage,
checks and labels: the words every page repeats about a claim, never read off a page.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

import re
from collections import Counter
from zoneinfo import ZoneInfo

from eval.fidelity.case_facts import Fact, Facts, spoken
from eval.fidelity.case_words import Assumption, CaseWords, Check, Claim, Item, by_name, shown
from eval.fidelity.count_left import dismissed, unsettled
from eval.fidelity.near_misses import CLAIM_DATE, DATE, near, steps

R0, R1 = "\ufdd4", "\ufdd5"  # around a record's id that a link stands for
FORBIDDEN = re.compile(r"\b(guilty|innocent|leader|deleted)\b", re.I)
CONFIRM = "Contradiction found, confirm to finalize"
SUPPORT = "Support found: do you agree?"
UNTESTED = "Unproven, not tested"
EXPERT = "Supported (expert-confirmed)"
CHECKED = "Supported by the records (code checks)"
TOPIC = {
    "meaning": "Meaning of words",
    "identity": "Who is behind an account",
    "event": "Event or role",
    "time": "Time",
    "completeness": "Search coverage",
}
GAP = {
    "meaning": "What the words mean, as the claim reads them, is not established.",
    "identity": "The identity link the claim states is not established.",
    "event": "The event or role the claim states is not established.",
    "time": "The time the claim states is not established.",
    "completeness": "What the claim states about the records is not established by the searches;"
    " the searches and each source's coverage are listed with the claim.",
}
OTHER_RULE = (
    "Other verdict rule",
    "No coverage gap; another verdict rule keeps it unproven. The rule's reasons are listed with"
    " the claim.",
)
OWNER_ONLY = (
    "Phone owner, not user",
    "Its checks pass, but it names a person only through the phone-owner stipulation, and whose"
    " phone it is does not say who used it. No supporting record waits for your review: check who"
    " used the phone yourself. It stays unproven until you accept a supporting record.",
)
NEEDS = {
    "meaning": "Only an expert can accept what the words mean.",
    "event": "Only a passing check or an expert can establish what happened.",
    "identity": "Only a passing check or an expert can establish who it was.",
    "completeness": "Only a passing check or an expert can establish what the records leave out.",
    "time": "It needs a passing check or an expert's acceptance.",
}
BACKED = {
    "derived": "a check of the phone records",
    "observed": "the phone records",
    "confirmed": "evidence an expert accepted",
}
STALE = (
    "Not current",
    "Something this verdict rests on changed after the run. Re-run the verdicts, or the full audit"
    " after a claim edit, an identity or person change or an answer about a phone's time zone, to"
    " see what is still not established.",
)
DATE_WRONG = (
    "Contradicted on its date. {said} An expert confirmed that the date is wrong as written. This"
    " does not say that the event did not happen."
)
CHECK_NAME = {"absence": "no-contact", "same_account": "same-account"}
UNREADABLE = "(a reason this tracer cannot put in plain words)"
NOTHING = "No check settles any part of this claim."
NO_SUPPORT_YET = (
    "No expert or counsel has accepted supporting evidence on an observed phone record yet. AI"
    " review sorts evidence but cannot make a claim supported."
)
WHOLE = {
    "3": "Every part of the claim that has to be true is backed, and an expert accepted the"
    " supporting evidence.",
    "3a": NOTHING,
    "3c": NO_SUPPORT_YET,
    "3c'": "Every part of the claim that has to be true passed Mabillon's checks against the phone"
    " records. No model label and no reviewer was used, and no expert has confirmed it. You can"
    " confirm or override it.",
    "3e": "The claim's central point was never tested: no check covers what this kind of claim"
    " turns on.",
}


class ClaimStates:
    """Every claim of the case, in one reading. A case with reviewed evidence, overridden
    verdicts or later edits says more than this knows: those words stay unread and fail."""

    def __init__(self, facts: Facts, words: CaseWords) -> None:
        self.facts, self.words = facts, words
        self.waiting = [
            c.id
            for c in sorted(
                (words.claims[i] for i in words.order),
                key=lambda c: (self.priority(c), by_name(c.id)),
            )
            if self.priority(c) <= 4
        ]

    @staticmethod
    def signoff(c: Claim) -> str | None:
        """An examiner's word on the verdict, by the log: who gave it, when, and the note."""
        x = c.verdict.signed if c.verdict is not None else None
        return x and x.said + (f" Note: {shown(x.note)}" if x.note else "")

    # ---- one item

    def core(self, it: Item) -> bool:
        return self.words.assumptions[it.assumption].core

    def confirms(self, it: Item) -> bool:
        """Accepting the item confirms a contradiction of a part that has to be true."""
        return it.stance == "contradicts" and self.core(it)

    @staticmethod
    def withheld(it: Item) -> str | None:
        """The word for which a model's rationale is not shown."""
        m = FORBIDDEN.search(it.rationale)
        return m[1].lower() if m else None

    def unread(self, it: Item) -> bool:
        """An examiner has yet to say they read the record a withheld reason is about."""
        held = it.bears and self.withheld(it) is not None
        return held and it.id not in self.words.history.read

    @staticmethod
    def overtaken(c: Claim) -> bool:
        """An examiner decided one of its records after its verdict was reached."""
        v = c.verdict
        return v is not None and any(x[4] > v.at for it in c.items for x in it.reviews)

    # ---- the verdict's label

    def label(self, c: Claim) -> str:
        v = c.verdict
        if v is None:
            return "Not audited"
        if v.note is not None:
            return f"{v.verdict.capitalize()} (expert override)"
        if v.verdict == "supported":
            return {
                "confirmed": EXPERT,
                "checked": CHECKED,
                "counsel_reviewed": "Supported (reviewed by counsel)",
            }.get(v.basis or "", "Supported (AI-reviewed)")
        if v.verdict != "unproven":
            return v.verdict.capitalize()
        if self.untested(c):
            return UNTESTED
        if self.to_confirm(c):
            return CONFIRM
        return SUPPORT if self.support(c) else "Unproven"

    @staticmethod
    def untested(c: Claim) -> bool:
        """No part that has to be true asks the records anything: the calendar, about the date
        the claim writes, does not."""
        v = c.verdict
        if v is not None and (v.verdict == "contradicted" or v.note is not None):
            return False  # an examiner's word that the date is wrong, or a verdict of their own
        return not any(a.core and a.template != CLAIM_DATE for a in c.assumptions)

    @staticmethod
    def near(c: Claim) -> list[list[Check]]:
        """What the checks almost matched, in the order the page asks about it."""
        core = {a.id: (a.template, a.params.get("window")) for a in c.assumptions if a.core}
        return near(c.checks, core)

    def answer(self, group: list[Check]) -> tuple[bool, str, str] | None:
        """What an examiner said of a near miss: whether the claim is wrong about it, who, why."""
        said = [self.words.history.answers.get(k.id) for k in group]
        return said[0] if said and None not in said else None

    @staticmethod
    def open(c: Claim) -> bool:
        """The rules reached no verdict on it and no examiner gave their own."""
        return c.verdict is not None and c.verdict.verdict == "unproven" and c.verdict.note is None

    def near_waiting(self, c: Claim) -> list[list[Check]]:
        """Those that wait for the expert's answer: beside a verdict that is not settled."""
        v = c.verdict
        if v is None or v.verdict != "unproven" or v.note is not None:
            return []
        return [g for g in self.near(c) if self.answer(g) is None]

    def failed_checks(self, c: Claim) -> list[Check]:
        """The failed checks whose records the claim's page lists: those that kept the evidence
        from the model, or else (rules 0.11.0) a count the verdict cites, when the items do not
        show every record it counted."""
        fails = [k for k in c.checks if k.outcome == "fail" and k.records]
        v = c.verdict
        if v is None:
            return fails
        if self.words.logged.get(c.id, {}).get("unlabeled"):
            return fails if v.verdict == "contradicted" and not self.overtaken(c) else []
        if v.verdict != "contradicted" or v.note is not None:
            return []
        have = {x.record for x in c.items if x.stance != "irrelevant"}
        counts = [k for k in fails if k.name == "count" and k.id in v.cited.get("checks", ())]
        return counts if any(not have.issuperset(k.records) for k in counts) else []

    def to_confirm(self, c: Claim) -> int:
        """Labels against a part that has to be true, which the expert has to confirm."""
        return sum(self.confirms(x) and x.asks for x in c.items) if self.open(c) else 0

    @staticmethod
    def support(c: Claim) -> int:
        return sum(x.stance == "supports" and x.asks for x in c.items)

    def records(self, c: Claim, against: bool = False) -> int:
        """How many records those labels are on: one read for two parts of a claim is one."""
        return len(
            {
                x.record
                for x in c.items
                if x.asks and (self.confirms(x) if against else x.stance == "supports")
            }
        )

    # ---- what is not established, and what the claim waits for

    def gaps(self, c: Claim) -> list[str]:
        """The kinds of the core parts the verdict found not covered."""
        v = c.verdict
        if v is None or v.verdict != "unproven" or v.note is not None or self.untested(c):
            return []
        if self.overtaken(c):
            return []
        return list(
            dict.fromkeys(
                a.kind for a in c.assumptions if a.core and not v.coverage.get(a.id, (True, ""))[0]
            )
        )

    def owner_only(self, c: Claim) -> bool:
        """The phone-owner stipulation alone holds the claim back."""
        v = c.verdict
        if v is None or v.verdict != "unproven" or v.note is not None or self.untested(c):
            return False
        if self.overtaken(c):
            return False
        rules = [m[1] for x in v.reasons if (m := re.match(r"Rule (\w+'*)", x))]
        return "3c''" in rules and not {"3d", "3e"} & set(rules)

    def gap_lines(self, c: Claim) -> list[tuple[str, str]]:
        if self.overtaken(c) and c.verdict and c.verdict.note is None and not self.untested(c):
            return [STALE]
        kinds = self.gaps(c)
        if kinds:
            return [(TOPIC[k], GAP[k]) for k in kinds]
        v = c.verdict
        if v is None or v.verdict != "unproven" or v.note is not None or self.untested(c):
            return []
        if self.to_confirm(c) or self.support(c) or self.near_waiting(c):
            return []
        return [OWNER_ONLY if self.owner_only(c) else OTHER_RULE]

    def needs(self, c: Claim) -> list[tuple[int, str]]:
        """What the claim asks of the expert, most urgent first."""
        v = c.verdict
        if v is None:
            return [(8, "Not audited yet. Run the audit to check this claim.")]
        out: list[tuple[int, str]] = []
        if self.untested(c) and v.confirmed_by is None:  # their word on it is all it asks for
            out.append(
                (
                    1,
                    "Not tested: no check Mabillon could set up settles this claim. Check it"
                    " yourself, then confirm or override the verdict.",
                )
            )
        if held := sum(self.unread(x) for x in c.items):
            out.append(
                (
                    1,
                    f"{held} model rationale(s) withheld: each uses a word Mabillon does not"
                    " print. Read each item's record and quote yourself, then acknowledge it; the"
                    " verdict cannot be confirmed or overridden until you do.",
                )
            )
        confirm = self.to_confirm(c)
        if confirm:
            out.append(
                (
                    1,
                    f"{CONFIRM}. Mabillon found {self.records(c, True)} record(s) it reads as"
                    " contradicting a core assumption. Confirm each one you agree with, giving your"
                    " reason, to finalize the verdict as contradicted; dismiss the rest.",
                )
            )
        out += [(1, step) for step in steps(self.near_waiting(c))]
        yes = self.support(c)
        if told := self.records(c):
            out.append(
                (
                    5 if v.verdict == "supported" else 2,
                    f"Mabillon found {plural(told, 'record')} it reads as support. Check each one:"
                    " accept the ones you agree with and dismiss the rest.",
                )
            )
        against = (
            sum(x.asks and x.stance in ("contradicts", "complicates") for x in c.items) - confirm
        )
        waits = v.verdict == "unproven" and yes > 0
        if self.owner_only(c) and not (self.gaps(c) or waits or confirm or against):
            out.append((2, OWNER_ONLY[1]))
        if against:
            out.append((3, f"{plural(against, 'contradicting or complicating item')} to review."))
        if self.overtaken(c):
            out.append((4, "You decided evidence after the last verdict run. Re-run verdicts."))
        if v.confirmed_by is None:
            out.append((6, "Verdict not yet confirmed or overridden by you."))
        return sorted(out)

    def priority(self, c: Claim) -> int:
        n = self.needs(c)
        return n[0][0] if n else 9

    # ---- why the verdict, in plain lines

    def why(self, c: Claim) -> list[str]:
        """Every plain line the stored reasons give."""
        v = c.verdict
        if v is None:
            return []
        out: list[str] = []
        groups: dict[tuple[str, ...], list[str]] = {}
        texts = sorted(c.assumptions, key=lambda a: -len(a.text))
        for reason in v.reasons:
            head = re.match(r"Rule (\w+'*)", reason)
            no = head[1] if head else ""
            a = next((x for x in texts if f"'{x.text}'" in reason), None)
            said = shown(a.text) if a is not None else ""
            rec = re.match(r"Rule \w+'*: (\S.*?) (contradicts|complicates) '", reason)
            line = f"{UNREADABLE} {reason}"
            if rec is not None and a is not None and rec[1] in self.facts.recs:
                key = (
                    no,
                    rec[2],
                    a.id,
                    "labelled"
                    if "not reviewed)" in reason
                    else "accepted"
                    if no == "1b" and self.taken(c, rec[1], a.id, rec[2])
                    else "",
                    "once" if CONFIRM in reason else "",
                    "side" if no == "3d" and "non-core" in reason else "",
                )
                if key in groups:
                    groups[key].append(rec[1])
                    continue
                groups[key] = [rec[1]]
                line = "\0".join(key)
            elif no == "1a" and a is not None:
                k = next(
                    (
                        x
                        for x in c.checks
                        if x.assumption == a.id
                        and f"check {x.name} failed" in reason
                        and x.detail in reason
                    ),
                    None,
                )
                line = self.failed(k, a) if k is not None else line
            elif no in ("2d", "3g") and a is not None:
                left = (dismissed if no == "3g" else unsettled)(self.facts, c, a)
                if left is not None:
                    line = left[0] + (f" {links(self.facts, left[1], 5)}." if left[1] else "")
            elif no == "1c":
                line = self.near_line(c, reason) or line
                if line in out:  # one record named on two parts is one line
                    continue
            elif no == "2" and a is not None and a.id in v.coverage:
                covered, tier = v.coverage[a.id]
                if a.template == CLAIM_DATE and not covered:
                    line = (
                        f"Still open: {said}. No record can settle it, because it is about the"
                        " claim's own words. An expert says whether the date is wrong."
                    )
                elif covered and (left := self.open_checks(c, a)):
                    its = f"{' and '.join(left)} check{' is' if len(left) == 1 else 's are'}"
                    line = (
                        f"Rests on {BACKED.get(tier or '', tier or '?')}; its {its} still open:"
                        f" {said}."
                    )
                elif covered:
                    line = f"Shown by {BACKED.get(tier or '', tier or '?')}: {said}."
                elif "is proposed, but no expert has confirmed it" in reason:
                    line = (
                        f"Not established: {said}. Who uses the phone is proposed but not"
                        " confirmed by an expert yet."
                    )
                else:
                    line = f"Not established: {said}. {NEEDS[a.kind]}"
            elif no == "3c''" and a is not None:
                then = (
                    "so the claim waits for an expert to accept a supporting record."
                    if self.owner_only(c)
                    else "so its checks alone cannot make it supported."
                )
                line = (
                    "Passed Mabillon's checks against the phone records, but it names a person"
                    f" only through the phone-owner stipulation: {said}. Whose phone it is does"
                    f" not say who used it, {then}"
                )
            elif no == "3" and "expert-confirmed" in reason and (n := self.still_open(c)):
                line = (
                    "An expert accepted evidence for this claim."
                    f" {'One check on it is' if n == 1 else f'{n} checks on it are'} still open,"
                    " see below."
                )
            elif no in WHOLE and (no != "3" or "expert-confirmed" in reason):
                line = WHOLE[no]
            out.append(line)
        return [
            self.group(tuple(x.split("\0")), groups[tuple(x.split("\0"))]) if "\0" in x else x
            for x in out
        ]

    @staticmethod
    def taken(c: Claim, record: str, part: str, stance: str) -> bool:
        """An expert had accepted this label when the verdict was reached."""
        return any(
            before[-1][2] == "accepted"
            for x in c.items
            if (x.record, x.assumption, x.stance) == (record, part, stance)
            and (before := [w for w in x.reviews if c.verdict and w[4] <= c.verdict.at])
        )

    @staticmethod
    def open_checks(c: Claim, a: Assumption) -> list[str]:
        """The checks on a part that has to be true which could not say either way."""
        if not a.core:
            return []
        names = {k.name for k in c.checks if k.assumption == a.id and k.outcome == "inconclusive"}
        names = names - {"nearest_record"} or names  # a near miss has a line of its own
        return sorted(CHECK_NAME.get(x, x.replace("_", " ")) for x in names)

    def still_open(self, c: Claim) -> int:
        return sum(len(self.open_checks(c, a)) for a in c.assumptions)

    def wrong_date(self, c: Claim) -> list[str]:
        """What the page prints under a verdict that an examiner's word on the claim's own date
        gave."""
        v = c.verdict
        if v is None or v.verdict != "contradicted" or v.note is not None:
            return []
        return [
            DATE_WRONG.format(said=shown(k.detail))
            for k in c.checks
            if k.name == DATE and k.outcome != "pass" and (self.answer([k]) or (False,))[0]
        ]

    def near_line(self, c: Claim, reason: str) -> str | None:
        """A near miss: what the check found, and what it is worth, which is nothing until an
        expert has said that the claim is about it."""
        k = next((k for k in c.checks if k.detail and k.detail in reason), None)
        if k is None:
            return None
        if "only once an expert confirms" not in reason:
            if not (self.answer([k]) or (False,))[0]:
                return None
            if k.name == DATE:
                return DATE_WRONG.format(said=shown(k.detail))
            return (
                "An expert confirmed that the claim is about this record and is wrong about it."
                f" {shown(k.detail)}"
                + (f" Record: {links(self.facts, k.records, 3)}." if k.records else "")
            )
        if k.name == DATE:
            return (
                f"{shown(k.detail)} It contradicts the claim only once an expert confirms that the"
                " date is wrong as written; until then the claim cannot be supported."
            )
        return (
            "Nearest record, which decides nothing until an expert says the claim is about it:"
            f" {shown(k.detail)}"
            + (f" Record: {links(self.facts, k.records, 3)}." if k.records else "")
        )

    def group(self, key: tuple[str, ...], ids: list[str]) -> str:
        """The records a label sets against one part, as one line."""
        no, verb, aid, how, once, side = key
        many = len(ids) > 1
        text = shown(self.words.assumptions[aid].text)
        rest = f"Record{'s' if many else ''}: {links(self.facts, ids, 5)}."
        if no == "3d'":
            return (
                f"A model labelled {plural(len(ids), 'record')} as leaving this open: {text}."
                f" Nobody has reviewed {'them' if many else 'it'}. Mabillon's time check worked"
                " the time out from the phone records, so the label does not block support by"
                f" code checks. You can review it. {rest}"
            )
        return (
            f"{f'{len(ids)} records' if many else 'A record'} {verb[:-1] if many else verb}"
            f" {'a side point of the claim' if side else 'this'}: {text}."
            + {
                "labelled": f" A model labelled {'them' if many else 'it'};"
                " nobody has reviewed it.",
                "accepted": f" An expert accepted {'each' if many else 'it'}.",
            }.get(how, "")
            + (" Not dismissed yet." if verb == "complicates" else "")
            + (" It counts once you accept it." if once else "")
            + f" {rest}"
        )

    def failed(self, k: Check, a: Assumption) -> str:
        """A failed check: what the records hold against what the claim says."""
        said = shown(a.text)
        recs = [self.facts.recs[i] for i in k.records if i in self.facts.recs]
        held = f"Records: {links(self.facts, k.records, 3)}."
        line = (
            self.time_line(a, recs)
            if k.name == "time"
            else self.sender_line(a, recs)
            if k.name == "sender"
            else None
        )
        if line is not None:
            return f"{line} {held}"
        if k.name == "absence" and k.records:
            kinds = Counter({"contact": "contact entry"}.get(f.kind, f.kind) for f in recs)
            has = " and ".join(plural(n, w) for w, n in kinds.most_common())
            return (
                f"The phone records hold {has} in that window, so this does not hold: {said}."
                f" {held}"
            )
        m = re.search(r"Counted (\d+) (\w+); the claim says ([^.]+)", k.detail)
        if k.name == "count" and m:
            return f"The phone records hold {m[1]} {m[2]} where the claim needs {m[3]}: {said}."
        rec = f" ({links(self.facts, k.records, 3)})" if k.records else ""
        name = CHECK_NAME.get(k.name, k.name)
        return f"The {name} check on the phone records{rec} does not match: {said}."

    def time_line(self, a: Assumption, recs: list[Fact]) -> str | None:
        w = a.params.get("window")
        timed = [(f, f.utc) for f in recs if f.utc is not None]
        if not w or not timed:
            return None
        zone, name = ZoneInfo(w["tz"]), zone_said(w["tz"])
        times = list(dict.fromkeys(spoken(t.astimezone(zone)) for _, t in timed))
        kinds, phones = {f.kind for f, _ in timed}, {f.source for f, _ in timed}
        who = (
            "Both phones record"
            if len(phones) == 2
            else f"All {len(phones)} phones record"
            if len(phones) > 2
            else "The phone records"
        )
        what = f"the {timed[0][0].kind if len(kinds) == 1 else 'record'}"
        out = (
            f"{who} {what if len(times) == 1 else 'it'} at {' and at '.join(times)} ({name}), not"
            f" \u201c{w['raw']}\u201d as the claim states."
        )
        for f, t in timed:
            off, own = self.facts.offsets.get(f.id), t.astimezone(zone).utcoffset()
            if off is None or own is None or not f.raw or own.total_seconds() // 60 == off:
                continue
            out += (
                f" {self.facts.called(f.source)} prints it in {offset_said(off)} as"
                f" \u201c{f.raw}\u201d{f.seconds_note}, not in {name}."
            )
        return out

    def sender_line(self, a: Assumption, recs: list[Fact]) -> str | None:
        people = a.params.get("person_ids") or a.params.get("sent_by") or []
        saved: dict[str, list[str]] = {}
        for f in recs:
            if f.kind == "message" and f.ident:
                names = saved.setdefault(f"{f.app} {f.ident}", [])
                if f.name and f.name not in names:
                    names.append(f.name)
        if not saved or not people:
            return None
        froms = " and ".join(
            who + (f" (saved as {', '.join(f'“{x}”' for x in names)})" if names else "")
            for who, names in saved.items()
        )
        copies = "Every copy was" if len(recs) > 1 else "It was"
        return (
            f"No copy of the message came from {' or '.join(people)}. {copies} sent from {froms}."
        )


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def links(facts: Facts, ids: list[str], most: int) -> str:
    """The records a line links: the first few, then how many more. One that reads as another
    does carries its time, and one still alike its number."""
    recs = [facts.recs.get(i) for i in ids]
    plain = [f and facts.link(f, False) for f in recs]
    named = [f and facts.link(f, plain.count(x) > 1) for f, x in zip(recs, plain, strict=True)]
    out = []
    for k, i in enumerate(ids[:most]):
        timed = "@" if named[k] != plain[k] else ""
        no = f"({named[: k + 1].count(named[k])})" if named.count(named[k]) > 1 else ""
        out.append(f"{R0}{i}{timed}{no}{R1}")
    if len(ids) > most:
        out.append(f"{len(ids) - most} more")
    return " and ".join(out) if len(out) <= 2 else "; ".join(out[:-1]) + "; and " + out[-1]


def zone_said(name: str) -> str:
    if name.upper() in ("UTC", "ETC/UTC"):
        return "UTC"
    return name.rsplit("/", 1)[-1].replace("_", " ") + " time"


def offset_said(minutes: int) -> str:
    """A printed clock's offset: "UTC-4", "UTC+5:30"."""
    if minutes == 0:
        return "UTC"
    h, m = divmod(abs(minutes), 60)
    return f"UTC{'+' if minutes > 0 else '-'}{h}" + (f":{m:02d}" if m else "")
