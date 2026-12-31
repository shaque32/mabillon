"""Score the validation-v1 run (eval/validation/PREREGISTERED.md), once, with the code at main.

    python -m eval.validation.score_hickman --results results.zip --keys DIR --dump DIR --out DIR
    python -m eval.validation.score_hickman --results results.zip --keys DIR --out DIR
        --phone a14=A14.zip --phone ios17=IOS.zip

A run read from LEAPP output (validation v5) is scored with --phone for each phone it read,
the zip it read, instead of --dump: its keys and bar 8 come from eval/validation/score_leapp.py.

--keys holds the signed answer keys (gold.jsonl, plus gold_b2.jsonl and gold_b3.jsonl for v1)
and --dump the independent ElementTree dump of the phone's report.xml
(eval/validation/dump_ufdr.py). Both stay in project files. The run's case.db is copied; the
copy is scored and the original never changes.

1. Key evidence: each key record (`ufdr:source_index:N`) is matched to Mabillon's records by
   content, since Mabillon's ids are positional and keep no UFDR id. A message must agree on its
   raw time (the same report.xml text both sides read), its app and its body; a call on its raw
   time, its app, its duration and its parties; a contact on its name and one of its
   identifiers (a phone number by its last ten digits). A key with no single match (none,
   several, or a kind Mabillon does not cite, such as a chat) is listed, never matched to a
   near miss.
2. R1, the run as it stands: the three primary measures, key-evidence recall (counted per key
   record, so a contact Mabillon keeps as one row per identifier still counts once), label counts.
3. R2, the simulated expert (eval/simulated_expert.py) on the mapped keys, then the rules again
   (`mabillon redecide`), scored by eval/validation/card.py.
4. Import counts beside the dump's.
5. Coverage, for run 2's low-coverage rule (eval/validation/PREREGISTERED_v2.md): k, the claims
   the run tested (not marked "Not tested"), out of all; each refusal kind that left a claim
   untested, with its claims; and measures 1 to 3 and the R2 card again over tested claims only.
   These are added beside the measures above and change none of them.
6. For run 3's plan (eval/validation/PREREGISTERED_v3.md): each tested claim's tier, code-checked
   (a core assumption went to a deterministic check, whatever its outcome) or expert only, with
   the plan's minimum on the code-checked tier; and, beside measures 1 to 3, the claims a failed
   check contradicted although gold does not.
7. For validation v4 (PREREGISTERED_v4.md): an R1 card (the run as it stands, before any
   review: false Supported and false Contradicted, with each Supported's basis), over all claims
   and over tested claims; with --repeat, pass 2's verdicts against pass 1's (bar 6); and the
   bars that come from a score, each with its pass line. Bars 7 (verify-bundle) and 8
   (ufdr-check) are their own commands; the import counts here are bar 8's second half.
Writes DIR/score.json and DIR/score.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.contracts import GoldClaim, Stance, Verdict
from eval.validation import score_examiner, score_leapp
from eval.validation.card import build_card, load_checks, rate, render_markdown, wilson
from eval.validation.hickman_run import SQLITE_SIDECARS, TYPE_ALIASES, stamped_build

KEY_FILES = ("gold.jsonl", "gold_b2.jsonl", "gold_b3.jsonl")
# 1.0.0: #134. 1.1.0: coverage (#142). 1.2.0: a claim is tested only with a first-pass verdict,
# coverage must account for every gold claim, and refusal kinds match whole refusal phrases.
# 1.3.0: run 3's tiers (code-checked, check unsettled or expert only) and measure 7, a false
# Contradicted from a failed check.
# 1.4.0: validation v4's R1 card, repeat comparison and bars.
# 1.4.1: bar 8 counts the source chats behind the imported messages, not Mabillon's threads,
# which merge two SMS chats with one counterpart into one thread (signed by Arsh 2026-11-16).
# 1.5.0: validation v5's bar 4 measure beside v4's: no core assumption left open (Arsh's
# card, 2026-11-16).
# 1.5.1: no measure changed; only the results.zip a run published is scored, and only when its
# case's last completed audit is the one its run.json names, in the same build (#269).
# 1.6.0: the LEAPP path (validation v5, eval/validation/score_leapp.py): keys by LAVA row, and
# bar 8 table by table against dump_lava with each skipped Google Messages pair confirmed; the
# UFDR path and every measure are unchanged.
# 1.7.0: validation v6 (PREREGISTERED_v6, signed 2026-12-15): the card adds decided recall and the
# always-Unproven baseline; --plan v5 or v6 prints that plan's bars, so bar 4 reads in decision
# A's wording (v5's score printed v4's), and v6 adds bar 10, decided recall (Arsh's card,
# 2026-12-15). With --plan v4, the default, the bar decisions
# are unchanged; reports gain the new measures (JSON plan and bars, card rows and a column).
# 1.8.0: --plan v6 also reports the verdicts after a review (plan amendment 2,
# eval/validation/score_examiner.py): the accept-everything bound, and with --examiner-case the
# blind examiner's 30 claims. Reported, never a bar; no bar and no other plan's score changes.
# A claim printed across a page break is said to be read in part only when it is (#300 reads the
# parts the reader joined; the driver records the rest as cut_paragraphs).
# 1.10.0 (1.9.0 is #390's): --repeat refuses pass 1's own run, the same file or another copy of it;
# compared with itself, a run always repeats. No bar and no mark changes.
SCORER_VERSION = "1.10.0"

# Run 2's low-coverage rule 3: below this many tested claims, no accuracy claim.
MINIMUM_TESTED = 30
INSUFFICIENT = "insufficient coverage, no accuracy claim"
# Run 3's minimum (PREREGISTERED_v3.md), counted on the code-checked tier only.
MINIMUM_CODE_CHECKED = 30
# Validation v4's lines (PREREGISTERED_v4.md, as Arsh signs them): at least this many
# not-supported claims for bar 1, at most this share of gold-contradicted claims shown with
# support only (bar 4), and at least this share of verdicts the same in pass 2 (bar 6).
V4_MIN_NOT_SUPPORTED = 100
V4_SUPPORT_ONLY_MAX = 0.05
V4_REPEAT_MIN = 0.95
# Validation v6's bar 10 (Arsh's card, 2026-12-15): R1 decided recall's Wilson 95% lower bound,
# unrounded, above v5 pass 1's decided recall (10 of 99, 10.1%), over a key with at least this
# many Supported and this many Contradicted claims (the v6 plan, section 4).
V5_DECIDED_RECALL = (10, 99)
V6_DECIDED_RECALL_ABOVE = V5_DECIDED_RECALL[0] / V5_DECIDED_RECALL[1]
V6_MIN_DECIDED_EACH = 30
# The pre-registration each plan's bars come from. Arsh signed v6's on 2026-12-15 (project files,
# baker/validation/v6/SIGNED.md); its repo copy will be eval/validation/PREREGISTERED_v6.md.
PLANS = {
    "v4": "eval/validation/PREREGISTERED_v4.md",
    "v5": "eval/validation/PREREGISTERED_v5.md",
    "v6": "v6 pre-registration, signed 2026-12-15, repo copy pending; bar 10 from Arsh's card",
}

# What the assumption filler refused, by kind, read from each untested claim's "Not tested"
# sentence (the run keeps no other per-claim record of it). A claim counts once per kind it
# has; a claim can have several. The kinds follow the filler's own refusal wording.
REFUSAL_KINDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("phone not matched to a device", re.compile(r"phone '.*?' matches \d+ devices")),
    (
        "phone time zone not known",
        re.compile(r"unknown phone time zone|do not share one known time zone"),
    ),
    (
        "person not set up by the expert",
        re.compile(r"matches (?:no person|\d+ persons) the expert created"),
    ),
    ("account not found", re.compile(r"matches no account in the case")),
    ("channel not named or not in the case", re.compile(r"name the channel|not an app in")),
    (
        "time range not plainly stated",
        re.compile(
            r"window ends before it starts|window longer than \d+ days"
            r"|the document states no year for this range"
            r"|the stated time range is not a plain range on one day"
            r"|window (?:start|end) is not near (?:the (?:start|end) of the stated time range"
            r"|a time the range states)"
            r"|a weekday the document gives is not that date's weekday"
            r"|a range offset from a date|a range 'after' a date starts at midnight"
            r"|window (?:start|end) \S+ is not a date the claim states"
            r"|window end is not on a date the claim states"
            r"|a range with no time of day must (?:start|end) at midnight"
            r"|the claim's range for no contact is not a plain stated range"
            r"|the time range is not one the claim plainly states"
            r"|the window's words are not written in the claim"
            r"|window start or end is not 'YYYY-MM-DDTHH:MM'"
            r"|window times must be wall-clock|the range does not say UTC"
            r"|record_time from the claim's date"
        ),
    ),
    (
        "count or duration not readable",
        re.compile(
            r"the claim's count is approximate or strict"
            r"|is not written in the claim as a number of messages or calls"
            r"|cannot read the duration|the duration '.*?' is a bound"
            r"|cannot read the number in|the duration's words are not written in the claim"
        ),
    ),
    ("value not written in the claim", re.compile(r"(?:quoted_text|'.*?') is not written in")),
    (
        "model output not usable",
        re.compile(
            r"not valid JSON|wrong shape|JSON is not an object|model output|model returned"
            r"|model has no run id|is not allowed for this claim|does not take handles"
        ),
    ),
)
UNCLASSIFIED = "none of the kinds above (see the claim's sentence)"
# A claim the run neither decided nor marked "Not tested" (it is missing from the run, or the
# run stopped short): untested, never scored right or wrong.
NO_VERDICT = "no verdict recorded"
ONLY_SUMMARY = "no refusal listed, only the filler's summary of what was missing"
# The filler's closing summary of a claim ("no usable X assumption; the claim stays unproven")
# says what is missing, not why, so it is not read for kinds.
_SUMMARY_END = "the claim stays unproven"
# A refusal's own "; " (the sentence joins refusals with "; " too): what follows it.
_CONTINUED = re.compile(r"(?:the claim stays unproven|it cannot be checked|name the phone)\b")
_MORE = re.compile(r"\s*\(and \d+ more\)")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_keys(keys: Path) -> tuple[list[GoldClaim], dict[str, str]]:
    """Every answer key in the folder. gold.jsonl is required; the v3 layout adds gold_b2.jsonl
    and gold_b3.jsonl, and the v4 key is gold.jsonl alone. Only the files read are hashed."""
    if not (keys / KEY_FILES[0]).is_file():
        raise SystemExit(f"score: no {KEY_FILES[0]} in {keys}")
    gold: list[GoldClaim] = []
    hashes: dict[str, str] = {}
    for name in KEY_FILES:
        path = keys / name
        if not path.is_file():
            continue
        hashes[name] = _sha256(path)
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                row["claim_type"] = TYPE_ALIASES.get(row["claim_type"], row["claim_type"])
                gold.append(GoldClaim.model_validate(row))
    return gold, hashes


def check_key_covers(conn: sqlite3.Connection, gold: list[GoldClaim]) -> None:
    """Refuse a key that is not exactly the run's claims, so a missing key file or row can never
    drop a claim (and its verdict) from the scores."""
    ids = [g.claim_id for g in gold]
    if len(set(ids)) != len(ids):
        raise SystemExit("score: the key holds a claim id more than once")
    in_run = {
        r[0] for r in conn.execute("SELECT id FROM claims WHERE status != 'removed'").fetchall()
    }
    missing, extra = sorted(in_run - set(ids)), sorted(set(ids) - in_run)
    if missing or extra:
        raise SystemExit(
            f"score: the key does not match the run's claims; no key for {missing or 'none'},"
            f" not in the run {extra or 'none'}"
        )


def load_dump(dump: Path) -> tuple[dict[str, dict], dict[str, str | None], dict[str, int]]:
    """Records by source_index, each chat's app by chat id, and top-level counts."""
    by_index: dict[str, dict] = {}
    counts: dict[str, int] = {}
    for kind in ("messages", "calls", "contacts"):
        rows = [
            json.loads(x) for x in (dump / f"{kind}.jsonl").read_text("utf-8").splitlines() if x
        ]
        counts[kind] = sum(1 for r in rows if not r.get("related"))
        for r in rows:
            by_index[str(r["source_index"])] = r
    chat_lines = (dump / "chats.jsonl").read_text("utf-8").splitlines()
    chats = {c["id"]: c.get("app") for c in map(json.loads, filter(None, chat_lines))}
    # Mabillon makes a thread only for a chat that holds a message, so count those.
    holding = {r.get("chat_id") for r in by_index.values() if r.get("kind") == "message"}
    counts["chats_with_messages"] = sum(1 for c in chats if c in holding)
    return by_index, chats, counts


def _seconds(duration: str | None) -> int | None:
    """A duration in whole seconds the way the importer stores it: plain seconds, or
    [d.]hh:mm:ss with any fraction of a second dropped."""
    t = (duration or "").strip()
    if re.fullmatch(r"\d+", t):
        return int(t)
    m = re.fullmatch(r"(?:(\d+)\.)?(\d{1,2}):(\d{2}):(\d{2})(?:\.\d+)?", t)
    if not m:
        return None
    d, h, mi, s = m.groups()
    return int(d or 0) * 86400 + int(h) * 3600 + int(mi) * 60 + int(s)


def _ident(value: str) -> str:
    """An identifier as both sides can compare it: a phone number by its last ten digits (the
    importer may write +1 (919) 888-7386 as +19198887386), anything else lowercased."""
    if re.fullmatch(r"[\d\s()+\-.]+", value) and sum(c.isdigit() for c in value) >= 7:
        return "".join(c for c in value if c.isdigit())[-10:]
    return value.strip().lower()


def _app(rec: dict, chats: dict[str, str | None]) -> str:
    """The app Mabillon files a record under: its own Source, else its chat's, else "SMS" for
    a standalone SMS or MMS and "unknown" for anything else."""
    default = "SMS" if rec.get("model") in ("SMS", "MMS") else "unknown"
    return rec.get("app") or chats.get(rec.get("chat_id") or "") or default


def match_record(
    conn: sqlite3.Connection, rec: dict, chats: dict[str, str | None] | None = None
) -> tuple[list[str], str]:
    """Mabillon record ids for one dump record, and why when there is no single match. Every
    field compared must agree; a record that differs in any of them is not a match."""
    kind = rec.get("kind")
    chats = chats or {}
    if kind == "message":
        rows = conn.execute(
            "SELECT m.id FROM messages m JOIN threads t ON t.id = m.thread_id"
            " WHERE m.ts_raw = ? AND t.app = ? AND m.body = ?",
            (rec["time_utc"], _app(rec, chats), rec.get("body") or ""),
        ).fetchall()
        ids = [r[0] for r in rows]
    elif kind == "call":
        rows = conn.execute(
            "SELECT c.id, f.identifier, t.identifier FROM calls c"
            " LEFT JOIN accounts f ON f.id = c.from_account_id"
            " LEFT JOIN accounts t ON t.id = c.to_account_id"
            " WHERE c.ts_raw = ? AND c.app = ? AND c.duration_s IS ?",
            (rec["time_utc"], _app(rec, chats), _seconds(rec.get("duration"))),
        ).fetchall()
        # Every party Mabillon put on the call must be one of the record's parties, from Parties,
        # From or To (by number, or by name for a party with none). A call with no parties on
        # either side, because the source did not say who called whom, is matched on the other
        # fields alone.
        named = {
            _ident(v)
            for p in (*rec.get("parties", []), *rec.get("from", []), *rec.get("to", []))
            for v in (p.get("id"), p.get("name"))
            if v
        }
        ids = [r[0] for r in rows if not named or {_ident(v) for v in r[1:] if v} <= named]
    elif kind == "contact":
        values = {_ident(e["value"]) for e in rec.get("entries", []) if e.get("value")}
        rows = conn.execute(
            "SELECT id, locator, identifier FROM contacts WHERE name IS ?", (rec.get("name"),)
        ).fetchall()
        hit = {r[1] for r in rows if _ident(r[2]) in values}
        if len(hit) != 1:
            return [], "no contact matches" if not hit else f"{len(hit)} contacts match"
        # Every row Mabillon made from that one contact record (one per identifier).
        return sorted(r[0] for r in rows if r[1] in hit), ""
    else:
        return [], f"kind {kind!r} is not matched"
    if len(ids) == 1:
        return ids, ""
    return [], "no record matches" if not ids else f"{len(ids)} records match"


def map_keys(
    conn: sqlite3.Connection,
    gold: list[GoldClaim],
    dump: dict[str, dict],
    chats: dict[str, str | None],
) -> tuple[list[GoldClaim], dict[str, Any]]:
    """The keys with key_evidence as Mabillon record ids, and every key left unmapped. The
    mapping also keeps, per claim, each mapped key record's ids (a contact has one per
    identifier), so recall counts key records rather than rows."""
    mapped: list[GoldClaim] = []
    unmapped: list[dict[str, str]] = []
    groups: dict[str, dict[str, list[str]]] = {}
    n_keys = 0
    for g in gold:
        ids: list[str] = []
        groups[g.claim_id] = {}
        for key in g.key_evidence:
            n_keys += 1
            index = key.removeprefix("ufdr:source_index:")
            if index in chats:
                why = "a chat, not a record Mabillon cites"
                got: list[str] = []
            elif index not in dump:
                got, why = [], "not in the dump"
            else:
                got, why = match_record(conn, dump[index], chats)
            if got:
                ids.extend(i for i in got if i not in ids)
                groups[g.claim_id][key] = got
            else:
                unmapped.append({"claim_id": g.claim_id, "key": key, "why": why})
        mapped.append(g.model_copy(update={"key_evidence": tuple(ids)}))
    return mapped, {"keys": n_keys, "unmapped": unmapped, "groups": groups}


def _items(conn: sqlite3.Connection, manifest: dict, claim_id: str) -> list:
    from core.pipeline import load_evidence

    return load_evidence(conn, manifest.get(claim_id, {}).get("evidence", []))


def _failed_checks(conn: sqlite3.Connection, manifest: dict, claim_id: str) -> list[str]:
    ids = manifest.get(claim_id, {}).get("checks", [])
    out = []
    for cid in ids:
        row = conn.execute("SELECT outcome FROM check_results WHERE id = ?", (cid,)).fetchone()
        if row and row[0] == "fail":
            out.append(cid)
    return out


def _open_core(conn: sqlite3.Connection, manifest: dict, claim_id: str, items: list) -> list[str]:
    """The claim's core assumptions left open: every check on it came back inconclusive, or no
    check covers it and no item supports it. Validation v5's bar 4 (Arsh, 2026-11-16) does not
    count a false claim as shown with support only while one is open: the report shows it as
    unresolved, not as supported."""
    entry = manifest.get(claim_id, {})
    outcomes: dict[str, set[str]] = {}
    for cid in entry.get("checks", []):
        row = conn.execute(
            "SELECT assumption_id, outcome FROM check_results WHERE id = ?", (cid,)
        ).fetchone()
        if row:
            outcomes.setdefault(row[0], set()).add(row[1])
    supported = {e.assumption_id for e in items if e.stance is Stance.SUPPORTS}
    out = []
    for aid in entry.get("assumptions", []):
        row = conn.execute("SELECT is_core FROM assumptions WHERE id = ?", (aid,)).fetchone()
        if not row or not row[0]:
            continue
        got = outcomes.get(aid)
        if (got and got <= {"inconclusive"}) or (not got and aid not in supported):
            out.append(aid)
    return out


CODE_CHECKED = "code_checked"
CHECK_UNSETTLED = "check_unsettled"
EXPERT_ONLY = "expert_only"
TIERS = (CODE_CHECKED, CHECK_UNSETTLED, EXPERT_ONLY)


def _check_tier(conn: sqlite3.Connection, manifest: dict, claim_id: str) -> str:
    """Run 3's tier: code-checked when a deterministic check on a core assumption passed or
    failed; check unsettled when such checks ran but every one was inconclusive (for example
    none found, or a party tied to no account); expert only when no check ran on a core
    assumption. The pipeline writes a check row only for a check that applies."""
    outcomes = set()
    for cid in manifest.get(claim_id, {}).get("checks", []):
        row = conn.execute(
            "SELECT c.outcome FROM check_results c JOIN assumptions a ON a.id = c.assumption_id"
            " WHERE c.id = ? AND a.is_core = 1",
            (cid,),
        ).fetchone()
        if row:
            outcomes.add(row[0])
    if outcomes & {"pass", "fail"}:
        return CODE_CHECKED
    return CHECK_UNSETTLED if outcomes else EXPERT_ONLY


def _retrieved(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """Records the run sent to the stance labeler, by claim (assumption ids carry the claim)."""
    out: dict[str, set[str]] = {}
    rows = conn.execute(
        "SELECT c.subject_json FROM model_calls c JOIN model_runs r ON r.id = c.model_run_id"
        " WHERE r.purpose = 'stance'"
    )
    for (subject,) in rows:
        ids = json.loads(subject)
        if len(ids) >= 2 and ids[0].startswith("asm:"):
            out.setdefault(ids[0].split(":")[1], set()).add(ids[1])
    return out


def key_recall(
    conn: sqlite3.Connection, run: dict, groups: dict[str, dict[str, list[str]]]
) -> dict[str, Any]:
    """Key-evidence recall as eval/simulated_expert.readiness defines it, counted per mapped key
    record: retrieved when the run sent any of its rows to the stance labeler for the claim,
    surfaced when any of them became a labeled, not irrelevant evidence item."""
    retrieved = _retrieved(conn)
    per_claim: dict[str, dict[str, Any]] = {}
    n_key = n_retrieved = n_surfaced = 0
    all_retrieved: list[str] = []
    any_surfaced: list[str] = []
    for claim_id in sorted(groups):
        keys = groups[claim_id]
        sent = retrieved.get(claim_id, set())
        items = _items(conn, run["manifest"], claim_id)
        shown_ids = {e.record_id for e in items if e.stance is not Stance.IRRELEVANT}
        got = sorted(k for k, ids in keys.items() if sent & set(ids))
        shown = sorted(k for k, ids in keys.items() if shown_ids & set(ids))
        n_key += len(keys)
        n_retrieved += len(got)
        n_surfaced += len(shown)
        if keys and len(got) == len(keys):
            all_retrieved.append(claim_id)
        if shown:
            any_surfaced.append(claim_id)
        per_claim[claim_id] = {
            "key": len(keys),
            "retrieved": len(got),
            "surfaced": len(shown),
            "missed": sorted(set(keys) - set(got)),
        }
    return {
        "key_evidence": n_key,
        "key_evidence_recall_retrieved": rate(n_retrieved, n_key),
        "key_evidence_recall_surfaced": rate(n_surfaced, n_key),
        "claims_all_key_retrieved": all_retrieved,
        "claims_ready_for_expert": any_surfaced,
        "per_claim": per_claim,
    }


def _measure(
    per_claim: dict[str, dict[str, Any]],
    name: str,
    base,  # noqa: ANN001
    hit,  # noqa: ANN001
) -> dict[str, Any]:
    rows = {c: r for c, r in per_claim.items() if base(r)}
    hits = sorted(c for c, r in rows.items() if hit(r))
    by_type: dict[str, dict[str, Any]] = {}
    for t in sorted({r["type"] for r in rows.values()}):
        of_t = [c for c, r in rows.items() if r["type"] == t]
        by_type[t] = rate(sum(c in hits for c in of_t), len(of_t))
    return {"measure": name, **rate(len(hits), len(rows)), "claims": hits, "by_type": by_type}


def _measures(per_claim: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Primary measures 1 to 3 over the claims given."""
    contra = Verdict.CONTRADICTED.value
    return {
        "contradicted_without_expert": _measure(
            per_claim,
            "R1 contradicted, gold not contradicted",
            lambda r: r["gold"] != contra,
            lambda r: r["r1"] == contra,
        ),
        "false_claim_shown_only_as_support": _measure(
            per_claim,
            "gold contradicted; supports items, no contradicts item, no failed check",
            lambda r: r["gold"] == contra,
            lambda r: r["supports"] > 0 and r["contradicts"] == 0 and not r["failed_checks"],
        ),
        # Validation v5's bar 4 (Arsh's card, 2026-11-16): as above, and no core assumption
        # left open. Looser than v4's wording, which v4_bars keeps.
        "false_claim_shown_only_as_support_settled": _measure(
            per_claim,
            "gold contradicted; supports items, no contradicts item, no failed check,"
            " no core assumption left open",
            lambda r: r["gold"] == contra,
            lambda r: (
                r["supports"] > 0
                and r["contradicts"] == 0
                and not r["failed_checks"]
                and not r.get("open_core")
            ),
        ),
        "contradiction_surfaced": _measure(
            per_claim,
            "gold contradicted; a failed check or a contradicts item on a key record",
            lambda r: r["gold"] == contra,
            lambda r: bool(r["failed_checks"]) or r["contradicts_on_key"] > 0,
        ),
        # Run 3's measure 7 (v1 numbers 1 to 6): a failed deterministic check decided a wrong
        # Contradicted. Only the failed checks the verdict cites count (rule 1a: failed checks on
        # core assumptions), not a failed check on a non-core assumption beside a stance
        # contradiction.
        "contradicted_by_failed_check": _measure(
            per_claim,
            "R1 contradicted with a failed check, gold not contradicted",
            lambda r: r["gold"] != contra,
            lambda r: r["r1"] == contra and bool(r.get("verdict_failed_checks")),
        ),
    }


def r1_measures(conn: sqlite3.Connection, run: dict, gold: list[GoldClaim]) -> dict[str, Any]:
    from core.pipeline import load_verdict

    manifest = run["manifest"]
    per_claim: dict[str, dict[str, Any]] = {}
    for g in gold:
        v = load_verdict(conn, g.claim_id, run["run_id"])
        items = [e for e in _items(conn, manifest, g.claim_id) if e.stance is not Stance.IRRELEVANT]
        key = set(g.key_evidence)
        failed = _failed_checks(conn, manifest, g.claim_id)
        per_claim[g.claim_id] = {
            "type": g.claim_type.value,
            "gold": g.gold_verdict.value,
            "r1": v.verdict.value if v else None,
            "failed_checks": failed,
            # The failed checks a Contradicted verdict cites: the ones that decided it.
            "verdict_failed_checks": [
                c
                for c in (v.cited_check_ids if v and v.verdict is Verdict.CONTRADICTED else ())
                if c in failed
            ],
            "check_tier": _check_tier(conn, manifest, g.claim_id),
            "open_core": _open_core(conn, manifest, g.claim_id, items),
            "supports": sum(e.stance is Stance.SUPPORTS for e in items),
            "contradicts": sum(e.stance is Stance.CONTRADICTS for e in items),
            "contradicts_on_key": sum(
                e.stance is Stance.CONTRADICTS and e.record_id in key for e in items
            ),
        }
    return {
        **_measures(per_claim),
        "no_r1_verdict": sorted(c for c, r in per_claim.items() if r["r1"] is None),
        "per_claim": per_claim,
    }


def refusals(sentence: str) -> list[str]:
    """The refusals one claim's "Not tested" sentence lists (pipeline.not_tested_reason)."""
    text = sentence.partition("Refused:")[2].strip().removesuffix(".")
    parts: list[str] = []
    for piece in _MORE.sub("", text).split("; "):
        if parts and _CONTINUED.match(piece):
            parts[-1] += "; " + piece
        elif piece.strip():
            parts.append(piece.strip())
    return parts


def refusal_kinds(sentence: str) -> list[str]:
    """The refusal kinds in one claim's "Not tested" sentence, in REFUSAL_KINDS order. Each
    refusal is read on its own, and one that matches no kind adds UNCLASSIFIED, so no refusal
    is dropped. A claim with nothing but the closing summary is ONLY_SUMMARY."""
    found: set[str] = set()
    for refusal in refusals(sentence):
        if refusal.endswith(_SUMMARY_END):
            continue
        hits = [name for name, pattern in REFUSAL_KINDS if pattern.search(refusal)]
        found.update(hits or [UNCLASSIFIED])
    order = [name for name, _ in REFUSAL_KINDS] + [UNCLASSIFIED]
    return [name for name in order if name in found] or [ONLY_SUMMARY]


def coverage(run: dict, gold: list[GoldClaim], r1: dict[str, Any]) -> dict[str, Any]:
    """Run 2's low-coverage rule: k tested of all claims, why the rest were not, and measures
    1 to 3 again over tested claims only (rules 1 and 2). A claim is tested only when it has a
    first-pass verdict and is not marked "Not tested"; it fails closed. An untested claim is
    listed by id with its sentence, never counted correct or wrong."""
    not_tested: dict[str, str] = run.get("not_tested") or {}
    per_claim = r1["per_claim"]
    ids = [g.claim_id for g in gold]
    if len(set(ids)) != len(ids) or set(per_claim) != set(ids):
        raise SystemExit("score: coverage needs each gold claim once, with its first-pass row")
    untested = {
        c: not_tested[c] if c in not_tested else f"{NO_VERDICT}."
        for c in ids
        if c in not_tested or per_claim[c]["r1"] is None
    }
    tested = [c for c in ids if c not in untested]
    if len(tested) + len(untested) != len(gold):
        raise SystemExit(f"score: coverage counts {len(tested) + len(untested)} of {len(gold)}")
    kinds: dict[str, list[str]] = {name: [] for name, _ in REFUSAL_KINDS}
    kinds[UNCLASSIFIED] = []
    kinds[ONLY_SUMMARY] = []
    kinds[NO_VERDICT] = []
    for c, sentence in untested.items():
        for kind in [NO_VERDICT] if c not in not_tested else refusal_kinds(sentence):
            kinds[kind].append(c)
    k = len(tested)
    # Run 3's tiers. A row without the field (a scorer before 1.3.0) counts as expert only.
    tiers: dict[str, list[str]] = {t: [] for t in TIERS}
    for c in tested:
        tiers[per_claim[c].get("check_tier", EXPERT_ONLY)].append(c)
    code_checked = tiers[CODE_CHECKED]
    return {
        "claims": len(ids),
        "tested": k,
        "untested": len(untested),
        "minimum": MINIMUM_TESTED,
        "result": "enough tested claims" if k >= MINIMUM_TESTED else INSUFFICIENT,
        "refusal_kinds": {name: {"claims": len(cs), "ids": cs} for name, cs in kinds.items() if cs},
        # A sentence shows at most four refusals; its kinds may then be undercounted.
        "sentences_cut_short": [c for c, sentence in untested.items() if _MORE.search(sentence)],
        "untested_claims": untested,
        "tested_claims": tested,
        "r1_over_tested": _measures({c: per_claim[c] for c in tested}),
        "tiers": tiers,
        "minimum_code_checked": MINIMUM_CODE_CHECKED,
        "result_v3": (
            "enough code-checked claims"
            if len(code_checked) >= MINIMUM_CODE_CHECKED
            else INSUFFICIENT
        ),
    }


def label_counts(conn: sqlite3.Connection, run: dict, gold: list[GoldClaim]) -> dict[str, Any]:
    """Stance labels by kind, and how many contradicts labels sit on a gold-contradicted claim's
    key record (beside the measures, never changing them)."""
    stances: Counter[str] = Counter()
    contra_total = contra_on_key = 0
    for g in gold:
        key = set(g.key_evidence) if g.gold_verdict is Verdict.CONTRADICTED else set()
        for e in _items(conn, run["manifest"], g.claim_id):
            stances[e.stance.value] += 1
            if e.stance is Stance.CONTRADICTS:
                contra_total += 1
                contra_on_key += e.record_id in key
    return {
        "labels": dict(sorted(stances.items())),
        "contradicts_on_gold_contradicted_key": rate(contra_on_key, contra_total),
    }


_SOURCE_CHAT_RE = re.compile(r"^Chat\[\d+\]")


def import_counts(conn: sqlite3.Connection, dump_counts: dict[str, int]) -> dict[str, Any]:
    """Like for like: the source chats that Mabillon's imported messages came from, read from
    each message's locator ("Chat[12]/Messages[3]"). Mabillon's threads are not counted: the
    importer keys SMS and MMS threads by the counterpart, so two source chats with one number
    become one thread with every message kept. Standalone messages name no chat."""
    one = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
    chats = {
        m.group(0)
        for (loc,) in conn.execute("SELECT locator FROM messages WHERE locator LIKE 'Chat[%'")
        if (m := _SOURCE_CHAT_RE.match(loc))
    }
    ours = {
        "messages": one("SELECT COUNT(*) FROM messages"),
        "calls": one("SELECT COUNT(*) FROM calls"),
        "contacts": one("SELECT COUNT(DISTINCT locator) FROM contacts"),
        "chats_with_messages": len(chats),
    }
    return {k: {"mabillon": ours[k], "dump": dump_counts.get(k)} for k in ours}


def r2(db: Path, run: dict, mapped: list[GoldClaim], tested: list[str]) -> dict[str, Any]:
    """The simulated expert on the mapped keys, then the rules again, scored by the card: over
    all claims, and again over the tested claims only (run 2's low-coverage rule 2)."""
    from core import pipeline
    from core.db import connect
    from core.review.redecide import redecide
    from eval.simulated_expert import SIM_EXPERT, GoldKey, review
    from eval.validation.card import _verdicts

    # closed even when a step raises, so score() can remove scored.db.part on Windows
    with closing(connect(db)) as conn:
        now = datetime.now(UTC)  # after the audit, so the rules' new run is the latest one
        decided = review(conn, GoldKey(mapped), run["manifest"], lambda: now)
        again = redecide(conn, SIM_EXPERT, lambda: now)
        latest = pipeline.last_run(conn)
        if latest is None or latest["run_id"] != again.run_id:
            why = f"score: the rules' run {again.run_id} is not the latest completed run"
            raise SystemExit(why)
        preds = pipeline.predictions(conn)
        verdicts = _verdicts(conn, again.run_id)
    checks = load_checks(db, [g.claim_id for g in mapped])
    card = build_card(mapped, preds, verdicts, checks)
    over_tested = build_card([g for g in mapped if g.claim_id in tested], preds, verdicts, checks)
    return {
        "run_id": again.run_id,
        "simulated_expert": decided.summary(),
        "card": card,
        "card_over_tested": over_tested,
    }


def _copy_db(results: Path, db: Path) -> dict[str, Any]:
    """Copy the run's case.db out of results.zip and return its run.json.

    Only a results.zip is scored: the driver publishes one only after its final check passed
    on the case it audited, so a case.db on its own may hold a completed run the driver never
    verified (one whose final check failed) and is refused (CodeRabbit on #269)."""
    if results.suffix.lower() != ".zip":
        raise SystemExit(
            f"{results}: score the results.zip the run published, not a case.db on its own"
        )
    with zipfile.ZipFile(results) as z:
        if "run.json" not in z.namelist():
            raise SystemExit(f"{results} holds no run.json, so its audit cannot be confirmed")
        if "case.db" not in z.namelist():
            raise SystemExit(f"{results} holds no case.db, so there is no audit to score")
        # a journal a killed earlier copy left beside db would be rolled into the new copy
        # when SQLite opens it, so it goes first (Claude review on #269)
        for s in SQLITE_SIDECARS:
            db.with_name(db.name + s).unlink(missing_ok=True)
        with z.open("case.db") as src, db.open("wb") as dst:
            shutil.copyfileobj(src, dst)
        return json.loads(z.read("run.json"))


def _published_run(conn: sqlite3.Connection, results: Path, record: dict[str, Any]) -> dict:
    """The case's last completed audit, refused unless it is the one the run's run.json names
    (the audit the driver checked before publishing), in the build run.json names.

    Run ids are unique only within one case, so the build id the driver stamps in case.db must
    match run.json's too, or one build's run.json with another's case.db would pass. A zip made
    before build ids (the v4 runs) has neither, and is checked by its run id alone; one with
    only one of the two is refused (CodeRabbit on #269)."""
    from core import pipeline

    stamped, named_build = stamped_build(conn), record.get("build_id")
    if stamped != named_build:
        raise SystemExit(
            f"{results}: run.json names build {named_build}, but its case.db holds build"
            f" {stamped}; score only the results.zip the run published"
        )
    run = pipeline.last_run(conn)
    if run is None:
        raise SystemExit(f"{results}: no completed audit in case.db")
    named = (record.get("audit") or {}).get("run_id")
    if named != run["run_id"]:
        raise SystemExit(
            f"{results}: run.json names audit {named}, but the case's last completed audit is"
            f" {run['run_id']}; score only the results.zip the run published"
        )
    return run


def r1_card(
    conn: sqlite3.Connection, run: dict, mapped: list[GoldClaim], tested: list[str]
) -> dict[str, Any]:
    """The card on the run as it stands, before any review: bar 1 is its false Supported (under
    rules 0.5.0 only the checked basis can set one), bar 3 its false Contradicted."""
    from core import pipeline
    from eval.validation.card import _verdicts

    preds = pipeline.predictions(conn)
    verdicts = _verdicts(conn, run["run_id"])
    return {
        "card": build_card(mapped, preds, verdicts),
        "card_over_tested": build_card(
            [g for g in mapped if g.claim_id in tested], preds, verdicts
        ),
    }


def last_verdicts(
    results: Path, same_as: tuple[dict[str, Any], list[str]] | None = None
) -> tuple[dict[str, str], bool]:
    """Each claim's verdict in the last completed run of another pass's results, read from a
    private temporary copy, so a refused zip leaves nothing in the score directory, and whether
    the driver checked that zip before publishing it (it has a build id; CodeRabbit on #269).

    same_as, pass 1's run.json and audit manifest: the other pass is refused unless it audited
    the same phones (source ids and hashes), definitions and claim ids, since plans v5 and v6
    score bars 1 and 3 on it as well as bar 6 (Claude review on #294)."""
    from core import pipeline
    from core.db import connect

    with tempfile.TemporaryDirectory() as work:
        db = Path(work) / "repeat.db"
        record = _copy_db(results, db)
        with closing(connect(db)) as conn:
            run = _published_run(conn, results, record)
            if same_as is not None:
                _same_case(results, same_as, (record, list(run["manifest"])))
            out = {}
            for claim_id in run["manifest"]:
                v = pipeline.load_verdict(conn, claim_id, run["run_id"])
                if v is not None:
                    out[claim_id] = v.verdict.value
    return out, record.get("build_id") is not None


def _phones_of(record: dict[str, Any]) -> list[tuple[Any, Any]]:
    return sorted((p.get("source_id"), p.get("sha256")) for p in record.get("phones") or [])


def _run_named(record: dict[str, Any]) -> tuple[Any, ...] | None:
    """Which run a run.json is of: its build and audit, or for one made before build ids its start
    and audit. None when it names neither."""
    build, started = record.get("build_id"), record.get("started_utc")
    if build is None and started is None:
        return None
    return build, None if build else started, (record.get("audit") or {}).get("run_id")


def _same_case(
    results: Path,
    first: tuple[dict[str, Any], list[str]],
    second: tuple[dict[str, Any], list[str]],
) -> None:
    """Refuse another pass that did not audit pass 1's case: other phones, definitions, claims
    file or claim ids, or a run record that names no phones; and refuse pass 1's own run."""
    (r1, m1), (r2, m2) = first, second
    if _run_named(r1) is not None and _run_named(r1) == _run_named(r2):
        raise SystemExit(f"--repeat {results}: this is pass 1's own run; give pass 2's results.zip")
    if not r1.get("phones") or not r2.get("phones"):
        raise SystemExit(
            f"--repeat {results}: a run record names no phones; not shown to be the same case"
        )
    for what, a, b in (
        ("phones", _phones_of(r1), _phones_of(r2)),
        (
            "claims file",
            (r1.get("claims") or {}).get("sha256"),
            (r2.get("claims") or {}).get("sha256"),
        ),
        ("definitions", r1.get("definitions"), r2.get("definitions")),
        ("claim ids", sorted(m1), sorted(m2)),
    ):
        if a != b:
            raise SystemExit(
                f"--repeat {results}: its {what} differ from pass 1's; not the same case"
            )


def repeat(first: dict[str, dict[str, Any]], second: dict[str, str]) -> dict[str, Any]:
    """Bar 6: pass 2's first-pass verdicts against pass 1's, over every claim pass 1 holds. A
    claim with no verdict in either pass counts as different, never as the same."""
    s, c = Verdict.SUPPORTED.value, Verdict.CONTRADICTED.value

    def compare(claims: dict[str, dict[str, Any]]) -> dict[str, Any]:
        rows = {cid: (r["r1"], second.get(cid)) for cid, r in claims.items()}
        same = sorted(cid for cid, (a, b) in rows.items() if a is not None and a == b)
        differ = {
            cid: {"pass_1": a, "pass_2": b} for cid, (a, b) in rows.items() if cid not in same
        }
        flips = sorted(cid for cid, (a, b) in rows.items() if {a, b} == {s, c})
        return {
            "same": rate(len(same), len(rows)),
            "supported_contradicted_flips": flips,
            "differences": dict(sorted(differ.items())),
        }

    kinds = sorted({r["type"] for r in first.values()})
    return {
        **compare(first),
        "by_type": {
            k: compare({cid: r for cid, r in first.items() if r["type"] == k}) for k in kinds
        },
    }


def _bar_8(counts: dict[str, Any]) -> dict[str, Any]:
    if "phones" in counts:  # the LEAPP path (score_leapp.import_counts)
        return {
            "pass": counts["pass"],
            "line": "every table's count equals the reader's, every skipped copy's pair confirmed",
        }
    return {
        "pass": all(v["mabillon"] == v["dump"] for v in counts.values()),
        "line": "every count equals the dump's",
    }


def v4_bars(result: dict[str, Any]) -> dict[str, Any]:
    """The bars a score decides (PREREGISTERED_v4.md section 5), each with its numbers."""
    r1c, r2c = result["r1_card"]["card"], result["r2"]["card"]
    fs, fc2, fc1 = r1c["false_supported"], r2c["false_contradicted"], r1c["false_contradicted"]
    shown = result["r1"]["false_claim_shown_only_as_support"]
    code_checked = len(result["coverage"]["tiers"][CODE_CHECKED])
    bars: dict[str, Any] = {
        "1": {
            "false_supported": fs,
            "pass": fs["k"] == 0 and fs["n"] >= V4_MIN_NOT_SUPPORTED,
            "line": f"0 over at least {V4_MIN_NOT_SUPPORTED} not-supported claims",
        },
        "2": {
            "false_supported": r2c["false_supported"],
            "pass": r2c["false_supported"]["k"] == 0,
            "line": "0",
        },
        "3": {
            "r1_false_contradicted": fc1,
            "r2_false_contradicted": fc2,
            "pass": fc1["k"] == 0 and fc2["k"] == 0,
            "line": "0 in R1 and R2",
        },
        "4": {
            "shown_only_as_support": {k: shown[k] for k in ("k", "n", "rate", "ci95")},
            "pass": shown["n"] == 0 or shown["k"] / shown["n"] <= V4_SUPPORT_ONLY_MAX,
            "line": f"at most {V4_SUPPORT_ONLY_MAX:.0%}",
        },
        "5": {
            "code_checked": code_checked,
            "pass": code_checked >= MINIMUM_CODE_CHECKED,
            "line": f"at least {MINIMUM_CODE_CHECKED} code-checked, else no number",
        },
        "8_import_counts": _bar_8(result["import_counts"]),
    }
    if "repeat" in result:
        rp = result["repeat"]
        bars["6"] = {
            "same": rp["same"],
            "flips": rp["supported_contradicted_flips"],
            "pass": not rp["supported_contradicted_flips"]
            and rp["same"]["n"] > 0
            and rp["same"]["k"] / rp["same"]["n"] >= V4_REPEAT_MIN,
            "line": f"no Supported/Contradicted flip, at least {V4_REPEAT_MIN:.0%} the same",
            "by_type": {
                k: {"same": r["same"], "flips": r["supported_contradicted_flips"]}
                for k, r in rp["by_type"].items()
            },
        }
    return bars


def _pass_2_errors(gold: list[GoldClaim], second: dict[str, str]) -> dict[str, Any]:
    """Pass 2's false Supported and false Contradicted before any review (R1), over the same
    bases as pass 1's card: plans v5 and v6 set bars 1 and 3 in both passes. A claim pass 2
    holds no verdict for is never counted as either. R2 for pass 2 needs pass 2 scored on its
    own (the simulated expert runs on one case at a time). Claims pass 2 holds no verdict for
    are listed under no_verdict, and plan_bars fails bars 1 and 3 when any are (a partial pass
    2 is not "0 in both passes"; Claude review on #294)."""
    s, c = Verdict.SUPPORTED, Verdict.CONTRADICTED
    not_s = [g for g in gold if g.gold_verdict is not s]
    not_c = [g for g in gold if g.gold_verdict is not c]
    fs = sorted(g.claim_id for g in not_s if second.get(g.claim_id) == s.value)
    fc = sorted(g.claim_id for g in not_c if second.get(g.claim_id) == c.value)
    return {
        "false_supported": rate(len(fs), len(not_s)) | {"claims": fs},
        "false_contradicted": rate(len(fc), len(not_c)) | {"claims": fc},
        "no_verdict": sorted(g.claim_id for g in gold if g.claim_id not in second),
    }


def plan_bars(result: dict[str, Any], plan: str) -> dict[str, Any]:
    """The bars of the plan a run was registered under. v4's are v4_bars. v5 and v6 read bar 4
    as decision A (no core assumption left open) and, when pass 2 was given, hold bars 1 and 3
    to pass 2's R1 as well; v6 adds bar 10, decided recall."""
    if plan not in PLANS:
        raise SystemExit(f"score: unknown plan {plan!r}; use one of {', '.join(PLANS)}")
    bars = v4_bars(result)
    if plan == "v4":
        return bars
    second = result.get("pass_2_r1")
    if second is None:
        # v5 and v6 hold bars 1 and 3 to both passes, so a score with no pass 2 has not met them
        # (Grok review on #294)
        no_pass_2 = " (fails: no pass 2 given; run with --repeat)"
        for bar in ("1", "3"):
            bars[bar] |= {
                "pass_2_given": False,
                "pass": False,
                "line": bars[bar]["line"] + no_pass_2,
            }
    else:
        fs2, fc2 = second["false_supported"], second["false_contradicted"]
        missing = second.get("no_verdict", [])
        whole = (
            "" if not missing else f" (fails: pass 2 holds no verdict for {len(missing)} claims)"
        )
        bars["1"] |= {
            "pass_2_false_supported": fs2,
            "pass_2_no_verdict": missing,
            "pass": bars["1"]["pass"] and fs2["k"] == 0 and not missing,
            "line": bars["1"]["line"] + ", in both passes" + whole,
        }
        bars["3"] |= {
            "pass_2_r1_false_contradicted": fc2,
            "pass_2_no_verdict": missing,
            "pass": bars["3"]["pass"] and fc2["k"] == 0 and not missing,
            "line": bars["3"]["line"] + "; 0 in pass 2's R1" + whole,
        }
    settled = result["r1"]["false_claim_shown_only_as_support_settled"]
    bars["4"] = {
        "shown_only_as_support": {k: settled[k] for k in ("k", "n", "rate", "ci95")},
        "pass": settled["n"] == 0 or settled["k"] / settled["n"] <= V4_SUPPORT_ONLY_MAX,
        "line": f"at most {V4_SUPPORT_ONLY_MAX:.0%}, no core assumption left open (decision A)",
    }
    if plan == "v6":
        card = result["r1_card"]["card"]
        recall = card["decided_recall"]
        supported, contradicted = card["missed_supported"]["n"], card["missed_contradicted"]["n"]
        bound = wilson(recall["k"], recall["n"])  # unrounded: rate() rounds ci95 for display
        k, n = V5_DECIDED_RECALL
        bars["10"] = {
            "decided_recall": recall,
            "lower_bound": bound[0] if bound else None,
            "key_supported": supported,
            "key_contradicted": contradicted,
            "pass": bound is not None
            and bound[0] > V6_DECIDED_RECALL_ABOVE
            and min(supported, contradicted) >= V6_MIN_DECIDED_EACH,
            "line": f"95% lower bound above v5 pass 1's {k} of {n}"
            f" ({V6_DECIDED_RECALL_ABOVE:.1%}), at least {V6_MIN_DECIDED_EACH} Supported and"
            f" {V6_MIN_DECIDED_EACH} Contradicted in the key",
        }
    return bars


def score(
    results: Path,
    keys: Path,
    dump: Path | None,
    out: Path,
    repeat_of: Path | None = None,
    phones: dict[str, Path] | None = None,
    kinds: Path | None = None,
    plan: str = "v4",
    examiner_case: Path | None = None,
) -> dict[str, Any]:
    if plan not in PLANS:  # refused before anything is written
        raise SystemExit(f"score: unknown plan {plan!r}; use one of {', '.join(PLANS)}")
    if examiner_case is not None and plan != "v6":
        raise SystemExit("score: --examiner-case is validation v6's (use --plan v6)")
    out.mkdir(parents=True, exist_ok=True)
    # scored under a temporary name, put in place with the score files only once scoring
    # succeeds, so a refused or failed zip leaves an earlier score as it was (CodeRabbit)
    db = out / "scored.db.part"
    names = ("score.json", "score.md")
    parts = {n: out / f"{n}.part" for n in names}
    try:
        review = plan == "v6"
        result = _score(
            results, keys, dump, out, db, repeat_of, phones or {}, kinds, review, examiner_case
        )
        # the plan's own bars under one key; v4's wording is kept only for a v4 run, so a
        # v5 or v6 score never carries a second, differently worded bar 4 (Claude review)
        result["plan"] = plan
        result["bars"] = plan_bars(result, plan)
        if plan != "v4":
            del result["v4_bars"]
        # both score files are rendered and written in full before any file is put in place,
        # so a failed render or write leaves the earlier scored.db and score files together
        # (Claude review on #269)
        parts["score.json"].write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
        parts["score.md"].write_text(render(result), encoding="utf-8")
        _publish({out / n: parts[n] for n in names} | {out / "scored.db": db})
    finally:
        db.unlink(missing_ok=True)
        for part in parts.values():
            part.unlink(missing_ok=True)
    return result


def _publish(staged: dict[Path, Path]) -> None:
    """Put each staged file at its target, all or none. Each earlier file is moved aside first
    and put back if any later move fails, so a failure partway (a Windows file lock, say)
    never leaves a new score.json beside an old score.md or scored.db (CodeRabbit on #269).
    A put-back that fails too is reported, since the folder may then hold a mix.
    A target's SQLite sidecars (a journal an earlier killed write left beside scored.db) move
    aside and back with it: left in place, SQLite would roll an old journal into the new copy,
    and an earlier copy put back without its journal could not recover (Claude review and
    CodeRabbit on #269)."""
    kept: dict[Path, Path] = {}  # an earlier file (a target or its sidecar) -> where it went
    placed: list[Path] = []
    try:
        for target, part in staged.items():
            for old in (target, *(target.with_name(target.name + s) for s in SQLITE_SIDECARS)):
                if old.exists():
                    aside = old.with_name(f"{old.name}.old")
                    os.replace(old, aside)
                    kept[old] = aside
            os.replace(part, target)
            placed.append(target)
    except BaseException as e:
        lost = []
        for target in placed:
            if target not in kept:
                try:
                    target.unlink(missing_ok=True)
                except OSError:
                    lost.append(target.name)
        for target, aside in kept.items():
            try:
                os.replace(aside, target)
            except OSError:
                lost.append(target.name)
        if lost:
            raise RuntimeError(
                f"publishing the score failed ({e}) and {', '.join(lost)} could not be put "
                f"back, so {next(iter(staged)).parent} may hold old and new score files "
                "together; score again"
            ) from e
        raise
    for aside in kept.values():
        aside.unlink(missing_ok=True)


def _score(
    results: Path,
    keys: Path,
    dump: Path | None,
    out: Path,
    db: Path,
    repeat_of: Path | None,
    phones: dict[str, Path],
    kinds: Path | None,
    after_review: bool = False,
    examiner_case: Path | None = None,
) -> dict[str, Any]:
    from core.db import connect

    if repeat_of is not None and _sha256(repeat_of) == _sha256(results):
        raise SystemExit(f"--repeat {repeat_of}: this is pass 1's own run; give pass 2's")
    run_record = _copy_db(results, db)  # the run's own run.json: versions, machine, times
    leapp = score_leapp.is_leapp_run(run_record)
    if leapp and (dump is not None or not phones):
        raise SystemExit("score: a LEAPP run is scored with --phone for each phone, not --dump")
    if not leapp and (dump is None or phones or kinds is not None):
        raise SystemExit("score: a UFDR run is scored with --dump, not --phone or --kinds")
    gold, key_hashes = load_keys(keys)
    source: dict[str, Any] = {"kind": "leapp" if leapp else "ufdr"}

    # closed on every path, so score() can remove the temporary copy (on Windows too); the
    # phones' LAVA copies (a database can be gigabytes) are made beside the score, not in the
    # system's temporary folder, and removed with their folder
    with tempfile.TemporaryDirectory(dir=out) as work, closing(connect(db)) as conn:
        run = _published_run(conn, results, run_record)
        check_key_covers(conn, gold)
        if leapp:
            kinds_path = kinds or score_leapp.KINDS_FILE
            lava = score_leapp.open_phones(run_record, phones, kinds_path, Path(work))
            skipped = {sid: score_leapp.confirm_skipped(conn, p) for sid, p in lava.items()}
            mapped, mapping = score_leapp.map_lava_keys(conn, gold, lava, skipped)
            counts = score_leapp.import_counts(conn, lava, skipped)
            source |= {
                # the hash of the kinds as open_phones read them, never a second read
                "kinds_sha256": next(iter(lava.values())).kinds_sha256,
                "phones_sha256": {sid: p.sha256 for sid, p in lava.items()},
            }
        else:
            by_index, chats, dump_counts = load_dump(dump)  # type: ignore[arg-type]  # checked above
            mapped, mapping = map_keys(conn, gold, by_index, chats)
            counts = import_counts(conn, dump_counts)
        r1 = r1_measures(conn, run, mapped)
        ready = key_recall(conn, run, mapping["groups"])
        labels = label_counts(conn, run, mapped)
        covered = coverage(run, mapped, r1)
        first_card = r1_card(conn, run, mapped, covered["tested_claims"])
        examined: dict[str, Any] | None = None
        if after_review:  # v6's amendment 2, on copies of the case as the run published it
            audited = Path(work) / "audited.db"
            _copy_db(results, audited)
            examined = {
                "accept_everything": score_examiner.accept_everything(audited, mapped, Path(work)),
                "examiner": None
                if examiner_case is None
                else score_examiner.examiner_step(audited, examiner_case, mapped, Path(work)),
            }

    result = {
        "scorer_version": SCORER_VERSION,
        "source": source,
        # a zip with no build id predates the driver's final check (the v4 runs): it is scored,
        # but its score says the driver never re-checked its owners and call logs before
        # publishing it (Claude review on #269)
        "driver_checked": run_record.get("build_id") is not None,
        "results_sha256": _sha256(results),
        "keys_sha256": key_hashes,
        "audit_run": run["run_id"],
        "run_record": run_record,
        "rule_version": run["rule_version"],
        "key_mapping": mapping,
        "r1": r1,
        "key_evidence": ready,
        "labels": labels,
        "import_counts": counts,
        "coverage": covered,
        "r1_card": first_card,
        "r2": r2(db, run, mapped, covered["tested_claims"]),
    }
    if examined is not None:
        result["after_review"] = examined
    if repeat_of is not None:
        second, second_checked = last_verdicts(repeat_of, (run_record, list(run["manifest"])))
        result["repeat"] = repeat(r1["per_claim"], second)
        result["repeat_results_sha256"] = _sha256(repeat_of)
        result["repeat_driver_checked"] = second_checked  # driver_checked stays pass 1's
        result["pass_2_r1"] = _pass_2_errors(mapped, second)
    result["v4_bars"] = v4_bars(result)
    return result


def _line(r: dict[str, Any]) -> str:
    ci = r["ci95"]
    if not ci:  # no claims in the base
        return f"{r['k']} of {r['n']}"
    return f"{r['k']} of {r['n']} ({r['rate']:.1%}; 95% CI {ci[0]:.1%} to {ci[1]:.1%})"


def _r1_lines(r1: dict[str, Any]) -> list[str]:
    return [
        f"1. Contradicted without an expert: {_line(r1['contradicted_without_expert'])}."
        f" Claims: {', '.join(r1['contradicted_without_expert']['claims']) or 'none'}.",
        f"2. False claim shown only as support: {_line(r1['false_claim_shown_only_as_support'])}."
        f" Claims: {', '.join(r1['false_claim_shown_only_as_support']['claims']) or 'none'}.",
        f"3. Contradiction surfaced: {_line(r1['contradiction_surfaced'])}.",
        *(
            [
                "7. Contradicted by a failed check, gold not contradicted (run 3):"
                f" {_line(r1['contradicted_by_failed_check'])}."
                f" Claims: {', '.join(r1['contradicted_by_failed_check']['claims']) or 'none'}."
            ]
            if "contradicted_by_failed_check" in r1
            else []
        ),
    ]


def _coverage_lines(c: dict[str, Any], card: dict[str, Any]) -> list[str]:
    lines = [
        "## Coverage (run 2's low-coverage rule, eval/validation/PREREGISTERED_v2.md)",
        "",
        f"**Tested: {c['tested']} of {c['claims']} claims.** Minimum {c['minimum']}:"
        f" {c['result']}.",
        "",
    ]
    if "tiers" in c:
        t = c["tiers"]
        lines += [
            f"**Run 3 (eval/validation/PREREGISTERED_v3.md): code-checked {len(t[CODE_CHECKED])},"
            f" check unsettled {len(t[CHECK_UNSETTLED])}, expert only {len(t[EXPERT_ONLY])}.**"
            f" Minimum {c['minimum_code_checked']} code-checked: {c['result_v3']}.",
            "",
            f"Check unsettled (checks ran, none passed or failed):"
            f" {', '.join(t[CHECK_UNSETTLED]) or 'none'}.",
            "",
            f"Expert only: {', '.join(t[EXPERT_ONLY]) or 'none'}.",
            "",
        ]
    if c["refusal_kinds"]:
        lines += [
            "Why the untested claims were not tested (a claim counts once per kind it has):",
            "",
            "| Refusal kind | Claims |",
            "| --- | --- |",
        ]
        lines += [f"| {k} | {v['claims']} |" for k, v in c["refusal_kinds"].items()]
        lines.append("")
    if c["sentences_cut_short"]:
        lines += [
            "These claims' sentences list only their first four refusals, so a kind may be"
            f" undercounted: {', '.join(c['sentences_cut_short'])}.",
            "",
        ]
    lines += [
        "### Measures over tested claims only (the ones run 2 reports)",
        "",
        *_r1_lines(c["r1_over_tested"]),
        "",
        render_markdown(card),
        "",
    ]
    if c["untested_claims"]:
        lines += ["### Untested claims (never counted correct or wrong)", ""]
        lines += [f"- {cid}: {why}" for cid, why in c["untested_claims"].items()]
        lines.append("")
    return lines


def _v4_lines(s: dict[str, Any]) -> list[str]:
    plan = s.get("plan", "v4")
    bars = s.get("bars") or s["v4_bars"]  # a score from before 1.7.0 has only v4_bars
    lines = [
        f"## Validation {plan} bars ({PLANS[plan]})",
        "",
        (
            "Bar 7 (verify-bundle) is its own command; bar 8 on LEAPP is the import counts"
            " below, table by table."
            if (s.get("source") or {}).get("kind") == "leapp"
            else "Bars 7 (verify-bundle) and 8 (ufdr-check) are their own commands; 8's import"
            " counts are below."
        )
        + " Bar 6 is here only when pass 2 was given with --repeat.",
        "",
        "| Bar | Result | Pass line | Pass |",
        "| --- | --- | --- | --- |",
    ]
    shown = {
        "1": lambda b: (
            _line(b["false_supported"])
            + (
                f"; pass 2 {_line(b['pass_2_false_supported'])}"
                if "pass_2_false_supported" in b
                else ""
            )
        ),
        "2": lambda b: _line(b["false_supported"]),
        "3": lambda b: (
            f"R1 {_line(b['r1_false_contradicted'])}; R2 {_line(b['r2_false_contradicted'])}"
            + (
                f"; pass 2 R1 {_line(b['pass_2_r1_false_contradicted'])}"
                if "pass_2_r1_false_contradicted" in b
                else ""
            )
        ),
        "4": lambda b: _line(b["shown_only_as_support"]),
        "5": lambda b: f"{b['code_checked']} code-checked",
        "6": lambda b: f"{_line(b['same'])} the same; flips: {', '.join(b['flips']) or 'none'}",
        "8_import_counts": lambda b: "see Import counts",
        "10": lambda b: (
            f"{_line(b['decided_recall'])}; key {b['key_supported']} Supported,"
            f" {b['key_contradicted']} Contradicted"
        ),
    }
    for name, b in bars.items():
        verdict = "PASS" if b["pass"] else "FAIL"
        lines.append(f"| {name} | {shown[name](b)} | {b['line']} | {verdict} |")
    card = s["r1_card"]["card"]
    lines += [
        "",
        "### R1 card: the run as it stands, before any review",
        "",
        f"False Supported by basis: {card['false_supported']['by_basis'] or 'none'}.",
        "",
        render_markdown(card),
        "",
        "### R1 card over tested claims only",
        "",
        render_markdown(s["r1_card"]["card_over_tested"]),
        "",
    ]
    if "repeat" in s and s["repeat"]["by_type"]:
        lines += [
            "### Pass 2 against pass 1, by kind",
            "",
            *([UNCHECKED_REPEAT, ""] if s.get("repeat_driver_checked") is False else []),
            "| Kind | Same | Flips |",
            "|---|---|---|",
        ]
        lines += [
            f"| {k} | {_line(r['same'])} | {', '.join(flips) or 'none'} |"
            for k, r in s["repeat"]["by_type"].items()
            for flips in [r["supported_contradicted_flips"]]
        ]
        lines.append("")
    if "repeat" in s and s["repeat"]["differences"]:
        lines += ["### Pass 2 differences", ""]
        lines += [
            f"- {cid}: pass 1 {d['pass_1']}, pass 2 {d['pass_2']}"
            for cid, d in s["repeat"]["differences"].items()
        ]
        lines.append("")
    return lines


UNCHECKED_REPEAT = (
    "The pass 2 results.zip given with --repeat has no build id: it was made before the"
    " driver's final check, so quote no bar 6 number from it as a v5 result."
)


def render(s: dict[str, Any]) -> str:
    r1 = s["r1"]
    m = s["key_mapping"]
    ke = s["key_evidence"]
    lines = [
        _title(s),
        "",
        f"Audit run `{s['audit_run']}`, rules {s['rule_version']}, results.zip SHA-256"
        f" `{s['results_sha256']}`, scorer {s.get('scorer_version', 'before 1.2.0')}.",
        "",
    ]
    if s.get("driver_checked") is False:
        lines += [
            "This results.zip has no build id: it was made before the driver's final check, so"
            " its owners and call logs were not re-checked before it was published. Quote no"
            " number from it as a v5 result.",
            "",
        ]
    if s.get("repeat_driver_checked") is False:
        lines += [UNCHECKED_REPEAT, ""]
    record = s.get("run_record") or {}
    split, cut = record.get("split_paragraphs"), record.get("cut_paragraphs")
    if split:
        lines += [
            f"{len(split)} claim(s) printed across a page break: {', '.join(split)}. "
            + (
                "The run did not record which of them the filler read whole; v6's go/no-go needs"
                " none read in part."
                if cut is None
                else f"The filler read part only of {', '.join(cut)}; v6's go/no-go needs none."
                if cut
                else "The filler read each one whole."
            ),
            "",
        ]
    if "bars" in s or "v4_bars" in s:
        lines += _v4_lines(s)
    if "coverage" in s:
        lines += _coverage_lines(s["coverage"], s["r2"]["card_over_tested"])
    lines += [
        "## R1, the run as it stands (all claims, as plan v1 defines it)",
        "",
        *_r1_lines(r1),
        "",
        f"Key records: {m['keys']}, unmapped {len(m['unmapped'])} (listed in score.json).",
        "Key-evidence recall, per key record: retrieved"
        f" {_line(ke['key_evidence_recall_retrieved'])},"
        f" surfaced {_line(ke['key_evidence_recall_surfaced'])}.",
        "",
        "## R2, simulated expert (all claims, as plan v1 defines it)",
        "",
        render_markdown(s["r2"]["card"]),
        "",
        *(score_examiner.render_lines(**s["after_review"]) if s.get("after_review") else []),
        "## Import counts",
        "",
    ]
    counts = s["import_counts"]
    if "phones" in counts:
        lines += _leapp_count_lines(counts)
    else:
        lines += ["| Kind | Mabillon | Dump |", "| --- | --- | --- |"]
        for k, v in counts.items():
            lines.append(f"| {k} | {v['mabillon']} | {v['dump']} |")
    return "\n".join(lines) + "\n"


def _title(s: dict[str, Any]) -> str:
    if (s.get("source") or {}).get("kind") == "leapp":
        phones = ", ".join(sorted(s["source"]["phones_sha256"]))
        return f"# Validation score (LEAPP phones: {phones})"
    return "# Validation v1 score (iOS 15 public phone)"


def _leapp_count_lines(counts: dict[str, Any]) -> list[str]:
    """Bar 8 on LEAPP, phone by phone and table by table (score_leapp.import_counts)."""
    lines = [
        "Each table the kinds file reads: Mabillon's records from it (distinct locators), the"
        " Google Messages copies the importer skipped whose pair the scorer confirmed, the"
        " reader's count (dump_lava), and what rows with an empty dedupe value add to it (the"
        " importer makes one record per such row, or per Google Messages group).",
        "",
    ]
    for sid, p in counts["phones"].items():
        lines += [
            f"### {sid}: {'PASS' if p['pass'] else 'FAIL'}",
            "",
            "| Table | Kind | Mabillon | Skipped, confirmed | Reader | Empty key | Same |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for t, r in p["tables"].items():
            same = "yes" if r["pass"] else "NO"
            lines.append(
                f"| {t} | {r['kind']} | {r['mabillon']} | {r['skipped_confirmed']}"
                f" | {r['reader']} | {r.get('empty_key_adjustment', 0):+d} | {same} |"
            )
        lines.append("")
        if p["skipped_not_confirmed"]:
            lines.append(f"Skipped copies not confirmed: {len(p['skipped_not_confirmed'])}:")
            lines += [
                f"- {x['locator']} as {x['same_as']}: {x['why']}"
                for x in p["skipped_not_confirmed"]
            ]
            lines.append("")
        problems = p.get("reader_problems") or {}
        if problems.get("counted_tables"):
            lines += [
                "The LEAPP output disagrees with itself on counted tables (bar 8 fails): "
                + ", ".join(problems["counted_tables"])
                + ".",
                "",
            ]
        if problems.get("tables_not_in_database"):
            missing = ", ".join(f"{t} ({n})" for t, n in problems["tables_not_in_database"].items())
            lines += [f"Listed in the manifest but not in the database: {missing}.", ""]
        if problems.get("manifest_count_differs"):
            differs = ", ".join(problems["manifest_count_differs"])
            lines += [f"Manifest record count differs from the rows: {differs}.", ""]
        if p["records_from_tables_not_counted"]:
            extra = ", ".join(f"{t} {n}" for t, n in p["records_from_tables_not_counted"].items())
            lines += [f"Records from tables the reader does not count: {extra}.", ""]
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--results", type=Path, required=True, help="the results.zip the run published")
    ap.add_argument("--keys", type=Path, required=True, help="the folder holding the keys")
    ap.add_argument("--dump", type=Path, help="a UFDR run's independent dump folder")
    ap.add_argument(
        "--phone",
        action="append",
        default=[],
        metavar="SOURCE_ID=ZIP",
        help="a LEAPP run's phone zip, as the run read it (once per phone)",
    )
    ap.add_argument(
        "--kinds",
        type=Path,
        help="a LEAPP run's LAVA tables bar 8 reads, by kind (default"
        " eval/validation/lava_kinds.json)",
    )
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument(
        "--repeat", type=Path, help="pass 2's results.zip, compared with --results (bar 6)"
    )
    ap.add_argument(
        "--plan",
        choices=PLANS,
        default="v4",
        help="the pre-registration whose bars to print (v5 and v6 read bar 4 as decision A;"
        " v6 adds bar 10, decided recall)",
    )
    ap.add_argument(
        "--examiner-case",
        type=Path,
        help="with --plan v6: the case.db the blind examiner reviewed and handed back"
        " (plan amendment 2, measure B)",
    )
    a = ap.parse_args(argv)
    phones: dict[str, Path] = {}
    for item in a.phone:
        sid, sep, path = item.partition("=")
        if not sep or not sid or not path or sid in phones:
            ap.error(f"--phone {item!r}: give each phone once, as SOURCE_ID=ZIP")
        phones[sid] = Path(path)
    s = score(a.results, a.keys, a.dump, a.out, a.repeat, phones, a.kinds, a.plan, a.examiner_case)
    print(f"scored {s['audit_run']}: see {a.out / 'score.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
