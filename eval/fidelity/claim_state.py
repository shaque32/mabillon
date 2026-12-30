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
from eval.fidelity.near_misses import CLAIM_DATE, DATE, near, steps

R0, R1 = "\ufdd4", "\ufdd5"  # around a record's id that a link stands for
LINKED = re.compile(f"{R0}(.*?)@?{R1}")  # "@" after the id: the link carries the record's time
FORBIDDEN = re.compile(r"\b(guilty|innocent|leader|deleted)\b", re.I)
CONFIRM = "Contradiction found, confirm to finalize"
SUPPORT = "Support found: do you agree?"
UNTESTED = "Unproven, not tested"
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
CHECK_NAME = {"absence": "no-contact", "same_account": "same-account"}
UNREADABLE = "(a reason this tracer cannot put in plain words)"
NOTHING = "No check settles any part of this claim."
NO_SUPPORT_YET = (
    "No expert or counsel has accepted supporting evidence on an observed phone record that"
    " counts for this claim yet. AI review sorts evidence but cannot make a claim supported."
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
        # of the claim `why` read last: the records its lines name or count, and those with a number
        self.cited: list[str] = []
        self.numbered: dict[str, str] = {}
        self.waiting = [
            c.id
            for c in sorted(
                (words.claims[i] for i in words.order),
                key=lambda c: (self.priority(c), by_name(c.id)),
            )
            if self.priority(c) <= 4 and not self.signed(c)
        ]

    @staticmethod
    def signed(c: Claim) -> bool:
        """The expert confirmed the verdict or set one: the claim waits for nothing more."""
        return c.verdict is not None and c.verdict.confirmed_by is not None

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

    # ---- the verdict's label

    def label(self, c: Claim) -> str:
        v = c.verdict
        if v is None:
            return "Not audited"
        if v.note is not None:
            return f"{v.verdict.capitalize()} (expert override)"
        if v.verdict == "supported":
            return {
                "confirmed": "Supported (expert-confirmed)",
                "checked": "Supported by the records (code checks)",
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
        return not any(a.core and a.template != CLAIM_DATE for a in c.assumptions)

    @staticmethod
    def near(c: Claim) -> list[list[Check]]:
        """What the checks almost matched, in the order the page asks about it."""
        core = {a.id: (a.template, a.params.get("window")) for a in c.assumptions if a.core}
        return near(c.checks, core)

    def near_waiting(self, c: Claim) -> list[list[Check]]:
        """Those that wait for the expert's answer: beside a verdict that is not settled."""
        v = c.verdict
        return self.near(c) if v and v.verdict == "unproven" and v.note is None else []

    def failed_checks(self, c: Claim) -> list[Check]:
        """The failed checks whose records the claim's page lists: those that kept the evidence
        from the model, or else (rules 0.11.0) a count the verdict cites, when the items do not
        show every record it counted."""
        fails = [k for k in c.checks if k.outcome == "fail" and k.records]
        v = c.verdict
        if self.words.logged.get(c.id, {}).get("unlabeled") or v is None:
            return fails
        if v.verdict != "contradicted" or v.note is not None:
            return []
        have = {x.record for x in c.items if x.stance != "irrelevant"}
        counts = [k for k in fails if k.name == "count" and k.id in v.cited.get("checks", ())]
        return counts if any(not have.issuperset(k.records) for k in counts) else []

    def to_confirm(self, c: Claim) -> int:
        """Labels against a part that has to be true, which the expert has to confirm."""
        open_ = c.verdict is not None and c.verdict.verdict == "unproven"
        return sum(self.confirms(x) for x in c.items) if open_ else 0

    @staticmethod
    def support(c: Claim) -> int:
        return sum(x.stance == "supports" for x in c.items)

    # ---- what is not established, and what the claim waits for

    def gaps(self, c: Claim) -> list[str]:
        """The kinds of the core parts the verdict found not covered."""
        v = c.verdict
        if v is None or v.verdict != "unproven" or v.note is not None or self.untested(c):
            return []
        return list(
            dict.fromkeys(
                a.kind for a in c.assumptions if a.core and not v.coverage.get(a.id, (True, ""))[0]
            )
        )

    def owner_only(self, c: Claim) -> bool:
        """The phone-owner stipulation alone holds the claim back."""
        v = c.verdict
        if v is None or v.verdict != "unproven" or self.untested(c):
            return False
        rules = [m[1] for x in v.reasons if (m := re.match(r"Rule (\w+'*)", x))]
        return "3c''" in rules and not {"3d", "3e"} & set(rules)

    def gap_lines(self, c: Claim) -> list[tuple[str, str]]:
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
        if self.untested(c) and not self.signed(c):
            out.append(
                (
                    1,
                    "Not tested: no check Mabillon could set up settles this claim. Check it"
                    " yourself, then confirm or override the verdict.",
                )
            )
        if held := sum(self.withheld(x) is not None for x in c.items if x.stance != "irrelevant"):
            out.append(
                (
                    1,
                    f"{held} model rationale(s) withheld: each uses a word Mabillon does not"
                    " print. Read each item's record and quote yourself, then acknowledge it; the"
                    " verdict cannot be confirmed or overridden until you do.",
                )
            )
        confirm = self.to_confirm(c)
        # one record can be read against several parts of the claim, an item for each
        against_it = len({x.record for x in c.items if self.confirms(x)})
        if confirm:
            out.append(
                (
                    1,
                    f"{CONFIRM}. Mabillon found {against_it} record(s) it reads as contradicting a"
                    " core assumption. Confirm each one you agree with, giving your reason, to"
                    " finalize the verdict as contradicted; dismiss the rest.",
                )
            )
        out += [(1, step) for step in steps(self.near_waiting(c))]
        if yes := self.support(c):
            found = len({x.record for x in c.items if x.stance == "supports"})
            out.append(
                (
                    5 if v.verdict == "supported" else 2,
                    f"Mabillon found {plural(found, 'record')} it reads as support. Check each one:"
                    " accept the ones you agree with and dismiss the rest.",
                )
            )
        against = sum(x.stance in ("contradicts", "complicates") for x in c.items) - confirm
        waits = v.verdict == "unproven" and yes > 0
        if self.owner_only(c) and not (
            self.signed(c) or self.gaps(c) or waits or confirm or against
        ):
            out.append((2, OWNER_ONLY[1]))
        if against:
            out.append((3, f"{plural(against, 'contradicting or complicating item')} to review."))
        if not self.signed(c):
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
        self.cited, self.numbered = [], {}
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
                    "labelled" if "not reviewed)" in reason else "",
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
            elif no in WHOLE and (no != "3" or "expert-confirmed" in reason):
                line = WHOLE[no]
            out.append(line)
        said = [
            self.group(tuple(x.split("\0")), groups[tuple(x.split("\0"))]) if "\0" in x else x
            for x in out
        ]
        return self.with_numbers(said)

    def with_numbers(self, lines: list[str]) -> list[str]:
        """The lines, with a number on each record that reads as another of the claim does even
        with its time: one number is one record through the whole claim, in the order the lines
        show them. `numbered` keeps each one's link by its id."""
        recs = {i: self.facts.recs[i] for i in self.cited if i in self.facts.recs}
        named = {i: self.facts.link(f, True) for i, f in recs.items()}
        many = Counter(named.values())
        out = self.numbered
        next_: Counter[str] = Counter()
        for i in LINKED.findall(" ".join(lines)):
            if i in out or many[named.get(i, "")] < 2:
                continue
            next_[named[i]] += 1
            no = f"({next_[named[i]]})"
            timed = "@" if named[i] != self.facts.link(recs[i], False) else ""
            out[i] = f"{R0}{i}{timed}{no}{R1}"
        return [LINKED.sub(lambda m: out.get(m[1], m[0]), x) for x in lines]

    def links(self, ids: list[str], most: int) -> str:
        """The records a line links: the first few, then how many more. One that reads as another
        in the line does carries its time; `with_numbers` numbers those still alike."""
        self.cited += ids
        plain = [i in self.facts.recs and self.facts.link(self.facts.recs[i], False) for i in ids]
        many = Counter(plain)
        out = []
        for i, name in list(zip(ids, plain, strict=True))[:most]:
            timed = many[name] > 1 and name and self.facts.link(self.facts.recs[i], True) != name
            out.append(f"{R0}{i}{'@' if timed else ''}{R1}")
        if len(ids) > most:
            out.append(f"{len(ids) - most} more")
        return " and ".join(out) if len(out) <= 2 else "; ".join(out[:-1]) + "; and " + out[-1]

    def near_line(self, c: Claim, reason: str) -> str | None:
        """A near miss that no expert has answered: what the check found, and what it is worth."""
        k = next((k for k in c.checks if k.detail and k.detail in reason), None)
        if k is None or "only once an expert confirms" not in reason:
            return None
        if k.name == DATE:
            return (
                f"{shown(k.detail)} It contradicts the claim only once an expert confirms that the"
                " date is wrong as written; until then the claim cannot be supported."
            )
        return (
            "Nearest record, which decides nothing until an expert says the claim is about it:"
            f" {shown(k.detail)}" + (f" Record: {self.links(k.records, 3)}." if k.records else "")
        )

    def group(self, key: tuple[str, ...], ids: list[str]) -> str:
        """The records a label sets against one part, as one line."""
        no, verb, aid, how, once, side = key
        many = len(ids) > 1
        text = shown(self.words.assumptions[aid].text)
        rest = f"Record{'s' if many else ''}: {self.links(ids, 5)}."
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
            + (
                f" A model labelled {'them' if many else 'it'}; nobody has reviewed it."
                if how
                else ""
            )
            + (" Not dismissed yet." if verb == "complicates" else "")
            + (" It counts once you accept it." if once else "")
            + f" {rest}"
        )

    def failed(self, k: Check, a: Assumption) -> str:
        """A failed check: what the records hold against what the claim says."""
        said = shown(a.text)
        recs = [self.facts.recs[i] for i in k.records if i in self.facts.recs]
        held = f"Records: {self.links(k.records, 3)}."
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
        rec = f" ({self.links(k.records, 3)})" if k.records else ""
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
