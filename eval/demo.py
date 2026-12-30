"""The demo case: synthetic case01, audited and mostly reviewed, ready in seconds.

A real audit of case01 on a laptop takes hours, so a demo cannot wait for one. `mabillon demo`
builds this case instead, through the product's own code (case folder, read-only imports with
SHA-256, claims, owner stipulations, the audit with its real assumptions, retrieval, checks,
quote check and verdict rules, the expert actions and the hash-chained log). Two things are
scripted from the answer Arsh signed in eval/gold/case01/gold.jsonl, and the screen and the
report say so on every page:

- The evidence labels. ScriptedLabeler labels a claim's signed key evidence the way the gold
  verdict points (supports for supported and unproven claims, contradicts for contradicted
  ones) and every other retrieved record irrelevant. No model runs. On a real case the local
  model labels the evidence.
- The expert's review. The scripted expert accepts key evidence in the gold direction and
  dismisses the rest, giving the answer key's rationale as the reason, on every claim except
  LEFT_OPEN. Those wait for the person giving the demo (docs/demo.md says what to do on each).
- The challenge step's labels (CHALLENGE_DOUBT). The step itself is real and on, as in the
  product. C16's two counter-records in the signed key are labelled complicates on C16's
  authorship assumption, so the step stores the one its search finds and marks it, and both wait
  for the person giving the demo.
- The model's answers on the agent's demo claims (eval/demo_agent_claims.jsonl, D02 and D03).
  The product's own filler and testability step run on them, with their signed prompts, and
  only the answers are scripted: a first answer that code refuses for a reason validation run 2
  saw, then the agent's answer, which code's checks pass. The step runs on these two claims only
  (`_DemoAgent`). D02's proposal was accepted by a scripted examiner when the demo was built
  (AGENT_EXAMINER), so it shows what an accepted proposal does; D03's waits on its claim page for
  the person giving the demo.
- The examiner's answer to the phone-zone question (core/audit/zone_hold.py). Before the audit
  ZONE_EXAMINER answers "Yes, it kept this zone" for both phones, as case01 was written, so
  results read in the zone each file states stand. The Case screen shows the answer and who gave
  it; the person giving the demo can change it there and run the audit again.

Two additions that are not in the answer key, both in the scripted build only (a saved snapshot
is restored as it was audited, without them):

- The demo claims in eval/demo_claims.jsonl. D01 is an absence claim read from paragraph 11 ("no
  WhatsApp messages March 20 to 23"). Nothing contradicts it, but Item 1 is a curated report,
  which cannot show that something is absent, so the absence check is inconclusive and the rules
  leave the claim unproven. It shows Mabillon declining to call silence an absence.
- `--paired` (build_scripted(paired=True)) also imports a UFDR of Item 1 that holds records the
  curated report left out (eval/synthetic/paired.py), so the Selection tab shows the paired
  selection audit: what the curated report holds against the larger source of the same phone.

Everything is synthetic. The demo lives in its own cases folder (~/Mabillon/demo/cases), so a
screen share never shows another case. `--from-case` saves a finished synthetic case01 audit (for
example a real local-model run) as the demo instead; reset then restores that copy.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import stat
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from core import encryption, paths, pipeline
from core.audit import challenge, zone_hold
from core.audit.invariants import record_text
from core.casework import cases
from core.contracts import (
    Assumption,
    ClaimType,
    EvidenceCandidate,
    EvidenceStatus,
    ExcerptSplit,
    GoldClaim,
    ModelRun,
    Stance,
    StanceLabel,
)
from core.db import connect
from core.restore.store import add_exhibit
from core.review import actions
from core.review.redecide import redecide

EVAL_DIR = Path(__file__).resolve().parent
GOLD = EVAL_DIR / "gold" / "case01" / "gold.jsonl"
SHEET = EVAL_DIR / "gold" / "case01" / "assumptions.jsonl"
DEMO_CLAIMS = EVAL_DIR / "demo_claims.jsonl"  # demo-only claims, not signed gold
DEMO_AGENT_CLAIMS = EVAL_DIR / "demo_agent_claims.jsonl"  # the agent's demo claims, not gold
CASE_META = EVAL_DIR / "synthetic" / "case01" / "case.json"

DEMO_ROOT_ENV = "MABILLON_DEMO"
DEMO_FOLDER = "demo-case01"  # where a restored snapshot goes
DEMO_NAME = "Demo: Petrov and Reyes phones (synthetic case01)"
SETUP_ACTOR = "expert:Mabillon demo setup"
# a demo-only exhibit (synthetic, not in the signed answer key): two messages case01's Item 1
# holds, as a government exhibit would print them next to paragraph 6
DEMO_EXHIBIT_LABEL = "Government Exhibit 4 (synthetic demo)"
DEMO_EXHIBIT_TEXT = "need 2 more by friday\nfriday hard. saturday\n"
SCRIPTED_EXPERT = "expert:Demo expert (scripted from the answer key)"
AGENT_EXAMINER = "expert:Demo examiner (scripted from the demo claims)"
# The phone-zone question (core/audit/zone_hold.py), answered at case setup as a step of the
# script: case01's phones kept the zones their files state, as the synthetic case was written.
# The Case screen shows the answer with this name; a person can change it there.
ZONE_EXAMINER = "expert:Demo examiner (scripted: each phone kept the zone its file states)"

# Claims the scripted expert leaves for the live demo. Under rules 0.8.0 C05's checks pass but it
# starts unproven, since it names Petrov only through the phone-owner stipulation (rule 3c''),
# and turns expert-confirmed only when the person giving the demo accepts its message and re-runs
# the verdicts.
LEFT_OPEN = ("C05",)

# The challenge step's work, shown live. Its other-user search on C16 finds the two messages the
# signed answer key gives as C16's counter-evidence (someone else using dp_garage; the signed
# sheet's authorship note: "The same account wrote 'its ilya btw' that day"). On C16's
# authorship assumption they are labelled complicates, so the step stores them and the screen
# marks them as its finds. The scripted expert leaves the step's items for the person giving
# the demo; C16 stays unproven whatever they decide.
CHALLENGE_DOUBT = {"C16": frozenset({"msg:item1:Chats!1026", "msg:item1:Chats!857"})}

# The answer key's rationales are not reused as reasons: they name what the tool must never
# say (the report withholds itself on such words). docs/demo.md explains each trap instead.
ACCEPT_REASON = "Scripted demo review: signed key evidence for this claim, read the same way."
AGENT_REASON = "Scripted demo review: the record the demo claim describes, read the same way."
DISMISS_REASON = (
    "Scripted demo review: the signed answer key does not rest this claim on this item."
)

DEMO_RUN = ModelRun(
    id="mr:demo-scripted-labels",
    purpose="stance",
    model_name="scripted demo labels (from the signed case01 answer key, no model)",
    model_sha256="0" * 64,
    prompt_version="none",
    params={"scripted_demo": True},
    seed=0,
    started_at_utc=datetime(2026, 10, 13, tzinfo=UTC),
)

# The model runs of the agent's demo claims: the product's filler and testability step, with
# their signed prompts, on scripted answers.
DEMO_FILLER_RUN = DEMO_RUN.model_copy(
    update={
        "id": "mr:demo-scripted-assumptions",
        "purpose": "assumptions",
        "model_name": "scripted demo answers (from eval/demo_agent_claims.jsonl, no model)",
    }
)
DEMO_AGENT_RUN = DEMO_FILLER_RUN.model_copy(
    update={"id": "mr:demo-scripted-testability", "purpose": "testability"}
)

_DIRECTION = {"supported": Stance.SUPPORTS, "contradicted": Stance.CONTRADICTS}

Clock = Callable[[], datetime]


def demo_root() -> Path:
    """<root>/cases is the cases folder the demo screen serves; <root>/snapshot is a saved case
    folder that reset restores instead of the scripted build."""
    env = paths.env("DEMO")
    return Path(env).expanduser() if env else paths.user_folder("demo")


def cases_dir(root: Path) -> Path:
    return root / "cases"


def snapshot_dir(root: Path) -> Path:
    return root / "snapshot"


def load_demo_claims() -> list[dict]:
    """The demo-only claims (eval/demo_claims.jsonl), each with its one assumption."""
    return [
        json.loads(line)
        for line in DEMO_CLAIMS.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def load_agent_claims() -> list[dict]:
    """The agent's demo claims (eval/demo_agent_claims.jsonl): each with a scripted first answer
    that code refuses and a scripted answer for the testability step."""
    return [
        json.loads(line)
        for line in DEMO_AGENT_CLAIMS.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def load_gold() -> dict[str, GoldClaim]:
    rows = [
        GoldClaim.model_validate_json(line)
        for line in GOLD.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return {g.claim_id: g for g in rows}


class ScriptedLabeler:
    """StanceLabeler for the demo: key evidence in the answer key's direction, the rest
    irrelevant. Quotes the record's whole citable text, so the real quote check runs."""

    model_runs = (DEMO_RUN,)

    def __init__(self, conn: sqlite3.Connection, gold: dict[str, GoldClaim]) -> None:
        self.conn = conn
        self.gold = gold
        self.demo_key = {d["claim_id"]: frozenset(d["key_evidence"]) for d in load_agent_claims()}

    def label(self, assumption: Assumption, candidate: EvidenceCandidate) -> StanceLabel:
        text = record_text(self.conn, candidate.record_id)
        if not text:
            raise LookupError(f"{candidate.record_id} has no citable text")
        g = self.gold.get(assumption.claim_id)
        doubt = CHALLENGE_DOUBT.get(assumption.claim_id, frozenset())
        if assumption.template_id == "authorship" and candidate.record_id in doubt:
            stance = Stance.COMPLICATES
            why = "Demo label, scripted from the answer key: it says someone else used the account."
        elif g is not None and candidate.record_id in g.key_evidence:
            stance = _DIRECTION.get(g.gold_verdict.value, Stance.SUPPORTS)
            why = "Demo label, scripted from the answer key: key evidence for this claim."
        elif candidate.record_id in self.demo_key.get(assumption.claim_id, ()):
            stance = Stance.SUPPORTS
            why = "Demo label, scripted from the demo claim: the record the claim describes."
        else:
            stance = Stance.IRRELEVANT
            why = "Demo label, scripted from the answer key: not key evidence for this claim."
        return StanceLabel(
            assumption_id=assumption.id,
            record_id=candidate.record_id,
            stance=stance,
            quote=text,
            rationale=why,
            model_run_id=DEMO_RUN.id,
        )


class ScriptedAnswers:
    """A JsonModel for the agent's demo claims: the scripted answer for the claim whose text the
    prompt carries, else an empty one. The prompt is the product's, filled as for a model."""

    def __init__(self, run: ModelRun, answers: dict[str, dict]) -> None:
        self.run = run
        self.answers = answers  # claim text -> answer

    @property
    def run_id(self) -> str:
        return self.run.id

    def generate(self, prompt: str, json_schema: object) -> str:
        for text, answer in self.answers.items():
            if text in prompt:
                return json.dumps(answer, ensure_ascii=False)
        return json.dumps({"assumptions": []})


def _recorder(conn: sqlite3.Connection):  # noqa: ANN202 - core.audit._llm_json.CallRecorder
    """Call numbering that continues the demo's fixed model runs, so a later audit can run."""
    from core.audit._llm_json import CallRecorder
    from core.audit._local_model import next_call_seq

    return CallRecorder(start_seq=lambda rid: next_call_seq(conn, rid))


class _DemoFiller:
    """The demo's assumptions: the signed sheet's and the demo claims' entries, and on the
    agent's demo claims the product's own filler (core/audit/assumption_filler.py), whose
    refusals the testability step is told."""

    def __init__(
        self, conn: sqlite3.Connection, signed: Callable, extra: Callable, agent: list[dict]
    ) -> None:
        from core.audit.assumption_filler import LocalAssumptionFiller

        self.signed, self.demo = signed, extra
        self.agent_ids = {d["claim_id"] for d in agent}
        model = ScriptedAnswers(DEMO_FILLER_RUN, {d["text"]: d["filler_answer"] for d in agent})
        self.local = LocalAssumptionFiller(model, conn, recorder=_recorder(conn))  # type: ignore[arg-type]
        self.local.model_runs = (DEMO_FILLER_RUN,)
        self.model, self.recorder, self.model_runs = model, self.local.recorder, (DEMO_FILLER_RUN,)

    @property
    def drops(self) -> list:
        return self.local.drops

    def __call__(self, claim, allowed):  # noqa: ANN001, ANN204
        if claim.id in self.agent_ids:
            return self.local(claim, allowed)
        return self.signed(claim, allowed) or self.demo(claim, allowed)


def _agent(conn: sqlite3.Connection, filler: _DemoFiller, agent: list[dict]):  # noqa: ANN202
    """The product's testability step on the agent's demo claims only, with the signed prompt and
    no signed sheet (the claim-only check), CAP 1. A proposal marked accepted_in_build is
    accepted by AGENT_EXAMINER; the rest wait for the person giving the demo."""
    from core.audit import testability

    class _DemoAgent(testability.Testability):
        def repair(self, claim, refused):  # noqa: ANN001, ANN202
            if claim.id not in filler.agent_ids:  # scripted answers exist for these claims only
                sha = testability.claim_sha256(self.conn, claim.id)
                return testability.Repair(claim.id, sha, None, self.check)
            return super().repair(claim, refused)

    accept = {d["claim_id"] for d in agent if d.get("accepted_in_build")}
    model = ScriptedAnswers(DEMO_AGENT_RUN, {d["text"]: d["agent_answer"] for d in agent})
    step = _DemoAgent(
        model,  # type: ignore[arg-type]
        filler.local,
        None,
        1,
        examiner=lambda claim, assumptions: AGENT_EXAMINER if claim.id in accept else None,
        recorder=_recorder(conn),
    )
    step.model_runs = (DEMO_AGENT_RUN,)
    return step


# ---------------------------------------------------------------- building the case


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _import(case: cases.Case, conn: sqlite3.Connection, path: Path, kind: str) -> None:
    """Import one file the way the screen does: copy into inputs/, hash, import read-only."""
    upload = cases.upload_path(case)
    shutil.copyfile(path, upload)
    cases.import_upload(case, conn, upload, _sha256(upload), path.name, kind, SETUP_ACTOR)


def _paragraph(conn: sqlite3.Connection, claim_id: str, para_no: int, page: int) -> str:
    rows = conn.execute(
        "SELECT id, page FROM govdoc_paragraphs WHERE label = ? ORDER BY page, para_no",
        (str(para_no),),
    ).fetchall()
    on_page = [r for r in rows if r[1] == page]
    if not (on_page or rows):
        raise SystemExit(f"demo: no paragraph printed as {para_no} for {claim_id}")
    return (on_page or rows)[0][0]


def _components(conn: sqlite3.Connection, gold: dict[str, GoldClaim]) -> pipeline.Components:
    from eval.pipeline_fakes import FakeReviewer
    from eval.run_pipeline import spec_filler

    agent = load_agent_claims()
    filler = _DemoFiller(conn, spec_filler(SHEET, conn), spec_filler(DEMO_CLAIMS, conn), agent)
    comps = pipeline.real_components(
        conn,
        replace={"labeler": ScriptedLabeler(conn, gold), "reviewer": FakeReviewer(False)},
        filler=filler,
    )
    comps.reviewable = lambda item: False  # no AI reviewer in the demo: the expert decides
    step = _agent(conn, filler, agent)
    comps.testability = step
    comps.recorders = (*comps.recorders, step)
    comps.model_runs = (*comps.model_runs, DEMO_RUN, *step.model_runs)
    return comps


def _scripted_review(conn: sqlite3.Connection, gold: dict[str, GoldClaim], run: dict) -> int:
    decided = 0
    found = challenge.found_items(conn, run)  # the challenge step's finds wait for the live demo
    # The agent's demo claims whose proposal the scripted examiner accepted: the record they
    # describe, accepted the same way (D02 shows the whole path; D03 waits for the presenter).
    agent = {
        d["claim_id"]: d["key_evidence"] for d in load_agent_claims() if d["accepted_in_build"]
    }
    for claim_id, items in sorted(run["manifest"].items()):
        if claim_id in agent:
            for e in pipeline.load_evidence(conn, items["evidence"]):
                if e.stance is Stance.SUPPORTS and e.record_id in agent[claim_id]:
                    actions.decide_evidence(
                        conn, e.id, EvidenceStatus.ACCEPTED, AGENT_EXAMINER, AGENT_REASON
                    )
                    decided += 1
            continue
        g = gold.get(claim_id)
        if g is None or claim_id in LEFT_OPEN:
            continue
        want = _DIRECTION.get(g.gold_verdict.value)
        for e in pipeline.load_evidence(conn, items["evidence"]):
            if e.stance is Stance.IRRELEVANT or e.id in found:
                continue
            if e.stance is Stance.COMPLICATES and e.record_id in CHALLENGE_DOUBT.get(claim_id, ()):
                continue  # the same doubt found by retrieval waits too
            accept = want is not None and e.stance is want and e.record_id in g.key_evidence
            actions.decide_evidence(
                conn,
                e.id,
                EvidenceStatus.ACCEPTED if accept else EvidenceStatus.DISMISSED,
                SCRIPTED_EXPERT,
                ACCEPT_REASON if accept else DISMISS_REASON,
            )
            decided += 1
    return decided


def answer_zone_questions(conn: sqlite3.Connection, answer: str = zone_hold.KEPT) -> list[str]:
    """The script's step before the audit: ZONE_EXAMINER answers the phone-zone question for
    every phone it asks about. Returns the phones answered."""
    asked = [did for did, _label, _zone in zone_hold.asked(conn)]
    for did in asked:
        actions.answer_zone_question(conn, did, answer, ZONE_EXAMINER)
    return asked


def build_scripted(
    home: Path, paired: bool = False, zone_answer: str | None = zone_hold.KEPT
) -> cases.Case:
    """Build the scripted demo case as a new case folder in home. With paired, the case also
    holds a UFDR of Item 1 with records the curated report left out, imported after the audit
    so the verdicts are the same as without it. zone_answer is the script's answer to the
    phone-zone question before the audit ("Yes, it kept this zone"); None leaves it unanswered,
    so results another zone would change wait (tests only)."""
    from eval.run_pipeline import render_affidavit_pdf
    from eval.synthetic import paired as planted
    from eval.synthetic.generate import generate

    meta = json.loads(CASE_META.read_text(encoding="utf-8"))
    gold = load_gold()
    with tempfile.TemporaryDirectory(prefix="baker-demo-") as tmp:
        work = Path(tmp)
        generate(work / "reports", None)
        for s in meta["sources"]:
            got = _sha256(work / "reports" / s["file"])
            if got != s["sha256"]:
                raise SystemExit(f"demo: {s['file']} built with SHA-256 {got}, not {s['sha256']}")
        affidavit = render_affidavit_pdf("case01", work / "affidavit-case01-synthetic.pdf")

        case = cases.create_case(home, DEMO_NAME, SETUP_ACTOR)
        conn = connect(case.db)
        try:
            _import(case, conn, affidavit, "govdoc")
            for s in meta["sources"]:
                _import(case, conn, work / "reports" / s["file"], "report")
            for g in gold.values():
                para = _paragraph(conn, g.claim_id, g.para_no, g.page)
                actions.add_claim(
                    conn, g.claim_id, para, g.text, ClaimType(g.claim_type), SETUP_ACTOR
                )
            for d in [*load_demo_claims(), *load_agent_claims()]:
                para = _paragraph(conn, d["claim_id"], d["para_no"], d["page"])
                actions.add_claim(
                    conn, d["claim_id"], para, d["text"], ClaimType(d["claim_type"]), SETUP_ACTOR
                )
            for d in meta["devices"]:
                actions.stipulate_device_owner(
                    conn, f"dev:{d['source_id']}", d["owner"], SETUP_ACTOR
                )
            if zone_answer is not None:
                answer_zone_questions(conn, zone_answer)
            pipeline.run_audit(conn, _components(conn, gold), config={"demo": "scripted"})
            run = pipeline.last_run(conn)
            if run is None:
                raise SystemExit("demo: the scripted audit did not finish")
            _scripted_review(conn, gold, run)
            redecide(conn, SETUP_ACTOR)
            # one exhibit, so the Exhibits tab shows what it does (it never changes a verdict)
            add_exhibit(
                conn,
                DEMO_EXHIBIT_LABEL,
                DEMO_EXHIBIT_TEXT,
                ExcerptSplit.LINE,
                SETUP_ACTOR,
                paragraph_id=_paragraph(conn, "C05", gold["C05"].para_no, gold["C05"].page),
            )
            if paired:
                full = planted.write(work / "paired")["item1-full.ufdr"]
                _import(case, conn, full, "report")
        finally:
            conn.close()
    case.save_settings(demo="scripted", left_open=list(LEFT_OPEN), paired=paired)
    return case


# ---------------------------------------------------------------- reset and snapshot


def _writable(path: Path) -> None:
    for p in [path, *path.rglob("*")]:
        try:
            p.chmod(p.stat().st_mode | stat.S_IWUSR)
        except OSError:
            pass


def _remove(folder: Path) -> None:
    """Delete a demo folder. Inputs are read-only, so make them writable first (Windows)."""
    if folder.exists():
        _writable(folder)
        shutil.rmtree(folder)


def _is_demo(folder: Path) -> bool:
    try:
        settings = json.loads((folder / "case.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(settings, dict) and bool(settings.get("demo"))


def check_synthetic(folder: Path) -> None:
    """Refuse any case that is not synthetic case01: a demo never shows real discovery.
    Every imported report must be one of case01's generated files (SHA-256 from case.json)
    and the government document must be the synthetic affidavit."""
    meta = json.loads(CASE_META.read_text(encoding="utf-8"))
    known = {s["sha256"] for s in meta["sources"]}
    db = folder / cases.DB_NAME
    if not db.is_file():
        raise SystemExit(f"demo: no case database in {folder}")
    if encryption.is_encrypted_case(db):
        raise SystemExit(
            "demo: that case is encrypted; save the demo from a synthetic case01 audit that is "
            "not (the demo case is shown on screen shares and opens without a passphrase)"
        )
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        reports = conn.execute("SELECT file_name, sha256 FROM sources WHERE kind != 'govdoc'")
        unknown = [name for name, sha in reports if sha not in known]
        titles = [t for (t,) in conn.execute("SELECT text FROM govdoc_paragraphs LIMIT 3")]
    finally:
        conn.close()
    if unknown:
        raise SystemExit(
            f"demo: {', '.join(unknown)} is not one of synthetic case01's reports; only a "
            "synthetic case01 audit can become the demo"
        )
    if not any("SYNTHETIC" in t.upper() for t in titles):
        raise SystemExit("demo: the government document is not the synthetic case01 affidavit")


def save_snapshot(root: Path, source: Path) -> Path:
    """Copy a finished synthetic case01 case folder to the snapshot; reset restores it."""
    source = source.expanduser().resolve()
    if source.name == cases.DB_NAME:
        source = source.parent
    check_synthetic(source)
    conn = sqlite3.connect(f"file:{source / cases.DB_NAME}?mode=ro", uri=True)
    try:
        done = conn.execute(
            "SELECT COUNT(*) FROM pipeline_runs WHERE status = 'completed'"
        ).fetchone()[0]
    finally:
        conn.close()
    if not done:
        raise SystemExit("demo: that case has no finished audit yet; save it once the run is done")
    target = snapshot_dir(root)
    _remove(target)
    root.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("*-wal", "*-shm", ".upload-*"))
    settings = json.loads((target / "case.json").read_text(encoding="utf-8") or "{}")
    settings.update(demo="snapshot", snapshot_of=str(source))
    (target / "case.json").write_text(json.dumps(settings, indent=2), encoding="utf-8")
    return target


def drop_snapshot(root: Path) -> None:
    _remove(snapshot_dir(root))


def reset(root: Path, paired: bool = False) -> tuple[cases.Case, str]:
    """Replace the demo case with a clean copy: the saved snapshot if there is one, else the
    scripted build. With paired, always the scripted build with Item 1's UFDR added (a saved
    snapshot is kept for the next plain reset). Returns the case and which one it is. Only demo
    cases are deleted; any other case folder in the demo's cases folder is left alone and stops
    the reset."""
    home = cases_dir(root)
    home.mkdir(parents=True, exist_ok=True)
    others = [c.folder.name for c in cases.list_cases(home) if not _is_demo(c.folder)]
    if others:
        raise SystemExit(
            f"demo: {home} holds cases that are not demo cases ({', '.join(others)}); the demo "
            "keeps its own folder so a screen share never shows another case"
        )
    for c in cases.list_cases(home):
        _remove(c.folder)
    if paired:
        return build_scripted(home, paired=True), "scripted-paired"
    snap = snapshot_dir(root)
    if (snap / cases.DB_NAME).is_file():
        folder = home / DEMO_FOLDER
        shutil.copytree(snap, folder)
        return cases.Case(folder / cases.DB_NAME), "snapshot"
    return build_scripted(home), "scripted"


def summary(case: cases.Case) -> dict[str, int]:
    conn = connect(case.db)
    try:
        return {
            label: n
            for label, n in conn.execute(
                "SELECT v.verdict, COUNT(*) FROM verdicts v WHERE v.pipeline_run_id = ("
                " SELECT id FROM pipeline_runs WHERE status = 'completed'"
                " ORDER BY started_at_utc DESC, id DESC LIMIT 1) GROUP BY v.verdict"
            )
        }
    finally:
        conn.close()
