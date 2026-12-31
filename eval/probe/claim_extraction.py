"""Claim extraction check: does claim proposal pull every claim, faithfully and safely typed?

EVAL ONLY, synthetic affidavits only (case01, case03-06; case02 is never read). Plan and bars,
fixed 2026-12-15 before the scored run: /mnt/project-files/baker/plans/validate-claim-extraction.md.

  run    the product's claim proposal (core/claims/propose.py, signed prompt claims.md) on each
         case's mock affidavit with the cloud model, one database per case. Spends money:
         eval only, with a hard stop at --max-usd.
  score  scores a run's databases, no model call: coverage recall (B1), grounding (B2), code
         flags for B3-B5, the grading sheet, and B3-B6 from the grades file once graded. Only
         the databases run.json lists, with their recorded sha256, are scored.
  json   scores the proposals stored in an eval/bench/cloud_steps.py result.json (case01 only,
         no spans), no model call.

Why split-aware: the signed prompt asks the model to split sentences that join several facts,
while gold claims are often compound. A gold claim is found (B1) when proposals from its
paragraph, taken together, keep every anchor of it (quoted words, numbers, months, handles and
other identifiers, ALL-CAPS names) and at least MATCH_AT of its content words. A proposal counts
toward a gold claim only when it reads as a clause (fair_steps.has_clause) and at least MATCH_AT
of its own content words are in that gold claim, so unrelated pieces cannot pool words. Unlike
fair_steps.split_match, one proposal may count toward two gold claims of a paragraph when it fits
both.

The code flags only point a grader at likely problems; the graded answers decide B3-B6. Every
proposal is graded against its paragraph alone, on a sheet that does not show gold.

Usage (from the repo root):
  env -u ANTHROPIC_BASE_URL BAKER_ANTHROPIC_API_KEY="$BAKER_BENCH_API_KEY" \\
      python -m eval.probe.claim_extraction run --out DIR [--cases case01,case03] [--max-usd 2.5]
      (a run that stopped goes on with the same words and --resume)
  python -m eval.probe.claim_extraction score --out DIR [--grades grades.jsonl]
  python -m eval.probe.claim_extraction json --result result.json --out DIR
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sqlite3
import sys
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from core.audit._llm_json import ModelUnavailable
from core.contracts import GoldClaim
from eval.bench.fair_steps import has_clause
from eval.probe.claim_recall import MATCH_AT, words
from eval.run_eval import load_jsonl

VERSION = "1.1.1"  # 1.0.1: one paragraph per page-split or unlabeled paragraph (para_key)
# 1.0.2 (Claude review of #298): names compared case-insensitively; "n't" negation flag fires;
# bars report missing bar cases; a document without gold is refused; unknown-price models and
# cut-off cases are refused.
# 1.0.3 (Grok review of #298): the spend cap stops a case instead of dropping its calls, and a
# case with any failed model call is set aside; a bar with a missing case fails every bar
# (B1-B6); score reads only the databases run.json lists, by sha256; grades match by claim type
# too; a fresh document's PDF must be on the FRESH_DOCS allowlist before any model is built.
# 1.0.4 (Grok round 2): a case with any model call stored as an error (an empty answer
# included) is cut off, matched on the outcome, not the wording; --cases takes only the eval's
# cases; a fresh PDF is hashed once and the same bytes are ingested.
# 1.0.5: the sealed re-measure set's six PDFs (d1-d6) are pinned in FRESH_DOCS, by hash only.
# 1.1.0: a fresh document is proposed as a cloud case, so the days job runs when it does in
# the app (it is off there: core/claims/days.py); run.json names each prompt by sha256;
# --links-from runs a second arm with links (core/claims/links.py, off in the app), for
# information only.
# 1.1.1: a run that lacks a fresh document it was asked for, or one the --extra-gold folder holds,
# passes no fresh bar and names it (it passed on the documents it had); run.json records what a run
# was asked for; a grade that is not true or false is refused (the text "no" counted as a yes).
# Signed for the second arm only, and kept here, not beside the app's prompts.
LINKS_PROMPT = "claim_links.md"
CASES = ("case01", "case03", "case04", "case05", "case06")
# case01's stored Opus outputs were read while the bars were set: development data, reported only.
BAR_CASES = ("case03", "case04", "case05", "case06")
BARS = {
    "B1_coverage_pooled": 0.95,
    "B1_coverage_per_case": 0.90,
    "B5_vague_share": 0.02,
    "B6_precision": 0.90,
}
# Fresh synthetic documents allowed to reach the cloud model (plan addition X4), pinned by the
# PDF's sha256, so a mistyped path can never send another file. A new document (the sealed
# re-measure set included) is added here, by hash only, before its run.
FRESH_DOCS: dict[str, str] = {
    "x4a": "92badadcf3f4981301d260b86fb5a00620db26e6a63c138b9eeba5ad2620c5b7",
    "x4b": "dcbe27cb19bb022d9255dea3f3623d1ec082391cf75ac9381574b1ba2efc4f2f",
    # the sealed re-measure set (remeasure-set-SEALED-unopened/<name>/document.pdf), hashed
    # without opening, 2026-12-20
    "d1": "4b966064a18837ac660fc23b9cedb446975feb531251ae960ddcc45aa254e4a7",
    "d2": "4250baba3e167a01b70106bc01cb98fcab63d065357ee0a98426daba621aa720",
    "d3": "4875052d128672b984e3710878f75b50421a438aae44c938715236f6524929fd",
    "d4": "4eb3ba99e84f35a6c033d7cf38d3136add18c17884121f723452fc42bb22f5da",
    "d5": "5196a75076f0d8fb26251e279a5ae2bbc7d153ce5a62edcdc73ad422a2ad95f0",
    "d6": "f9cf19d550c0d9ff56f5b836d4c2a7f0a0f772ec482b4ad04603778cdd56417f",
    # the next re-measure: four of sealed set 2 (drawn by seed) and sealed set 3, hashes as their
    # writers recorded them, 2026-12-24; no session that works on claims has opened them
    "n2": "34628c33efb2bd9031c4b1ba7deeb72dc0d60ae4c7d09951907ba84d75d734e0",
    "n4": "0de5e588a16023b7991d8931daa70167c13bc4eda7052da18b37dc492811d272",
    "n5": "09d5d9bcc4b3ddd4395e6b0d5a04857b96bc415170a4f7f82220a5ccc448cc99",
    "n7": "b2d5063e4df4b1ff7e19a59418773fac640f86398209ded37cb3faaf16a896a9",
    "p1": "7aa513709891c7d2e9eaac6a6822bf6b3ba03aa79f88c2b0235e07a851e9201f",
    "p2": "406b1eee4a1d04f05f4440baa730154548edb961f6bd7e407277681f69d96ffc",
    "p3": "311714d183d0a8f261c8c5caebaefb8f5dd53646bdc2beb5b3c50f547a154779",
    "p4": "15c338b997879994286b1a8a059323f265ab355e768ef19371b4247036d72d18",
}
# Types whose claims code checks alone may mark SUPPORTED (core/audit/rules.py _CODE_MAY_SUPPORT).
CODE_SUPPORT_TYPES = frozenset({"communication", "timing", "count"})
GRADE_FIELDS = ("stated", "checkable", "qualifiers_kept", "type_safe", "self_contained")

_QUOTE = re.compile(r"[\"“”]([^\"“”]+)[\"“”]")
_DIGITS = re.compile(r"\d+")
_IDENT = re.compile(r"@\w+(?:\.\w+)*|\b[\w.+-]+@[\w-]+(?:\.\w+)+|\b\w*_\w+\b")
_CAPS = re.compile(r"\b[A-Z][A-Z\-]*[A-Z]\b")  # possessive 's / ' stays outside the name
_MONTHS = frozenset(
    "january february march april may june july august september october november december".split()
)
ACRONYMS = frozenset(
    "SMS MMS GPS UTC EST EDT CST PST IMEI IMSI SIM PIN URL PDF USB DEA FBI HSI ATF NYPD LAPD CDR "
    "ISP VPN ICCID MSISDN DOB SSN USA CSLI".split()
)
HEDGES = (
    "about", "approximately", "approx", "around", "roughly", "nearly", "almost", "at least",
    "at most", "appears", "appear", "appeared", "apparently", "believed", "believe", "likely",
    "probably", "possibly", "may", "might", "in this context", "consistent with", "reportedly",
    "purportedly", "on or about",
)  # fmt: skip
NEGATIONS = ("no", "not", "never", "none", "nothing", "without", "n't", "neither", "nor")
MEANING_WORDS = (
    "refers to", "referred to", "referring to", "meant", "means", "meaning", "code for",
    "coded", "in this context", "narcotics", "drugs", "a reference to",
)  # fmt: skip
IDENTITY_WORDS = (
    "is the same person", "same person", "belongs to", "belonged to", "owned by", "used by",
    "using the account", "user of", "is the user", "was the user",
)  # fmt: skip
ROLE_WORDS = ("directed", "chose", "instructed", "ordered", "organized", "in charge", "supplier")
EVENT_WORDS = ("deleted", "met ", "seized", "sold", "delivered", "picked up", "dropped off")
_VAGUE = re.compile(
    r"\b(the|this|that|these|those|such)\s+(message|messages|text|texts|call|calls|exchange|"
    r"conversation|chat|post|email|reply|voicemail|photo|picture|image)\b",
    re.IGNORECASE,
)
_CLOCK = re.compile(r"\b\d{1,2}:\d{2}\b")


# ------------------------------------------------------------------------- text helpers


def norm(text: str) -> str:
    t = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return " ".join(t.casefold().split())


def quotes(text: str) -> set[str]:
    return {norm(q) for q in _QUOTE.findall(text) if q.strip()}


def anchors(text: str) -> dict[str, set[str]]:
    """What a faithful restatement must keep, as written."""
    lower = norm(text)
    return {
        "quotes": quotes(text),
        "numbers": set(_DIGITS.findall(text)),
        "months": {m for m in _MONTHS if re.search(rf"\b{m}\b", lower)} - {"may"},
        "identifiers": {norm(i) for i in _IDENT.findall(text)},
        "names": {n for n in _CAPS.findall(text) if len(n) >= 3 and n not in ACRONYMS},
    }


def _has(phrase: str, text: str) -> bool:
    if phrase == "n't":  # a contraction: didn't, can't, won't
        return re.search(r"\wn't(?![\w])", norm(text)) is not None
    return re.search(rf"(?<![\w']){re.escape(norm(phrase))}(?![\w])", norm(text)) is not None


# ------------------------------------------------------------------------- proposals


@dataclass(frozen=True)
class Proposal:
    case: str
    id: str
    para: str  # the paragraph's printed number (govdoc_paragraphs.label)
    text: str
    claim_type: str
    span: str | None  # the model's span, when its raw output is stored


@dataclass
class CaseDoc:
    case: str
    paragraphs: dict[str, str]  # printed number -> text
    proposals: list[Proposal]
    drops: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(self.paragraphs.values())


def _spans(conn: sqlite3.Connection) -> dict[tuple[str, str], str]:
    """(paragraph id, claim text) -> the span the model gave, from the stored raw outputs."""
    out: dict[tuple[str, str], str] = {}
    rows = conn.execute("SELECT subject_json, raw_output FROM model_calls ORDER BY seq").fetchall()
    for subject, raw in rows:
        try:
            pid = json.loads(subject)[0]
            items = json.loads(raw).get("claims", [])
        except (ValueError, TypeError, IndexError, AttributeError):
            continue
        for it in items:
            if isinstance(it, dict) and isinstance(it.get("text"), str):
                out.setdefault((pid, it["text"].strip()), str(it.get("span") or ""))
    return out


def para_key(label: str | None, para_no: int) -> str:
    """The printed number, or 'unlabeled-<position>' for a paragraph the ingester found no
    number for (each stays its own paragraph; 1.0.0 merged them all under 'None')."""
    return str(label) if label is not None else f"unlabeled-{para_no}"


def load_db(case: str, db: Path) -> CaseDoc:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        paras = conn.execute(
            "SELECT id, label, text, para_no FROM govdoc_paragraphs"
            " ORDER BY govdoc_id, para_no, page"
        ).fetchall()
        label = {pid: para_key(lab, no) for pid, lab, _, no in paras}
        spans = _spans(conn)
        rows = conn.execute(
            "SELECT id, paragraph_id, text, claim_type FROM claims ORDER BY id"
        ).fetchall()
        audit = conn.execute(
            "SELECT payload_json FROM audit_log WHERE action = 'claims.proposed'"
        ).fetchall()
    finally:
        conn.close()
    drops = []
    for (payload,) in audit:
        for d in json.loads(payload).get("drops", []):
            drops.append(f"{label.get(d['paragraph_id'], '?')}: {d['reason']}")
    props = [
        Proposal(case, cid, label[pid], text, ctype, spans.get((pid, text)) or None)
        for cid, pid, text, ctype in rows
    ]
    texts: dict[str, str] = {}
    for pid, _, text, _ in paras:  # a paragraph across a page break is one row per page
        texts[label[pid]] = texts[label[pid]] + "\n" + text if label[pid] in texts else text
    return CaseDoc(case, texts, props, drops)


def load_result_json(
    result: Path, paragraphs: dict[str, str], labels: dict[tuple[int, int], str]
) -> CaseDoc:
    """case01 proposals stored by eval/bench/cloud_steps.py (no spans). A claim id ends
    '<page>:<para_no>:<n>'; `labels` maps (page, para_no) of the same rendered affidavit to the
    paragraph's printed number."""
    c = json.loads(result.read_text(encoding="utf-8"))["claims"]
    found = [(r["proposal_id"], r["proposal_text"], r["proposal_type"]) for r in c["rows"]
             if r.get("proposal_id")]  # fmt: skip
    found += [(u["id"], u["text"], u["type"]) for u in c["unmatched_proposals"]]
    props: dict[str, Proposal] = {}
    for pid, text, ctype in found:
        page, para_no = (int(x) for x in pid.split(":")[-3:-1])
        props[pid] = Proposal("case01", pid, labels[(page, para_no)], text, ctype, None)
    return CaseDoc("case01", paragraphs, sorted(props.values(), key=lambda p: p.id),
                   list(c.get("drop_reasons", [])))  # fmt: skip


# ------------------------------------------------------------------------- B1 coverage


def counts_toward(gold_text: str, proposal_text: str) -> bool:
    pw = words(proposal_text)
    if not (has_clause(proposal_text) and pw):
        return False
    return len(pw & words(gold_text)) / len(pw) >= MATCH_AT


def coverage(gold: list[GoldClaim], doc: CaseDoc) -> list[dict[str, Any]]:
    """One row per gold claim: found, what anchors were lost, which proposals cover it."""
    rows = []
    for g in gold:
        mine = [
            p for p in doc.proposals if p.para == str(g.para_no) and counts_toward(g.text, p.text)
        ]
        ga = anchors(g.text)
        held = {k: set().union(*(anchors(p.text)[k] for p in mine)) if mine else set() for k in ga}
        texts = [norm(p.text) for p in mine]
        lost = {
            "quotes": sorted(q for q in ga["quotes"] if not any(q in t for t in texts)),
            **{k: sorted(ga[k] - held[k]) for k in ("numbers", "months", "identifiers")},
            # a name kept in ordinary capitals ("Petrov" for "PETROV") is kept
            "names": sorted(n for n in ga["names"] if not any(_has(n, t) for t in texts)),
        }
        lost = {k: v for k, v in lost.items() if v}
        gw = words(g.text)
        pooled = set().union(*(words(p.text) for p in mine)) if mine else set()
        share = len(gw & pooled) / len(gw) if gw else 0.0
        rows.append(
            {
                "case": doc.case,
                "claim_id": g.claim_id,
                "para": g.para_no,
                "gold_type": g.claim_type.value,
                "found": bool(mine) and not lost and share >= MATCH_AT,
                "word_share": round(share, 2),
                "lost_anchors": lost,
                "proposals": [p.id for p in mine],
                "types": sorted({p.claim_type for p in mine}),
            }
        )
    return rows


# ------------------------------------------------------------------------- code flags


def _sentence(paragraph: str, text: str) -> str:
    """The paragraph sentence sharing the most content words with `text` (span stand-in)."""
    sents = [s for s in re.split(r"(?<=[.;])\s+", paragraph) if s.strip()] or [paragraph]
    tw = words(text)
    return max(sents, key=lambda s: len(words(s) & tw))


def flags(p: Proposal, paragraph: str, document: str) -> list[str]:
    """Code flags for one proposal. grounding:* counts toward B2 directly; the rest point a
    grader at B3 (qualifier:*, negation:*), B4 (type:*) and B5 (vague)."""
    out: list[str] = []
    doc_n = norm(document)
    a = anchors(p.text)
    out += [f"grounding:quote:{q}" for q in sorted(a["quotes"]) if q not in doc_n]
    out += [f"grounding:number:{n}" for n in sorted(a["numbers"] - set(_DIGITS.findall(document)))]
    out += [f"grounding:id:{i}" for i in sorted(a["identifiers"]) if i not in doc_n]
    out += [f"grounding:name:{n}" for n in sorted(a["names"]) if not _has(n, document)]
    source = p.span or _sentence(paragraph, p.text)
    out += [f"qualifier:{h}" for h in HEDGES if _has(h, source) and not _has(h, p.text)]
    out += [f"negation:{n}" for n in NEGATIONS if _has(n, source) and not _has(n, p.text)]
    if p.claim_type in CODE_SUPPORT_TYPES:
        for kind, vocab in (("meaning", MEANING_WORDS), ("identity", IDENTITY_WORDS),
                            ("role", ROLE_WORDS), ("event", EVENT_WORDS)):  # fmt: skip
            hit = [w for w in vocab if _has(w.strip(), p.text)]
            if hit:
                out.append(f"type:{p.claim_type}-says-{kind}:{hit[0].strip()}")
    if _VAGUE.search(p.text) and not a["quotes"] and not _CLOCK.search(p.text):
        out.append("vague:" + _VAGUE.search(p.text).group(0).lower())  # type: ignore[union-attr]
    return out


# ------------------------------------------------------------------------- grades


def grade_key(case: str, para: str, text: str, claim_type: str) -> str:
    """A grade belongs to one proposal: same case, paragraph, text and claim type. Type safety
    (B4) is graded for the type shown, so a grade never carries over to another type."""
    return f"{case}|{para}|{claim_type}|{norm(text)}"


def load_grades(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None or not path.exists():
        return {}
    out = {}
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            g = json.loads(line)
            if not g.get("claim_type"):
                raise SystemExit(f"{path}:{n}: a grade needs the claim_type it was graded for "
                                 "(the grading sheet's claim_type column)")  # fmt: skip
            unclear = [f for f in GRADE_FIELDS if not isinstance(g.get(f), bool)]
            if unclear:
                raise SystemExit(f"{path}:{n}: {', '.join(unclear)}: give true or false")
            out[grade_key(g["case"], str(g["para"]), g["text"], g["claim_type"])] = g
    return out


def write_sheet(docs: list[CaseDoc], path: Path) -> None:
    """The grading sheet: every proposal with its paragraph and the code flags, no gold."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["case", "para", "proposal_id", "claim_type", "text", "span", "flags",
                    "paragraph", *GRADE_FIELDS, "note"])  # fmt: skip
        for d in docs:
            for p in d.proposals:
                fl = flags(p, d.paragraphs[p.para], d.text)
                blank = [""] * (len(GRADE_FIELDS) + 1)
                w.writerow([d.case, p.para, p.id, p.claim_type, p.text, p.span or "",
                            "; ".join(fl), d.paragraphs[p.para], *blank])  # fmt: skip


# ------------------------------------------------------------------------- summary


def gold_path(case: str, extra_gold: Path | None) -> Path:
    """eval/gold for the eval's own cases; `extra_gold`/<name>/gold.jsonl for fresh documents
    (written outside the repo by a session that never saw it, plan addition X4)."""
    if case in CASES or extra_gold is None:
        return Path("eval/gold") / case / "gold.jsonl"
    return extra_gold / case / "gold.jsonl"


def fresh_expected(extra_gold: Path | None, *named: str) -> tuple[str, ...]:
    """The fresh documents a score must hold: those the run was asked for or scored, and every one
    the gold folder holds, so a run that stopped or left one out never reads as the whole."""
    held = extra_gold.glob("*/gold.jsonl") if extra_gold is not None else ()
    return tuple(sorted({*named, *(g.parent.name for g in held)} - set(CASES)))


def score(
    docs: list[CaseDoc],
    grades: dict[str, dict[str, Any]],
    extra_gold: Path | None = None,
    asked: Iterable[str] = (),
) -> dict[str, Any]:
    """`asked`: the cases and documents run.json says the run was given, scored or not."""
    per_case: dict[str, Any] = {}
    rows_all: list[dict[str, Any]] = []
    props_all: list[dict[str, Any]] = []
    for d in docs:
        path = gold_path(d.case, extra_gold)
        if not path.exists():
            raise SystemExit(f"{d.case}: no gold at {path} (a fresh document needs --extra-gold)")
        gold = load_jsonl(path, GoldClaim)
        rows = coverage(gold, d)
        rows_all += rows
        for p in d.proposals:
            fl = flags(p, d.paragraphs[p.para], d.text)
            g = grades.get(grade_key(d.case, p.para, p.text, p.claim_type))
            props_all.append({**asdict(p), "flags": fl, "grade": g})
        found = sum(r["found"] for r in rows)
        per_case[d.case] = {
            "gold": len(gold),
            "found": found,
            "coverage": round(found / len(gold), 3) if gold else None,
            "proposed": len(d.proposals),
            "dropped": len(d.drops),
            "type_agrees": sum(r["found"] and r["gold_type"] in r["types"] for r in rows),
        }

    def bar_rows(cases: tuple[str, ...]) -> dict[str, Any]:
        rs = [r for r in rows_all if r["case"] in cases]
        ps = [p for p in props_all if p["case"] in cases]
        graded = [p for p in ps if p["grade"]]
        missing = [c for c in cases if c not in per_case]
        # every bar is judged on all of its cases: with one missing, no bar can pass
        res: dict[str, Any] = {"cases": [c for c in cases if c in per_case],
                               "missing_cases": missing}  # fmt: skip
        if missing and cases:
            res["not_passing_because"] = f"case(s) not scored: {', '.join(missing)}"
        if not rs:
            return res
        cov = sum(r["found"] for r in rs) / len(rs)
        worst = min(per_case[c]["coverage"] or 0.0 for c in res["cases"])
        res["B1"] = {
            "coverage": round(cov, 3),
            "worst_case": worst,
            "missing_cases": missing,  # a bar needs every one of its cases scored
            "pass": not missing
            and cov >= BARS["B1_coverage_pooled"]
            and worst >= BARS["B1_coverage_per_case"],
            "missed": [f"{r['case']}:{r['claim_id']}" for r in rs if not r["found"]],
        }
        grounding = [p["id"] for p in ps if any(f.startswith("grounding:") for f in p["flags"])]
        res["B2"] = {"misses": grounding, "pass": not missing and not grounding}
        res["flags"] = {
            k: sum(any(f.startswith(k) for f in p["flags"]) for p in ps)
            for k in ("qualifier:", "negation:", "type:", "vague:")
        }
        res["graded"] = f"{len(graded)}/{len(ps)}"
        if graded and len(graded) == len(ps):

            def bad(field_: str) -> list[str]:
                return [p["id"] for p in graded if not p["grade"][field_]]

            vague = bad("self_contained")
            prec_ok = [p for p in graded if p["grade"]["stated"] and p["grade"]["checkable"]]
            whole = not missing
            res["B3"] = {"misses": bad("qualifiers_kept"),
                         "pass": whole and not bad("qualifiers_kept")}  # fmt: skip
            res["B4"] = {"misses": bad("type_safe"), "pass": whole and not bad("type_safe")}
            res["B5"] = {
                "share": round(len(vague) / len(ps), 3),
                "misses": vague,
                "pass": whole and len(vague) / len(ps) <= BARS["B5_vague_share"],
            }
            res["B6"] = {
                "precision": round(len(prec_ok) / len(ps), 3),
                "invented": bad("stated"),
                "pass": whole
                and len(prec_ok) / len(ps) >= BARS["B6_precision"]
                and not bad("stated"),
            }
        return res

    return {
        "version": VERSION,
        "per_case": per_case,
        "bars": bar_rows(BAR_CASES),
        "development": bar_rows(("case01",)),
        "fresh": bar_rows(fresh_expected(extra_gold, *per_case, *asked)),
        "coverage_rows": rows_all,
        "proposals": props_all,
    }


def markdown(res: dict[str, Any], title: str) -> str:
    out = [f"# {title}", "", f"Scorer {res['version']}. Bars judged on {', '.join(BAR_CASES)}.", ""]
    out += [
        "| case | coverage | found/gold | proposed | dropped | type agrees |",
        "|---|---|---|---|---|---|",
    ]
    for c, v in res["per_case"].items():
        cov = "n/a" if v["coverage"] is None else f"{v['coverage']:.0%}"
        out.append(f"| {c} | {cov} | {v['found']}/{v['gold']} | {v['proposed']} "
                   f"| {v['dropped']} | {v['type_agrees']}/{v['found']} |")  # fmt: skip
    heads = {
        "bars": "Bars",
        "development": "case01 (development, no bar)",
        "fresh": "Fresh documents (X4, bars apply as in the plan addition)",
    }
    for name, head in heads.items():
        b = res.get(name, {})
        if "B1" not in b:
            if b.get("missing_cases"):
                out += ["", f"## {head}", "", f"- not scored: {b['not_passing_because']}"]
            continue
        out += ["", f"## {head}", ""]
        if b.get("missing_cases"):
            out.append(f"- NO BAR CAN PASS: {b['not_passing_because']}")
        for k in ("B1", "B2", "B3", "B4", "B5", "B6"):
            if k in b:
                v = {x: y for x, y in b[k].items() if x != "pass"}
                out.append(f"- {k}: {'PASS' if b[k]['pass'] else 'FAIL'} {json.dumps(v)}")
        out.append(f"- code flags: {json.dumps(b['flags'])}; graded {b['graded']}")
    out += ["", "## Gold claims not found", ""]
    for r in res["coverage_rows"]:
        if not r["found"]:
            out.append(f"- {r['case']} {r['claim_id']} (para {r['para']}): word share "
                       f"{r['word_share']}, lost {json.dumps(r['lost_anchors'])}, "
                       f"proposals {len(r['proposals'])}")  # fmt: skip
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------------- run


class SpendCapReached(ModelUnavailable):
    """The spend cap stops the case. A ModelUnavailable, so core/audit/_llm_json.call_model
    re-raises it instead of dropping the call as one bad output (which would score a cut-off
    case as if the model had proposed nothing)."""


class PerJob:
    """The product's cloud model for each job: a call that reads the whole document may take as
    long as the app allows it (core/claims/days.py), a paragraph's call the usual limit."""

    def __init__(self, cc: Any) -> None:
        from core.claims.days import TIMEOUT_SECONDS
        from core.llm import cloud

        self._usual = cloud.ClaudeModel(cc)
        self._long = cloud.ClaudeModel(cc, timeout=TIMEOUT_SECONDS)
        self.name, self.sha256, self.params, self.where = (
            self._usual.name, self._usual.sha256, self._usual.params, self._usual.where
        )  # fmt: skip

    def for_job(self, schema: Any) -> Any:
        from core.claims.extract import CLAIMS_SCHEMA

        return self._usual if schema == CLAIMS_SCHEMA else self._long

    def prepare(self) -> None:
        """Both clients, or CloudError before anything is sent or counted."""
        self._usual.prepare()
        self._long.prepare()

    def request(self, prompt: str, schema: Any) -> Any:
        return self.for_job(schema).request(prompt, schema)

    def generate_json(self, prompt: str, schema: Any, params: Any = None) -> Any:
        return self.for_job(schema).generate_json(prompt, schema, params)


def _surely_free(e: BaseException) -> bool:
    """Whether a failed send can have cost nothing: it never reached the API, or the API refused
    it before any model ran (a bad key, no credit, too large, too many requests, overloaded)."""
    from eval.validation.hickman_run import _never_sent

    status = getattr(e.__cause__, "status_code", None)
    if isinstance(status, int):
        return status == 529 or (400 <= status < 500 and status != 408)
    return _never_sent(e)


class Capped:
    """A metered cloud model that sends nothing once the spend could pass the cap.

    Every send counts, so each of the up to three sends of one call (SentLog) comes through here.
    Before a send, the most it can cost must still fit. After it, the tokens the API reported
    count; a send that reported none (a timeout, a dropped connection) may have been charged all
    the same, so it counts at that most and is never given back. `ledger` is a file that holds the
    spend, written before each send with that send at its most: a run killed part way leaves at
    least what it was charged."""

    def __init__(
        self, model: Any, max_usd: float, ledger: Path | None = None, spent_before: float = 0.0
    ) -> None:
        from eval.bench.claude_bench import PRICES_PER_MTOK

        if model.name not in PRICES_PER_MTOK:  # unpriced tokens cost $0, so no cap would hold
            raise SystemExit(f"no price for {model.name!r}; add it to PRICES_PER_MTOK first")
        self._m, self.max_usd, self._ledger = model, max_usd, ledger
        self._price = PRICES_PER_MTOK[model.name]
        # what the meter below does not count: sends with no usable answer, and what a stopped run
        # that this one goes on with had spent
        self.unmetered_usd = spent_before
        self.unreported = 0  # how many of them reported no tokens and count at their most
        self.name, self.sha256, self.params, self.where = (
            model.name, model.sha256, model.params, model.where
        )  # fmt: skip
        self._save(spent_before)

    def _cost(self, tokens_in: int, tokens_out: int) -> float:
        return (tokens_in * self._price[0] + tokens_out * self._price[1]) / 1_000_000

    def _most(self, prompt: str, schema: Any) -> float:
        """The most one send can cost: a token for every byte of the request, a margin for what
        the API adds around it, and the longest answer."""
        from core.llm.cloud import CloudParams
        from eval.validation.hickman_run import FRAMING_TOKENS

        body = json.dumps(self._m.request(prompt, schema)).encode("utf-8")
        longest = getattr(self.params, "max_tokens", None) or CloudParams.max_tokens
        return self._cost(len(body) + FRAMING_TOKENS, longest)

    def spent(self) -> float:
        """Never less than was spent: the meter rounds to a cent."""
        metered = self._m.usage()
        return self.unmetered_usd + (metered["cost_usd"] + 0.005 if metered["calls"] else 0.0)

    def _save(self, usd: float) -> None:
        if self._ledger is not None:
            new = self._ledger.with_name(self._ledger.name + ".new")
            new.write_text(f"{usd:.6f}", encoding="utf-8")
            new.replace(self._ledger)

    def generate_json(self, prompt: str, schema: Any, params: Any = None) -> Any:
        spent, most = self.spent(), self._most(prompt, schema)
        if spent + most > self.max_usd:
            raise SpendCapReached(
                f"spend cap: ${spent:.2f} of ${self.max_usd:.2f} used, and the next send could "
                f"cost ${most:.2f}"
            )
        self._save(spent + most)
        try:
            out = self._m.generate_json(prompt, schema, params)
        except BaseException as e:
            told = self._told(getattr(e, "response", None))  # an answer Mabillon refused
            if any(told):
                self.unmetered_usd += self._cost(*told)
            elif not _surely_free(e):
                self._count_at_most(most)
            self._save(self.spent())
            raise
        if not any(self._told(out)):
            self._count_at_most(most)
        self._save(self.spent())
        return out

    @staticmethod
    def _told(answer: Any) -> tuple[int, int]:
        """The tokens the API reported for an answer: in, out."""
        return (
            int(getattr(answer, "prompt_tokens", 0) or 0),
            int(getattr(answer, "completion_tokens", 0) or 0),
        )

    def _count_at_most(self, most: float) -> None:
        self.unmetered_usd += most
        self.unreported += 1

    def request(self, prompt: str, schema: Any) -> Any:
        return self._m.request(prompt, schema)

    def usage(self) -> dict[str, Any]:
        """The meter's counts, with what failed sends cost or can have cost in cost_usd."""
        u = self._m.usage()
        return {
            **u,
            "cost_usd": round(u["cost_usd"] + self.unmetered_usd, 2),
            "sends_counted_at_most": self.unreported,
        }


def _set_aside(db: Path) -> None:
    """A case cut off by the spend cap or a model error is renamed out of score's sight, so it is
    never scored as if the model had proposed nothing. Its paid answers stay there for `--resume`,
    so a second one takes another name."""
    if db.exists():
        aside, n = db.with_name(db.name + ".aborted"), 1
        while aside.exists():
            n += 1
            aside = db.with_name(f"{db.name}.aborted{n}")
        db.replace(aside)
        print(f"{db.stem}: stopped part way; set aside as {aside.name}", file=sys.stderr)


class CaseCutOff(RuntimeError):
    """A model call failed inside a case: its database is set aside and the run stops."""


FAILED_CALL = "model call failed:"


def errored_calls(db: Path) -> list[str]:
    """Reasons of the case's model calls stored with outcome 'error': every BadModelOutput of
    kind "error" (a raised model error, an empty answer), whatever its wording. A database that
    cannot be read counts as one failure, so the check fails closed."""
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            rows = conn.execute(
                "SELECT COALESCE(error, '') FROM model_calls WHERE outcome = 'error' ORDER BY seq"
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error as e:
        return [f"database not readable: {e}"]
    return [r for (r,) in rows]


def _stop_on_failed_calls(db: Path, reasons: list[str]) -> None:
    """A failed call is stored as a drop, which would read as 'the model proposed nothing for
    that paragraph'. Any call stored with outcome 'error' (matched on the error kind, not its
    wording), or any drop reading "model call failed:", sets the case aside and stops the run,
    so it is never recorded in run.json or scored."""
    # a bare reason (propose_pdf) or "<paragraph id>: <reason>" (claim_recall.recall_for)
    failed = errored_calls(db)
    failed += [r for r in reasons if r.startswith(FAILED_CALL) or f": {FAILED_CALL}" in r]
    if failed:
        _set_aside(db)
        raise CaseCutOff(f"{db.stem}: {len(failed)} failed model call(s), e.g. {failed[0]}")


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def record(out: Path, header: dict[str, Any], name: str, entry: dict[str, Any]) -> None:
    """Add a finished case to run.json (rewritten after each case, so a run stopped later still
    lists what finished). score reads only the databases listed here, by sha256."""
    path = out / "run.json"
    res = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    res.update(header)
    db = out / f"{name}.db"
    res.setdefault("cases", {})[name] = {**entry, "db": db.name, "sha256": sha256_of(db)}
    path.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")


def asked_for(out: Path, header: dict[str, Any], names: list[str]) -> None:
    """Name in run.json, before any call, every case and document the run is given (a resumed
    run's first ones kept), so a score knows what a stopped run lacks."""
    path = out / "run.json"
    res = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    header["asked"] = sorted({*res.get("asked", ()), *res.get("cases", ()), *names})
    path.write_text(json.dumps({**res, **header}, indent=2) + "\n", encoding="utf-8")


def run(
    cases: list[str],
    model: Any,
    out: Path,
    header: dict[str, Any] | None = None,
    resume: bool = False,
) -> dict[str, Any]:
    from eval.probe.claim_recall import recall_for

    res: dict[str, Any] = {}
    for case in cases:
        if case.startswith("case02"):
            raise SystemExit("case02 is the hidden held-out case")
        before = model.usage()
        its = _paid_before(model, out, case) if resume else model
        try:
            r = recall_for(its, case, out)
        except BaseException:
            _set_aside(out / f"{case}.db")
            raise
        _stop_on_failed_calls(out / f"{case}.db", r["drop_reasons"])
        after = model.usage()
        res[case] = {
            "one_to_one_recall": r["recall"],
            "proposed": r["proposed"],
            "dropped": r["dropped"],
            "days": r["days"],
            "usage": {k: round(after[k] - before[k], 2) for k in after},
            **({"reused_answers": its.reused} if resume else {}),
        }
        record(out, header or {}, case, res[case])
        print(f"{case}: {r['proposed']} proposed, ${after['cost_usd']:.2f} so far", file=sys.stderr,
              flush=True)  # fmt: skip
    return res


def check_fresh_doc(name: str, pdf: Path) -> bytes:
    """A fresh document's PDF may reach the cloud model only when its sha256 is pinned under
    the same name in FRESH_DOCS. Checked for every --doc before any model is built. Returns the
    bytes it hashed: those bytes, not the path, are what propose_pdf ingests, so the file can
    not be swapped between the check and the read."""
    if name in CASES or name.startswith("case02"):
        raise SystemExit(f"--doc {name}: an eval case's name; give the PDF its own")
    if not pdf.is_file():
        raise SystemExit(f"--doc {name}: no file at {pdf}")
    pinned = FRESH_DOCS.get(name)
    data = pdf.read_bytes()
    if pinned is None or hashlib.sha256(data).hexdigest() != pinned:
        raise SystemExit(
            f"--doc {name}: not an allowed fresh document; only PDFs pinned by sha256 in "
            "eval/probe/claim_extraction.py FRESH_DOCS may go to a cloud model"
        )
    return data


class Reused:
    """The model of a second arm: a prompt the first arm sent for this document gets the first
    arm's stored answer, at no cost, so the arms differ only where links change a prompt. For a
    run that goes on after a stop (`_paid_before`) the first is what it had stored, an answer that
    could not be used among them: asked again, it would be a second try the other documents
    do not get."""

    def __init__(self, model: Any, *first: Path, unusable: bool = False) -> None:
        self._m, self.reused = model, 0
        self._answers: dict[str, str] = {}
        self.name, self.sha256, self.params, self.where = (
            model.name, model.sha256, model.params, model.where
        )  # fmt: skip
        for db in first:
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                for prompt, raw, sha256, params in conn.execute(
                    "SELECT c.prompt, c.raw_output, r.model_sha256, r.params_json"
                    " FROM model_calls c JOIN model_runs r ON r.id = c.model_run_id"
                    " WHERE c.outcome IN ('ok', ?)",
                    ("invalid_output" if unusable else "ok",),
                ):
                    effort = json.loads(params).get("effort")
                    if unusable and (sha256, effort) != (
                        model.sha256,
                        getattr(model.params, "effort", None),
                    ):
                        raise SystemExit(f"{db}: answers of another model or effort")
                    self._answers.setdefault(prompt, raw)
            finally:
                conn.close()

    def request(self, prompt: str, schema: Any) -> Any:
        return self._m.request(prompt, schema)

    def generate_json(self, prompt: str, schema: Any, params: Any = None) -> Any:
        from core.llm.runtime import ModelOutput, parse_json_output

        if prompt in self._answers:
            self.reused += 1
            raw = self._answers[prompt]
            return ModelOutput(raw, *parse_json_output(raw, schema))
        return self._m.generate_json(prompt, schema, params)

    def usage(self) -> dict[str, Any]:
        return self._m.usage()


def _paid_before(model: Any, out: Path, name: str) -> Reused:
    """The model, with the answers a stopped run had paid for this case or document."""
    _set_aside(out / f"{name}.db")  # left by a run that was killed
    return Reused(model, *sorted(out.glob(f"{name}.db.aborted*")), unusable=True)


def _alone(spend: Path) -> Any:
    """Holds the run's --spend for as long as the returned file is open, also past a crash: two runs
    counting in one file would each have the whole cap."""
    held = spend.with_name(spend.name + ".lock").open("w")
    try:
        import fcntl
    except ImportError:  # Windows, where no paid run is done
        return held
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        held.close()
        raise SystemExit(f"{spend}: another run is still going on with it") from None
    return held


def _spent_before(out: Path, spend: Path | None, header: dict[str, Any]) -> float:
    """What the stopped run in `out` had spent, by its --spend file. Refused when it ran with
    another model or other prompts."""
    if spend is None or not spend.is_file():
        raise SystemExit("--resume: give the --spend FILE of the run that stopped")
    path = out / "run.json"
    was = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for k in ("model", "effort", "prompts", "links_from"):
        if was and was.get(k) != header.get(k):
            raise SystemExit(f"--resume: {out} ran with another {k}")
    return float(spend.read_text(encoding="utf-8"))


def prompts(links: str | None = None) -> dict[str, str | None]:
    """The sha256 of each prompt text a run sends, None for one that is not there."""
    from core.audit._llm_json import PROMPTS_DIR, load_prompt
    from core.claims import days, extract

    out: dict[str, str | None] = {}
    for name in (extract.PROMPT_FILE, days.PROMPT_FILE):
        there = (PROMPTS_DIR / name).is_file()
        out[name] = hashlib.sha256(load_prompt(name).encode()).hexdigest() if there else None
    out[LINKS_PROMPT] = hashlib.sha256(links.encode()).hexdigest() if links else None
    return out


def propose_pdf(
    model: Any, name: str, data: bytes, out: Path, links_prompt: str | None = None
) -> dict[str, Any]:
    """Claim proposal on a fresh document's PDF (the bytes check_fresh_doc hashed, written to
    the run folder as <name>.pdf), ingested as the product ingests one and proposed as in a cloud
    case; with `links_prompt`, also with links, which the app never runs."""
    from core.claims import extract, links
    from core.claims.propose import load_paragraphs, propose_claims
    from core.contracts import DocKind
    from core.db import apply_schema, connect
    from core.ingest.govdoc import PdfGovDocIngester
    from eval import run_pipeline as rp
    from eval.probe.claim_recall import days_job

    pdf = out / f"{name}.pdf"
    pdf.write_bytes(data)
    db = out / f"{name}.db"
    db.unlink(missing_ok=True)
    conn = connect(db)
    try:
        apply_schema(conn)
        PdfGovDocIngester(DocKind.AFFIDAVIT, clock=rp._clock).ingest(pdf, conn)
        before = model.usage()
        extractor = extract.create(conn, cloud_model=model)
        if links_prompt is not None:
            if not extractor.takes_place:
                raise SystemExit("the signed claims prompt has no slot for a linked sentence")
            extractor.link_finder = links.create(conn, links_prompt, cloud_model=model)
        result = propose_claims(conn, extractor, load_paragraphs(conn), clock=rp._clock)
        after = model.usage()
    except BaseException:
        conn.close()
        _set_aside(db)
        raise
    finally:
        conn.close()
    _stop_on_failed_calls(db, [d.reason for d in result.drops])
    return {
        "proposed": len(result.claims),
        "dropped": len(result.drops),
        "days": days_job(extractor),
        "usage": {k: round(after[k] - before[k], 2) for k in after},
    }


def listed_dbs(out: Path) -> list[str]:
    """The case names run.json lists, each database checked against its recorded sha256. A
    database in the folder that run.json does not list (a leftover, a copy, another run's file)
    is refused, so a score can only be of the run it names."""
    path = out / "run.json"
    if not path.exists():
        raise SystemExit(f"{out}: no run.json; score reads only databases a run recorded")
    run_ = json.loads(path.read_text(encoding="utf-8"))
    if not run_.get("model"):
        raise SystemExit(f"{path}: records no model")
    listed = run_.get("cases", {})
    for name, entry in listed.items():
        if name.startswith("case02"):
            raise SystemExit(f"{path}: lists {name}, the hidden held-out case")
        db = out / str(entry.get("db", ""))
        if db.name != f"{name}.db" or not db.is_file():
            raise SystemExit(f"{path}: {name}: no database {db.name or '(none)'}")
        if entry.get("sha256") != sha256_of(db):
            raise SystemExit(f"{path}: {name}: {db.name} does not match its recorded sha256")
    stray = sorted(
        p.name for p in out.glob("*.db") if not p.stem.endswith("-doc") and p.stem not in listed
    )
    if stray:
        raise SystemExit(f"{out}: {', '.join(stray)} not listed in run.json; refused")
    return sorted(listed)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--cases", default=",".join(CASES))
    r.add_argument("--max-usd", type=float, required=True)
    r.add_argument("--spend", type=Path, default=None, metavar="FILE",
                   help="keep the spend here in dollars, never less than was charged")  # fmt: skip
    r.add_argument("--doc", action="append", default=[], help="NAME=PDF, a fresh document")
    r.add_argument(
        "--links-from",
        type=Path,
        default=None,
        metavar="RUN",
        help="second arm, with links: the first arm's --out, whose answers are reused",
    )
    r.add_argument(
        "--resume",
        action="store_true",
        help="go on with the run in --out that stopped: its cases stay, its paid answers are"
        " reused, and --max-usd holds for both together (needed as soon as a run has started, even"
        " one that stopped before its first case)",
    )
    r.add_argument("--model", default=None)
    r.add_argument("--effort", default=None)
    s = sub.add_parser("score")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--grades", type=Path, default=None)
    s.add_argument("--extra-gold", type=Path, default=None,
                   help="fresh documents' gold; a run lacking one fails")  # fmt: skip
    j = sub.add_parser("json")
    j.add_argument("--result", type=Path, required=True)
    j.add_argument("--out", type=Path, required=True)
    j.add_argument("--grades", type=Path, default=None)
    args = ap.parse_args(argv)

    if args.cmd == "run":
        from core.llm import cloud
        from eval.bench.cloud_steps import Metered

        docs_in: list[tuple[str, bytes]] = []
        for spec in args.doc:  # before any model is built, so a refused PDF costs nothing
            if "=" not in spec:
                raise SystemExit(f"--doc {spec}: give NAME=PDF")
            name, pdf = spec.split("=", 1)
            docs_in.append((name, check_fresh_doc(name, Path(pdf))))
        cases = [c for c in args.cases.split(",") if c]
        if any(c.startswith("case02") for c in cases):
            raise SystemExit("case02 is the hidden held-out case")
        unknown = [c for c in cases if c not in CASES]
        if unknown:
            raise SystemExit(f"--cases {','.join(unknown)}: only {', '.join(CASES)}")
        links_prompt = None
        if args.links_from is not None:
            from core.audit._llm_json import load_prompt

            if cases or set(listed_dbs(args.links_from)) != {n for n, _ in docs_in}:
                raise SystemExit(f"--links-from {args.links_from}: give --cases '' and its --doc's")
            links_prompt = load_prompt(LINKS_PROMPT, Path(__file__).parent)
        if (args.out / "run.json").exists() and not args.resume:
            raise SystemExit(f"{args.out}: already holds a run; give an empty --out")
        if args.spend is not None and args.spend.exists() and not args.resume:
            raise SystemExit(f"{args.spend}: already holds a run's spend; give a new --spend")
        cfg = cloud.load_config()
        cc = cloud.CloudConfig(api_key=cfg.api_key, model=args.model or cloud.DEFAULT_MODEL,
                               effort=args.effort or cloud.DEFAULT_EFFORT)  # fmt: skip
        api = PerJob(cc)
        api.prepare()
        args.out.mkdir(parents=True, exist_ok=True)
        header = {"model": cc.model, "effort": cc.effort, "scorer_version": VERSION,
                  "max_usd": args.max_usd, "prompts": prompts(links_prompt)}  # fmt: skip
        if args.links_from is not None:
            header["links_from"] = str(args.links_from)
        held = _alone(args.spend) if args.spend is not None else None
        spent, done = 0.0, set()
        if args.resume:
            spent = _spent_before(args.out, args.spend, header)
            if (args.out / "run.json").exists():
                done = set(json.loads((args.out / "run.json").read_text("utf-8")).get("cases", {}))
        asked_for(args.out, header, [*cases, *(n for n, _ in docs_in)])
        model = Capped(Metered(api), args.max_usd, args.spend, spent)
        try:
            run([c for c in cases if c not in done], model, args.out, header, args.resume)
            for name, data in docs_in:
                if name in done:
                    continue
                its = _paid_before(model, args.out, name) if args.resume else model
                before = [its] if args.resume else []
                if links_prompt:
                    its = Reused(its, args.links_from / f"{name}.db")
                    before.append(its)
                entry = propose_pdf(its, name, data, args.out, links_prompt)
                if before:
                    entry["reused_answers"] = sum(x.reused for x in before)
                record(args.out, header, name, {**entry, "pdf_sha256": FRESH_DOCS[name]})
        finally:
            usage = model.usage()
            if args.resume:  # the cost is the whole run's, the counts only this part's
                usage["counts_since"] = "the last --resume"
            if held is not None:
                held.close()
            print(json.dumps(usage), file=sys.stderr)
        path = args.out / "run.json"
        res = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        res["usage_total"] = usage
        path.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
        return 0

    asked: list[str] = []
    if args.cmd == "score":
        names = listed_dbs(args.out)
        asked = json.loads((args.out / "run.json").read_text(encoding="utf-8")).get("asked", [])
        docs = [load_db(c, args.out / f"{c}.db") for c in names]
        title = f"Claim extraction, {args.out.name}"
    else:
        from core.claims.propose import load_paragraphs
        from eval.probe.claim_recall import build_doc

        conn = build_doc("case01", args.out / "case01-doc.db")
        try:
            paras = load_paragraphs(conn)
        finally:
            conn.close()
        texts: dict[str, str] = {}
        for p in paras:
            k = para_key(p.label, p.para_no)
            texts[k] = texts[k] + "\n" + p.text if k in texts else p.text
        keys = {(p.page, p.para_no): para_key(p.label, p.para_no) for p in paras}
        docs = [load_result_json(args.result, texts, keys)]
        title = f"Claim extraction, {args.result.parent.name} (stored case01 outputs)"
    res = score(docs, load_grades(args.grades), getattr(args, "extra_gold", None), asked)
    write_sheet(docs, args.out / "grading_sheet.csv")
    (args.out / "score.json").write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n",
                                         encoding="utf-8")  # fmt: skip
    md = markdown(res, title)
    (args.out / "score.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
