"""What an examiner's decisions leave of a number a claim states: which counted records they
dismissed and how many are left, or why the records they accepted do not settle the number.

Part of the citation tracer (claim_state.py uses it); imports nothing from core/ or ui/ on
purpose. The numbers are worked out here from the decisions and the stored records, never read
from the reason the page's sentence stands for.
"""

from __future__ import annotations

from collections.abc import Collection

from eval.fidelity.case_facts import Facts
from eval.fidelity.case_words import IN_WORDS, Assumption, Claim, shown

EACH_SIDE = "do not show a message from each side"


def _stood(c: Claim, a: Assumption) -> dict[str, set[str | None]]:
    """How an expert had decided each supporting record of a part when the verdict was reached."""
    assert c.verdict is not None  # noqa: S101 - the caller has one
    out: dict[str, set[str | None]] = {}
    for x in c.items:
        if x.assumption == a.id and x.stance == "supports":
            before = [w for w in x.reviews if w[4] <= c.verdict.at]
            out.setdefault(x.record, set()).add(before[-1][2] if before else None)
    return out


def _distinct(facts: Facts, ids: Collection[str]) -> int:
    """How many the records are at least: messages of the same words at the same time are one."""
    said = set()
    for i in ids:
        f = facts.recs[i]
        said.add((" ".join(f.words.split()), f.utc) if f.kind == "message" else i)
    return len(said)


def _both(facts: Facts, ids: Collection[str]) -> bool:
    return {"incoming", "outgoing"} <= {facts.recs[i].direction for i in ids}


def dismissed(facts: Facts, c: Claim, a: Assumption) -> tuple[str, list[str]] | None:
    """Rule 3g: a count that stood, and the counted records an expert dismissed since."""
    stood = _stood(c, a)
    p = a.params
    want, op = p.get("expected_count"), p.get("count_op") or "eq"
    for k in c.checks:
        if (k.name, k.assumption) != ("count", a.id) or k.outcome not in ("pass", "fail"):
            continue
        out = sorted(
            i for i in k.records if "dismissed" in (s := stood.get(i, ())) and "accepted" not in s
        )
        if not out or want is None:
            continue
        rest = [i for i in k.records if i not in out and facts.recs[i].utc]
        n = _distinct(facts, rest)
        left = f"{n} {'is' if n == 1 else 'are'} left"
        if k.outcome == "fail":
            why = f"so the count no longer contradicts {IN_WORDS[op]} {want}"
        elif op == "eq" or n < want:
            why = f"and the claim says {IN_WORDS[op]} {want}"
        elif p.get("each_way") and not _both(facts, rest):
            why = f"and they {EACH_SIDE}"
        else:
            continue
        many = f"{len(out)} record{'' if len(out) == 1 else 's'}"
        said = f"An expert dismissed {many} that the count includes: {shown(a.text)}."
        return f"{said} {left}, {why}. Dismissed:", out
    return None


def unsettled(facts: Facts, c: Claim, a: Assumption) -> tuple[str, list[str]] | None:
    """Rule 2d: why the records an expert accepted do not settle a number no check settled."""
    stood = _stood(c, a)
    p = a.params
    want, op = p.get("expected_count"), p.get("count_op") or "eq"
    have = [i for i, s in stood.items() if "accepted" in s]
    if want is None:
        return None
    timed = [i for i in have if facts.recs[i].utc]
    few = _distinct(facts, timed) + len(have) - len(timed)
    waits: list[str] = []
    if op == "le":
        why = "Accepted records do not show that there were no more"
    elif few < want or op == "eq" and len(have) > want:
        some = f", which may be {few} because some repeat others" if few < len(have) else ""
        why = f"{len(have)} accepted{some}, and the claim says {IN_WORDS[op]} {want}"
    elif p.get("each_way") and not _both(facts, have):
        why = f"Accepted records {EACH_SIDE}"
    else:
        counted = {
            i for k in c.checks if (k.name, k.assumption) == ("count", a.id) for i in k.records
        }
        waits = sorted(i for i in counted if not stood.get(i, set()) & {"accepted", "dismissed"})
        why = "No expert has decided yet whether every record belongs to it"
        if not waits:
            return None
    said = f"The number is not settled: {shown(a.text)}. {why}."
    return said + (" Waiting:" if waits else ""), waits
