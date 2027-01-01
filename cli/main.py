"""Mabillon command line. Everything runs offline against one case database.

    python -m cli init      --db case.db
    python -m cli import    --db case.db --report item1.xlsx [--source-id item1]
    python -m cli ufdr-check --package item1.ufdr --out <empty folder> [--sample 20]
    python -m cli govdoc    --db case.db --pdf affidavit.pdf
    python -m cli claims    --db case.db list
    python -m cli claims    --db case.db propose [--only <para id> ...]
    python -m cli claims    --db case.db add --id C01 --paragraph <para id> --type identity
                            --text "..." --by expert:<name>
    python -m cli claims    --db case.db set --id C01 --status accepted|edited|removed
                            [--text "..."] --by expert:<name>
    python -m cli stipulate --db case.db --device dev:item1 --person "Daniel Petrov"
                            [--same-as <person id> | --another-person] --by expert:<name>
    python -m cli name-device --db case.db --device dev:item1 --name "TARGET PHONE"
                            [--name ...] --by expert:<name>
    python -m cli name-account --db case.db --identifier "+1 (720) 555-0186" --name "the BURNER"
                            [--name ...] --by expert:<name>
    python -m cli audit     --db case.db [--fake] [--ai-review] [--label-all] [--no-challenge]
    python -m cli evidence  --db case.db --id <evidence id> --status accepted|dismissed|open
                            --reason "..." --by expert:<name>
    python -m cli acknowledge --db case.db --id <evidence id> --by expert:<name>
    python -m cli verdict   --db case.db --claim C01 (--confirm | --set unproven --note "...")
                            --by expert:<name>
    python -m cli report    --db case.db --out report.html
    python -m cli verify-log --db case.db
    python -m cli activity  --db case.db [--claim C01] [--csv activity.csv]
                            [--in-report on|off --by expert:<name>]
    python -m cli export-bundle --db case.db --out bundle.zip --by expert:<name>
                            [--include dismissed,irrelevant,prompts,records,history,feedback,
                                       activity|all]
                            [--confirm-counsel-reviewed]
    python -m cli verify-bundle bundle.zip [--inputs <folder of original files>]
    python -m cli redecide  --db case.db --by expert:<name>
    python -m cli serve     [--cases <folder> | --db case.db] [--port 8765] [--expert "<name>"]
                            [--open | --window]
    python -m cli model-check
    python -m cli encrypt   --db case.db --by expert:<name>
    python -m cli passphrase --db case.db --by expert:<name>
    python -m cli recovery-key --db case.db --by expert:<name>
    python -m cli backup    --db case.db --by expert:<name> [--to <folder>]
    python -m cli demo      [--port 8766] [--expert "<name>"] [--no-open] [--window] [--build-only]
                            [--from-case <case folder> | --scripted | --paired]

`redecide` re-runs the verdict rules on the last audit's stored evidence after expert review;
it calls no model. `serve` opens the expert's screen on http://127.0.0.1 only. Without --db it
works on a cases folder (--cases, else $MABILLON_CASES, else ~/Mabillon/cases), where the expert
makes a case, imports its files, settles the claims and runs the audit in the background, all
in the browser. `model-check` says whether the configured local model is there, is the pinned
file (SHA-256) and fits in this computer's memory.

`audit` uses the product components. Until they are all built it names what is missing;
`--fake` runs the eval stand-ins instead, and the report then says it is a test run.
`--ai-review` adds the AI reviewer pass, which only sorts evidence for the expert (rules
0.2.0) and costs one model call per supporting item, so it is off by default.
`audit` saves each claim as it finishes and prints its progress. If it stops part way, run it
again: the finished claims' model outputs are reused, not recomputed. Claims a failed core
check already contradicts are not sent to the model (their labels could not change the
verdict); `--label-all` labels them too. The challenge step runs by default: code's
counter-searches on each claim close to supported, storing only contradicting or complicating
labels from them (core/audit/challenge.py). It costs more model calls; `--no-challenge` skips it.
`demo` resets the synthetic demo case (eval/demo.py) and opens it on its own port, from its own
cases folder (~/Mabillon/demo/cases, or $MABILLON_DEMO/cases), so each demo starts clean in seconds
and a screen share shows no other case. `--from-case` saves a finished synthetic case01 audit
(a real local-model run) as the demo from then on; `--scripted` goes back to the scripted one.
`--paired` builds the scripted demo with a UFDR of Item 1 added, so the Selection tab shows the
paired selection audit (what the curated report left out); the next plain `demo` drops it.
`encrypt` encrypts a case made before encryption at rest (its database and the copies of its
files; core/casework/protect.py), or finishes one that was interrupted, and prints its recovery
key once. Nothing encrypts a case on its own. `passphrase` changes an encrypted case's
passphrase. Every command on an encrypted case asks for its passphrase (or recovery key) in the
terminal; it is never taken from an option or the environment.
Every command but `verify-log` first verifies the case's audit-log hash chain, and that the log
still holds every entry recorded in its anchor file (case.db.anchors.jsonl beside the database,
written when a case opens and when a report is built), and stops, writing nothing, when either
fails (the database was changed outside Mabillon). `verify-log` says which.
`export-bundle` writes the case's reproducibility bundle (docs/bundle.md): input hashes,
versions, model identity, and what the verdicts rest on: the labels and the model answers
behind them, the records they cite, the expert's decisions, the verdicts, the audit log and the
report. Dismissed and irrelevant items, other prompts, the rest of the phone, earlier runs and
the expert's flags are left out unless --include names them (all: the whole case); the log's
entries about them stay as hashes, so it still verifies. Producing one is the examiner's
choice on counsel's advice: it lists what the bundle would hold and writes nothing until run
with --confirm-counsel-reviewed. An encrypted case's bundle is encrypted under a bundle passphrase
typed in the terminal. The export is logged, with the bundle's SHA-256, once the file is
written. It exits 3 when the bundle was written and its report could not show a claim, which it
names; 1 means nothing was written. `verify-bundle` checks a bundle offline, without the case,
and re-derives every verdict from the recorded labels and decisions. It exits 0 only when every
check ran and passed, 2 when nothing failed but something could not be checked, and 1 on any
failure.
`ufdr-check` compares what Mabillon imports from a UFDR with the package's own report.xml, record
by record, without touching any case (docs/ingest/ufdr.md, "Before calling it verified"). It
writes ufdr-check.md and .json, which hold no case content and can be sent back, and
ufdr-check-private.md, a sample of records to compare in Cellebrite Reader, which stays here.
`claims propose` asks the case's model for claims on every paragraph that has none yet; they
are stored as 'proposed' until the expert accepts, edits or removes them.
`stipulate` records who used a phone. Where the name does not tell who that is (the phone has a
user already, or it could mean somebody already named in the case), it records nothing and lists
them, with the option that names each: one person may have used two phones, and two people may
share a name.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from core import paths, pipeline
from core.audit._llm_json import CloudPaused, ModelUnavailable
from core.audit._local_model import ModelConfigError
from core.audit.invariants import InvariantViolation
from core.contracts import ClaimStatus, ClaimType, EvidenceStatus, Verdict, VerdictDecision
from core.db import CaseLocked, OperationalError, apply_schema, connect
from core.identity import phone_users
from core.report.html import left_out_line, write_report
from core.review import actions, audit_log

if TYPE_CHECKING:
    from http.server import HTTPServer

    from ui.screen_key import ScreenKey


def _ask(prompt: str) -> str:
    """A secret typed in the terminal, never echoed."""
    import getpass

    if not sys.stdin.isatty():
        raise SystemExit("this needs a passphrase typed in a terminal")
    return getpass.getpass(prompt)


class _Working:
    """Says what a long command is doing, and every `every` seconds that it is still at it, so a
    few silent minutes on a large phone do not read as a frozen program. On the error stream:
    the command's own output stays as it was."""

    def __init__(self, first: str, every: float = 10.0) -> None:
        self.every, self.started = every, time.monotonic()
        self.over = threading.Event()
        self.ticker = threading.Thread(target=self._tick, daemon=True)
        self(first)

    def __call__(self, doing: str) -> None:
        print(f"{doing}...", file=sys.stderr, flush=True)

    def _tick(self) -> None:
        while not self.over.wait(self.every):
            took = int(time.monotonic() - self.started)
            print(f"  still working, {took} s so far", file=sys.stderr, flush=True)

    def __enter__(self) -> _Working:
        self.ticker.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.over.set()
        self.ticker.join()


def _unlock(path: Path) -> None:
    from core import encryption

    if not encryption.is_encrypted_case(path) or encryption.is_unlocked(path):
        return
    for _ in range(3):
        try:
            encryption.unlock(path, _ask(f"Passphrase or recovery key for {path}: "))
            return
        except encryption.WrongSecret as e:
            print(f"error: {e}", file=sys.stderr)
    raise SystemExit("the case stays locked")


def _open(path: Path, create: bool = False, review: bool = True):  # -> sqlite3.Connection
    """Open a case database. For review (every command but `verify-log`, which only reads and
    says whether the log verifies) a broken audit-log hash chain, or a log cut short of an entry
    in the case's anchor file, stops the command before anything is read or written: it fails
    closed. Otherwise the newest entry is anchored outside the database."""
    if not create and not path.exists():
        raise SystemExit(f"no case database at {path}; run `init` first")
    _unlock(path)
    conn = connect(path)
    if review and not create:
        try:
            audit_log.require_intact(conn, audit_log.anchors_path(path))
            audit_log.anchor(conn, audit_log.anchors_path(path))
        except audit_log.ChainBroken as err:  # AnchorUnwritable too
            conn.close()
            raise SystemExit(f"error: {err}") from err
    return conn


def _check_log(path: Path) -> None:
    """The integrity gate alone, on a plain database (no anchor written)."""
    conn = connect(path)
    try:
        audit_log.require_intact(conn, audit_log.anchors_path(path))
    except audit_log.ChainBroken as err:
        raise SystemExit(f"error: {err}") from err
    finally:
        conn.close()


def cmd_init(a: argparse.Namespace) -> int:
    if a.db.exists():
        raise SystemExit(f"{a.db} already exists")
    conn = _open(a.db, create=True)
    apply_schema(conn)
    print(f"created {a.db}")
    return 0


def cmd_import(a: argparse.Namespace) -> int:
    conn = _open(a.db)
    from core.ingest import tested
    from core.ingest.coverage import format_text, summary
    from core.ingest.pick import report_importer

    Importer = report_importer(a.report)  # noqa: N806 - a class

    sid = a.source_id
    if sid is None:  # the stem, made unique: item1.xlsx then item1.ufdr are item1 and item1-2
        import hashlib

        from core.casework.cases import _free_source_id

        with a.report.open("rb") as fh:
            sha = hashlib.file_digest(fh, "sha256").hexdigest()
        dup = conn.execute("SELECT id, file_name FROM sources WHERE sha256 = ?", (sha,)).fetchone()
        if dup is not None:  # the same file again, not another file with the same stem
            print(
                f"import: this file is already in the case, as {dup[1]} ({dup[0]})", file=sys.stderr
            )
            return 2
        sid = _free_source_id(conn, a.report, sha)
    try:
        src = Importer(source_id=sid, date_order=a.date_order).import_source(a.report, conn)
    except ValueError as e:
        print(f"import: {e}", file=sys.stderr)
        return 2
    print(f"imported {src.file_name} as {src.id} ({src.fidelity.value}), sha256 {src.sha256}")
    check = tested.for_source(conn, src.id)
    if check is not None:
        print(check.notice)
    cov = summary(conn, src.id)
    if cov is not None:
        print(format_text(cov))
    return 0


def cmd_ufdr_check(a: argparse.Namespace) -> int:
    from core.ingest import ufdr_check

    try:
        result = ufdr_check.run(a.package, a.sample, a.date_order)
        paths = ufdr_check.write(result, a.out)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    d = result.shareable
    print(f"Differences found: {d['differences']}")
    if result.import_error:
        print(f"Mabillon refused the package: {result.import_error}")
    print(f"shareable, no case content (read it before sending): {paths[0]}")
    print(f"  the same for a program: {paths[1]}")
    print(f"PRIVATE, keep on this computer: {paths[2]}")
    return 0


def cmd_govdoc(a: argparse.Namespace) -> int:
    from core.ingest.govdoc import PdfGovDocIngester

    conn = _open(a.db)
    doc, paras = PdfGovDocIngester().ingest(a.pdf, conn)
    print(f"imported {doc.title!r} as {doc.id}: {len(paras)} paragraphs")
    for p in paras:
        print(f"  {p.id}  page {p.page}  para {p.label or '#' + str(p.para_no)}")
    return 0


def cmd_claims(a: argparse.Namespace) -> int:
    conn = _open(a.db)
    if a.action == "propose":
        return _propose(conn, a.only, Path(a.db))
    if a.action == "list":
        for c in pipeline.load_claims(conn, include_removed=True):
            print(f"{c.id}\t{c.status.value}\t{c.claim_type.value}\t{c.paragraph_id}\t{c.text}")
    elif a.action == "add":
        actions.add_claim(conn, a.id, a.paragraph, a.text, ClaimType(a.type), a.by)
        print(f"added {a.id}")
    else:
        actions.set_claim_status(conn, a.id, ClaimStatus(a.status), a.by, a.text)
        print(f"{a.id} is {a.status}")
    return 0


def _cloud_waits(conn, choice, command: str) -> bool:  # noqa: ANN001
    """Whether the case is set to the cloud and the cloud cannot run. It then waits, as on the
    screen, and the command says why; it never moves to the local model by itself."""
    from core.casework import cases
    from core.casework import cloud as cloud_policy
    from core.llm import cloud as cloud_llm

    if choice.use or cloud_policy.case_cloud(conn).get("allowed") is not True:
        return False
    print(f"{command}: {cases.where_ai_runs(conn, choice).text}", file=sys.stderr)
    if cloud_llm.NO_KEY in choice.why:
        print(f"{command}: {cloud_llm.NO_KEY_CLI}", file=sys.stderr)
    return True


def _propose(conn, paragraph_ids: list[str] | None, case_db: Path | None = None) -> int:  # noqa: ANN001
    import functools

    from core.audit._llm_json import ModelUnavailable, PromptMissingError
    from core.audit._local_model import ModelConfigError
    from core.casework import cloud as cloud_policy
    from core.casework.jobs import LONG_DAYS, NO_DAYS, NO_LINKS
    from core.claims import extract
    from core.claims.propose import load_paragraphs, propose_claims
    from core.llm import cloud as cloud_llm

    # The case's model proposes the claims, as it runs every other model step.
    choice = cloud_policy.choose(conn, functools.partial(cloud_llm.load_config, case_db=case_db))
    if _cloud_waits(conn, choice, "claims propose"):
        return 2
    print(f"claims propose: {choice.why}", file=sys.stderr)
    try:
        paragraphs = load_paragraphs(conn, paragraph_ids)
        extractor = (
            extract.create(conn, cloud=choice.config) if choice.use else extract.create(conn)
        )
    except (ValueError, ModelConfigError, PromptMissingError) as e:
        print(f"claims propose: {e}", file=sys.stderr)
        return 2
    if not paragraphs:
        print("claims propose: no paragraphs; import the government document first")
        return 2
    try:
        r = propose_claims(conn, extractor, paragraphs)
    except ModelUnavailable as e:
        print(f"claims propose stopped: {e}. Run it again to continue.", file=sys.stderr)
        return 1
    for c in r.claims:
        print(f"{c.id}\tproposed\t{c.claim_type.value}\t{c.paragraph_id}\t{c.text}")
    for d in r.drops:
        where = "whole answer" if d.index is None else f"item {d.index}"
        print(f"dropped {d.paragraph_id} ({where}): {d.reason}", file=sys.stderr)
    for c in r.cut:
        print(
            f"not read {c.paragraph_id}: characters {c.start} to {c.end} are a sentence that starts"
            " or ends as if words are missing; read it in the document",
            file=sys.stderr,
        )
    if r.days_failed:
        print(f"note:{LONG_DAYS if r.days_too_long else NO_DAYS}", file=sys.stderr)
    if r.links_failed:
        print(f"note:{NO_LINKS}", file=sys.stderr)
    print(
        f"{len(r.claims)} claims proposed; {len(r.skipped)} paragraphs skipped (already have"
        f" claims); {len(r.drops)} proposals dropped. Accept, edit or remove each with"
        " `claims set`."
    )
    return 0


def cmd_stipulate(a: argparse.Namespace) -> int:
    conn = _open(a.db)
    actions.check_user(conn, a.device, a.person)
    q = phone_users.question(conn, a.device, a.person)
    chosen = phone_users.ANOTHER if a.another_person else a.same_as or ""
    said = q.answer(chosen, [x.person_id for x in q.people])
    if said is None:
        raise actions.ReviewError(_who_that_is(conn, a, q))
    sid = actions.stipulate_device_owner(
        conn, a.device, said.name, a.by, person_id=said.person_id, apart_from=said.apart_from
    )
    print(f"recorded {sid}; every report lists it as a limitation")
    return 0


def _who_that_is(conn: sqlite3.Connection, a: argparse.Namespace, q: phone_users.Question) -> str:
    """What to say to record the name, where it does not tell who it is
    (core/identity/phone_users.py)."""
    if a.same_as:
        return f"{a.person} is not a name of {a.same_as}, so nothing was recorded"
    phones = {id: f"{label} ({id})" for id, label in conn.execute("SELECT id, label FROM devices")}
    own = next((x for x in q.people if x.here == "confirmed"), None)
    another = "somebody this case does not have yet"
    why = "this name could mean somebody already named in this case"
    if own is not None and len(q.people) == 1:
        why = f"{phones[a.device]} already has a user, {own.name}"
        another = "somebody else used it"
        if phone_users.holds(conn, own.person_id):
            another += f", and what you confirmed for {own.name} stays with them"
    each = [f"  --same-as {x.person_id}  {_known(x, len(q.people), phones)}" for x in q.people]
    return "\n".join(
        [
            f"{why}, so nothing was recorded. Run it again with one of these:",
            *each,
            f"  --another-person  {another}",
        ]
    )


def _known(x: phone_users.Known, of: int, phones: Mapping[str, str]) -> str:
    if x.here == "confirmed":
        name = "" if of == 1 else f"still {x.name}: "
        return f"{name}only the name changes: the same person used this phone"
    if x.here:
        return f"{x.name}, whom you withdrew: only the name changes"
    if used := " and ".join(phones[d] for d in x.devices):
        return f"{x.name}, who used {used}"
    before = " and ".join(phones[d] for d in x.before)
    return f"{x.name}, " + (
        f"named before as the user of {before}{phone_users.which(x)}"
        if before
        else "already in this case"
    )


def cmd_name_device(a: argparse.Namespace) -> int:
    conn = _open(a.db)
    names = actions.name_device(conn, a.device, a.name or [], a.by)
    said = ", ".join(names) if names else "no names"
    print(f"{a.device} now has {said}; run the audit again to apply it")
    return 0


def cmd_set_device_zone(a: argparse.Namespace) -> int:
    conn = _open(a.db)
    zone = actions.set_device_zone(conn, a.device, a.zone, a.by)
    said = zone or "no zone (cleared)"
    print(f"{a.device} now keeps time in {said}; run the audit again to apply it")
    return 0


def cmd_name_account(a: argparse.Namespace) -> int:
    conn = _open(a.db)
    names = actions.name_account(conn, a.identifier, a.name or [], a.by)
    said = ", ".join(names) if names else "no names"
    print(f"{a.identifier} now has {said}; run the audit again to apply it")
    return 0


def _license_allows_audit() -> bool:
    """With sign-in on, a new audit from the command line needs a license, as on the screen.
    While it is off (account.SIGNIN_ON) this never connects and always allows."""
    import account

    if not account.SIGNIN_ON:
        return True
    allowed, why = _signin_for(0).may_start_audit()  # type: ignore[attr-defined]
    if not allowed:
        print(f"audit: not started. {why}", file=sys.stderr)
    return bool(allowed)


def cmd_audit(a: argparse.Namespace) -> int:
    if not _license_allows_audit():
        return 2
    conn = _open(a.db)
    if a.fake:
        from eval.pipeline_fakes import fake_components

        comps = fake_components()
    else:
        import functools

        from core.casework import cloud as cloud_policy
        from core.llm import cloud as cloud_llm

        load = functools.partial(cloud_llm.load_config, case_db=Path(a.db))
        choice = cloud_policy.choose(conn, load)  # the case's saved cloud choice, as on the screen
        if _cloud_waits(conn, choice, "audit"):
            return 2
        print(f"audit: {choice.why}", file=sys.stderr)
        try:
            comps = pipeline.real_components(conn, ai_review=a.ai_review, cloud=choice)
        except pipeline.ComponentsMissing as e:
            print(f"audit: {e}. Use --fake for a test run.", file=sys.stderr)
            return 2
        except ModelConfigError as e:
            print(f"audit: {e}", file=sys.stderr)
            return 2
    comps.label_settled = a.label_all
    comps.challenge = a.challenge

    def progress(done: int, total: int, d: VerdictDecision) -> None:
        print(f"[{done}/{total}] {d.claim_id}: {d.verdict.value}", file=sys.stderr, flush=True)

    try:
        result = pipeline.run_audit(conn, comps, progress=progress)
    except CloudPaused as e:
        print(
            f"audit paused: {e}. No claim was labeled by another model. Run it again to retry the"
            " cloud model, or turn cloud AI off for this case and run it again to label the whole"
            " case locally.",
            file=sys.stderr,
        )
        return 1
    except (InvariantViolation, ModelUnavailable) as e:
        print(
            f"audit stopped before it finished, so none of its verdicts count: {e}. The model"
            " outputs of the claims it finished are kept; run it again to resume from them.",
            file=sys.stderr,
        )
        return 1
    tally: dict[str, int] = {}
    for d in result.decisions:
        tally[d.verdict.value] = tally.get(d.verdict.value, 0) + 1
    print(f"{result.run_id}{' (TEST RUN, stand-in components)' if result.fake else ''}: {tally}")
    return 0


def cmd_evidence(a: argparse.Namespace) -> int:
    conn = _open(a.db)
    d = actions.decide_evidence(conn, a.id, EvidenceStatus(a.status), a.by, a.reason)
    print(f"recorded {d.id}; re-run the audit to update verdicts")
    return 0


def cmd_acknowledge(a: argparse.Namespace) -> int:
    from core.review import withheld

    conn = _open(a.db)
    w, new = withheld.acknowledge(conn, a.id, a.by)
    entry = f"audit log entry {w.acknowledged_seq}"
    if new:
        print(f"acknowledged the withheld rationale on {a.id} ({entry})")
    else:
        print(f"already acknowledged by {w.acknowledged_by} ({entry})")
    return 0


def cmd_verdict(a: argparse.Namespace) -> int:
    conn = _open(a.db)
    if a.confirm:
        actions.confirm_verdict(conn, a.claim, a.by, a.note or "")
    else:
        actions.override_verdict(conn, a.claim, Verdict(a.set), a.by, a.note or "")
    print(f"recorded the expert decision on {a.claim}")
    return 0


def cmd_report(a: argparse.Namespace) -> int:
    from core.casework.cases import Case
    from core.timeline.settings import from_case

    # A broken or cut-short log stops the export (fail closed); _open anchors the newest entry.
    conn = _open(a.db)
    tl = from_case(Case(Path(a.db)).settings)  # the case's own timeline settings
    left_out: dict[str, str] = {}
    print(f"wrote {write_report(conn, a.out, tl, left_out)}")
    return _say_left_out(left_out)


# `export-bundle` wrote and logged the bundle, and its report could not show a claim. Never 1,
# which says that nothing was written.
WRITTEN_WITH_A_CLAIM_LEFT_OUT = 3


def _say_left_out(left_out: dict[str, str]) -> int:
    """Name the claims a written report could not show; the command's exit code."""
    if not left_out:
        return 0
    why = next(iter(left_out.values()))
    print(f"{left_out_line(left_out)} First: {why}", file=sys.stderr)
    return 1


def cmd_export_bundle(a: argparse.Namespace) -> int:
    from core import encryption
    from core.bundle.export import NOTICE, export_bundle, parts, preview
    from core.casework.cases import Case
    from core.review.status import changes_said, claim_states
    from core.timeline.settings import from_case

    by = a.by.strip()
    if not by.startswith("expert:"):
        by = f"expert:{by}"  # a plain name is the examiner's: the log records "expert:<name>"
    if by == "expert:":
        raise SystemExit('error: --by needs your name, for example --by "expert:Dana Reyes"')
    # Fails closed like `report`: a broken or cut-short audit log stops the export.
    conn = _open(a.db)
    case = Case(Path(a.db))
    stale = [st for st in claim_states(conn) if st.decision is not None and st.stale]
    if any(st.needs_audit for st in stale):
        changed = changes_said(conn, pipeline.view_run(conn) or {})
        print(
            f"Warning: the verdicts of {len(stale)} claim(s) are out of date, because "
            f"{changed or 'a claim changed'} after the audit. Run the full audit again first (Set "
            "up and run on the screen, or `mabillon audit`); the bundle carries the verdicts as "
            "they stand.",
            file=sys.stderr,
        )
    elif stale:
        print(
            f"Warning: {len(stale)} claim(s) have decisions made after the last audit that are "
            "not in their verdicts yet. Re-run the verdicts first (Re-run verdicts on the "
            "screen, or `mabillon redecide --by expert:<name>`); the bundle carries the "
            "verdicts as they stand.",
            file=sys.stderr,
        )
    print(NOTICE)
    try:
        include = parts(a.include)
        print(preview(conn, include))
    except actions.ReviewError as e:
        raise SystemExit(f"error: {e}") from e
    if not a.confirm_counsel_reviewed:
        print(
            "Nothing was written. When counsel has reviewed this list, run the command again "
            "with --confirm-counsel-reviewed.",
            file=sys.stderr,
        )
        return 2
    encrypted = encryption.is_encrypted_case(Path(a.db))
    passphrase = None
    if encrypted:
        print("This case is encrypted, so the bundle will be encrypted too. Choose a bundle")
        print("passphrase to give counsel by another channel (not with the file).")
        try:
            passphrase = encryption.check_new_passphrase(
                _ask("Bundle passphrase: "), _ask("Again: ")
            )
        except ValueError as e:
            raise SystemExit(f"error: {e}") from e
    try:
        with _Working("Starting the export (a large phone takes a few minutes)") as working:
            r = export_bundle(
                conn,
                a.out,
                by,
                counsel_confirmed=True,
                encrypted_case=encrypted,
                passphrase=passphrase,
                timeline=from_case(case.settings),
                inputs_dir=case.inputs if case.inputs.is_dir() else None,
                include=include,
                step=working,
            )
    except actions.ReviewError as e:
        raise SystemExit(f"error: {e}") from e
    print(f"wrote {r.path}{' (encrypted)' if r.encrypted else ''}")
    print(f"bundle SHA-256 {r.sha256}")
    print(f"audit run {r.run_id}; audit log {r.audit_entries} entries, last hash {r.last_hash}")
    if not _say_left_out(r.left_out):
        return 0
    print("The bundle was written, with that said in its report.", file=sys.stderr)
    return WRITTEN_WITH_A_CLAIM_LEFT_OUT


def cmd_verify_bundle(a: argparse.Namespace) -> int:
    from core.bundle import sealed
    from core.bundle.verify import FAIL, NOTE, PASS, outcome, verify_bundle

    try:
        encrypted = sealed.is_sealed_file(a.bundle)
    except OSError:
        encrypted = False  # verify_bundle reports why it cannot be read
    passphrase = _ask("Bundle passphrase: ") if encrypted else None
    with _Working("Checking the bundle (a large phone takes a few minutes)"):
        findings = verify_bundle(a.bundle, a.inputs, passphrase)
    for level, title in ((PASS, "VERIFIED"), (NOTE, "NOT VERIFIED"), (FAIL, "FAILED")):
        rows = [f for f in findings if f.level == level]
        if rows:
            print(f"{title}:")
            for f in rows:
                print(f"  {f.check}: {f.detail}")
    code, line = outcome(findings)
    print(line)
    return code


def cmd_verify_log(a: argparse.Namespace) -> int:
    try:
        audit_log.require_intact(_open(a.db, review=False), audit_log.anchors_path(a.db))
    except audit_log.ChainBroken as err:
        print(f"audit log FAILED: {err.problem}")
        return 1
    print("audit log hash chain verified, and it holds every anchored entry")
    return 0


def cmd_activity(a: argparse.Namespace) -> int:
    """The examiner's activity trail (core/review/activity.py): every page view and logged
    expert action, with time on page, read from the verified audit log."""
    from datetime import UTC, datetime

    from core.review import activity

    if a.in_report is not None:
        if not a.by:
            print("--in-report needs --by expert:<name>", file=sys.stderr)
            return 2
        include = a.in_report == "on"
        changed = activity.set_in_report(_open(a.db), datetime.now(UTC), a.by, include)
        verb = "includes" if include else "leaves out"
        print(f"the report {verb} examiner activity{'' if changed else ' (no change)'}")
        return 0
    trail = activity.steps(_open(a.db))
    if a.claim:
        trail = [s for s in trail if s.claim_id == a.claim]
    if a.csv is not None:
        a.csv.write_text(activity.csv_text(trail), encoding="utf-8")
        print(f"wrote {a.csv} ({len(trail)} rows; nothing was sent)")
        return 0
    for s in trail:
        item = s.payload.get("id", "") if s.is_view else (s.evidence_id or s.claim_id or "")
        took = activity.duration(s.seconds, s.away) if s.is_view else ""
        print(f"{s.seq}  {s.at_utc}  {s.examiner}  {s.where}  {item}  {took}".rstrip())
    return 0


def cmd_flags(a: argparse.Namespace) -> int:
    from core.review import flags

    conn = _open(a.db)
    if a.action == "export":
        if a.out is None:
            print("export needs --out", file=sys.stderr)
            return 2
        a.out.write_text(flags.summary_json(conn, a.pilot or ""), encoding="utf-8")
        print(f"wrote {a.out} (redacted: counts, labels and versions only; nothing was sent)")
        return 0
    for f in flags.flags(conn):
        state = "active" if f.active else f"withdrawn by {f.withdrawn_by}"
        print(f"{f.id}  {f.kind}  {f.claim_id}  {f.evidence_id or ''}  {state}")
    return 0


def cmd_flag_log(a: argparse.Namespace) -> int:
    import json

    from core.review import flags

    summaries = [json.loads(path.read_text(encoding="utf-8")) for path in a.summaries]
    text = flags.error_log_markdown(flags.error_log(summaries))
    if a.out:
        a.out.write_text(text, encoding="utf-8")
        print(f"wrote {a.out}")
    else:
        print(text, end="")
    return 0


def cmd_redecide(a: argparse.Namespace) -> int:
    from core.review.redecide import redecide

    conn = _open(a.db)
    try:
        result = redecide(conn, a.by)
    except InvariantViolation as e:
        print(f"redecide stopped, nothing was stored: {e}", file=sys.stderr)
        return 1
    tally: dict[str, int] = {}
    for d in result.decisions:
        tally[d.verdict.value] = tally.get(d.verdict.value, 0) + 1
    print(f"{result.run_id} (rules only, evidence from {result.from_run}): {tally}")
    if result.older_checks:
        print(f"  {result.older_checks}")
    for cid, why in sorted(result.skipped.items()):
        print(f"  {cid}: {why}")
    return 0


PORT_TRIES = 10  # ports after the asked one tried when another program holds it


def _in_use(e: OSError) -> bool:
    import errno

    return e.errno in (errno.EADDRINUSE, getattr(errno, "WSAEADDRINUSE", errno.EADDRINUSE))


def _mabillon_on(port: int) -> bool:
    """Whether a Mabillon screen answers on 127.0.0.1:port. A HEAD request, which the screen
    does not handle, so it is answered before any page runs and nothing is logged in a case."""
    import http.client

    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("HEAD", "/")
        return (conn.getresponse().getheader("Server") or "").startswith("Mabillon")
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def _bind(port: int, make):  # noqa: ANN001, ANN202
    """Open the screen on `port`, or, when the port is taken, on the next free one of the
    PORT_TRIES after it, with a line saying why. A Mabillon already on the port is never reused:
    it may hold another case, folder or examiner, or a demo case a reset has just replaced."""
    try:
        return make(port), ""
    except OSError as e:
        if not _in_use(e):
            raise SystemExit(f"cannot open port {port} on 127.0.0.1 ({e})") from e
    holder = (
        "another Mabillon (stop it with Ctrl+C in its window)"
        if _mabillon_on(port)
        else "another program"
    )
    for other in range(port + 1, port + 1 + PORT_TRIES):
        try:
            return make(other), f"Port {port} is used by {holder}; using {other}."
        except OSError as e:
            if not _in_use(e):
                raise SystemExit(f"cannot open port {other} on 127.0.0.1 ({e})") from e
    raise SystemExit(
        f"ports {port} to {port + PORT_TRIES} are all in use on 127.0.0.1; choose a free one "
        "with --port"
    )


def _open_in_browser(link: str) -> bool:
    """False when no browser could be started (webbrowser.open says so)."""
    import webbrowser

    return webbrowser.open(link)


def _open_url(url: str) -> bool:
    """The system browser, for the sign-in page: never Mabillon's own window, which keeps no
    cookies or sign-ins between launches."""
    import webbrowser

    return webbrowser.open(url)


def _signin_for(port: int) -> object:
    """Sign-in for the screen on this port, with the one license client (account/client.py)."""
    from account.client import Client
    from account.session import SignIn
    from core import build

    version = build.release()
    return SignIn(port, version, Client(version), _open_url)


def cmd_license(a: argparse.Namespace) -> int:
    """`mabillon license status | import FILE | sign-out`: the license on this computer."""
    import account
    from account import license as lic

    if not account.SIGNIN_ON:
        print("Sign-in is not turned on in this Mabillon, so nothing needs a license.")
        return 0
    if a.action == "import":
        if a.file is None:
            raise SystemExit("name the license file: mabillon license import <file>")
        try:
            stored = lic.read_license_file(a.file.read_bytes())
        except OSError as e:
            raise SystemExit(f"cannot read {a.file}: {e}") from e
        except lic.BadLicense as e:
            raise SystemExit(f"not used: {e}") from e
        lic.save(stored)
    elif a.action == "sign-out":
        signin = _signin_for(0)
        print(signin.sign_out())  # type: ignore[attr-defined]
        return 0
    print(lic.status(lic.load()).message)
    return 0


def _stop(signum: int, frame: object) -> None:
    raise KeyboardInterrupt


def _stop_on_signals() -> dict[int, object]:
    """Closing the Terminal window (SIGHUP) or a stop request (SIGTERM) ends `serve` like Ctrl+C,
    so it closes cleanly and removes its screen key file. Returns the handlers it replaced.
    A running audit's thread is a daemon: it stops with the process, as before."""
    import signal

    old: dict[int, object] = {}
    for name in ("SIGTERM", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is not None:
            old[sig] = signal.signal(sig, _stop)
    return old


def cmd_serve(a: argparse.Namespace) -> int:
    from core.casework.cases import cases_home
    from ui import screen_key
    from ui.server import launch_url, make_server

    home = None
    if a.db is not None:
        if not a.db.exists():
            raise SystemExit(f"no case database at {a.db}; run `init` first")
    else:
        home = a.cases or cases_home()
        home.mkdir(parents=True, exist_ok=True)
    remembered = paths.settings_file("reviewer.json")  # the examiner's name, between launches
    import account

    signin_for = _signin_for if account.SIGNIN_ON else None  # off: no sign-in, as before
    server, note = _bind(
        a.port,
        lambda port: make_server(
            a.db, port, a.expert, home=home, name_file=remembered, signin_for=signin_for
        ),
    )
    if note:
        print(note)
    key = server.key  # type: ignore[attr-defined]
    try:
        screen_key.write_key(key)
    except OSError as e:  # the screen still works from the printed link
        print(f"(could not save the screen key in {screen_key.key_dir()}: {e})", file=sys.stderr)
    where = f"case {a.db}" if a.db is not None else f"cases in {home}"
    if getattr(a, "window", False):
        return _serve_in_window(server, key, where)
    print(f"Mabillon: {launch_url(server)}")
    print(f"  ({where}; this computer only; Ctrl+C stops it)")
    print("This link opens the screen; it changes each time Mabillon starts. Keep it private.")
    print("A running audit stops when this does; its finished claims are kept and resume later.")
    if a.open:
        _open_in_browser(launch_url(server))
    _serve_until_stopped(server, key)
    return 0


def _serve_until_stopped(server: HTTPServer, key: ScreenKey) -> None:
    """Serve until Ctrl+C, SIGTERM or SIGHUP, then close and remove the screen key file."""
    import signal

    from ui import screen_key

    replaced = _stop_on_signals()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        screen_key.remove_key(key)
        for sig, handler in replaced.items():
            signal.signal(sig, handler)  # type: ignore[arg-type]


def _serve_in_window(server: HTTPServer, key: ScreenKey, where: str) -> int:
    """Serve on a background thread and show the screen in Mabillon's own window (ui/window.py)
    until the expert closes it; then stop. With no window possible, the browser instead."""
    import threading

    from ui import downloads, screen_key, window
    from ui.server import launch_url
    from ui.server import url as _url

    app = server.app  # type: ignore[attr-defined]
    handler = server.RequestHandlerClass
    handler.download_folder = downloads.downloads_folder()  # type: ignore[attr-defined]
    threading.Thread(target=server.serve_forever, name="mabillon-screen", daemon=True).start()

    def audit_running() -> bool:
        job = app.jobs.current
        return job is not None and job.running

    print(f"Mabillon: opening its own window ({where}). Closing the window stops it.")
    shown = window.show(launch_url(server), audit_running)
    server.shutdown()  # waits for the background thread's loop to end
    if shown:
        server.server_close()
        screen_key.remove_key(key)
        return 0
    # No window here: the browser, as `serve --open`, with downloads left to the browser.
    handler.download_folder = None  # type: ignore[attr-defined]
    if _no_console_on_windows():
        # A Start-menu shortcut (pythonw) has no console to stop a browser screen from, so start
        # again in a console window of its own: closing it, or Ctrl+C, stops Mabillon, as before.
        server.server_close()
        screen_key.remove_key(key)
        if _restart_in_console():
            print("No window here: Mabillon started again in a console window, in the browser.")
            return 0
        print("No window here, and no console could be opened to run it in the browser.")
        return 1
    # The Mac and Windows apps keep what Mabillon prints in Mabillon.log, so the address shown
    # carries no key; the browser gets the keyed link. The keyed link is printed only to a
    # terminal (serve --window run by hand), or when no browser could be started.
    print(f"Opening it in your browser instead ({_url(server)}).")
    print("Ctrl+C stops it.")
    opened = _open_in_browser(launch_url(server))
    if opened is False or sys.stdout.isatty():
        print(f"If no browser opened, this link opens the screen: {launch_url(server)}")
    _serve_until_stopped(server, key)
    return 0


def cmd_encrypt(a: argparse.Namespace) -> int:
    from core.casework import protect
    from core.casework.cases import Case

    if not a.db.exists():
        raise SystemExit(f"no case database at {a.db}")
    case = Case(a.db)
    st = protect.state(case)
    if st == "encrypted":
        raise SystemExit(f"{a.db} is already encrypted")
    if st == "plain":  # a blocked case is refused before any passphrase is asked for
        _check_log(a.db)
    if st == "partial":
        print("This case's encryption did not finish; this finishes it.")
        secret, again = _ask("Passphrase chosen then, or the recovery key: "), None
    else:
        print("Encrypting the database and the copies of the case's files. This cannot be undone.")
        secret = _ask("New passphrase (at least 12 characters): ")
        again = _ask("The passphrase again: ")
    done = protect.encrypt_case(case, secret, a.by, again=again)
    print(f"encrypted {a.db}: database {'now' if done.database else 'already'} encrypted, "
          f"{done.files} copied file(s) encrypted")  # fmt: skip
    print()
    print(f"Recovery key: {done.recovery_key}")
    print("Write it down now and keep it away from this computer. It opens the case if the")
    print("passphrase is lost. Mabillon shows it only this once and keeps no copy.")
    protect.recovery_pending(case, False)  # printed: the expert has it (or can make another)
    return 0


def cmd_backup(a: argparse.Namespace) -> int:
    from core.casework import backup
    from core.casework.cases import Case

    if not a.db.exists():
        raise SystemExit(f"no case database at {a.db}")
    _unlock(a.db)
    done = backup.back_up(Case(a.db), a.by, root=a.to)
    print(f"backed up to {done.folder}: {done.files} file(s), {done.bytes:,} bytes, verified")
    print("It opens with the same passphrase. Copy that folder to a drive kept off this computer.")
    return 0


def cmd_recovery_key(a: argparse.Namespace) -> int:
    from core.casework import protect
    from core.casework.cases import Case

    if not a.db.exists():
        raise SystemExit(f"no case database at {a.db}")
    secret = _ask("Passphrase: ")
    key = protect.new_recovery_key(Case(a.db), secret, a.by)
    print(f"New recovery key: {key}")
    print("Write it down now and keep it away from this computer. The old recovery key no")
    print("longer opens the case. Mabillon shows this one only now and keeps no copy.")
    protect.recovery_pending(Case(a.db), False)
    return 0


def cmd_passphrase(a: argparse.Namespace) -> int:
    from core.casework import protect
    from core.casework.cases import Case

    current = _ask("Current passphrase or recovery key: ")
    new = _ask("New passphrase (at least 12 characters): ")
    again = _ask("The new passphrase again: ")
    protect.change_passphrase(Case(a.db), current, new, again, a.by)
    print("passphrase changed; the recovery key is the same as before")
    return 0


def cmd_model_check(a: argparse.Namespace) -> int:
    from core.casework.model_check import check_model

    result = check_model()
    for level, message in result.lines:
        print(f"{level:4}  {message}")
    print("model ready" if result.ok else "model NOT ready")
    return 0 if result.ok else 1


def cmd_bug_report(a: argparse.Namespace) -> int:
    """A bug report with no case data (core/support/bug_report.py), for the support address."""
    from core.casework import cases
    from core.llm import cloud as cloud_llm
    from core.support import bug_report

    case = conn = None
    if a.db is not None:
        case = cases.Case(Path(a.db))
        conn = _open(a.db, review=False)
    try:
        try:
            cloud_llm.load_config(case_db=None if case is None else case.db)
            key_ready = True
        except (cloud_llm.CloudConfigError, OSError):
            key_ready = False
        report = bug_report.build(case=case, conn=conn, cloud_key_ready=key_ready)
        try:
            text = bug_report.render(report, bug_report.sensitive_values(case, conn))
        except bug_report.NotClean as err:
            print(f"bug report withheld: {err}. Nothing was written.", file=sys.stderr)
            return 1
    finally:
        if conn is not None:
            conn.close()
    if a.out is None:
        sys.stdout.write(text)
    else:
        a.out.write_text(text, encoding="utf-8")
        print(f"bug report written to {a.out}. Read it, then email it to {report['support']}.")
    return 0


def cmd_demo(a: argparse.Namespace) -> int:
    try:
        from eval import demo
    except ModuleNotFoundError as err:  # the demo draws its synthetic PDFs with reportlab
        if err.name != "reportlab":
            raise
        print(
            "The demo needs reportlab to draw its synthetic documents. Install it with "
            "\"pip install -e '.[synthetic]'\" (the installers include it), then run "
            "mabillon demo again.",
            file=sys.stderr,
        )
        return 2

    root = demo.demo_root()
    if a.from_case is not None:
        snap = demo.save_snapshot(root, a.from_case)
        print(f"saved {a.from_case} as the demo; every reset restores it (copy in {snap})")
    elif a.scripted:
        demo.drop_snapshot(root)
    case, kind = demo.reset(root, paired=a.paired)
    what = {
        "snapshot": "a saved audit",
        "scripted-paired": "scripted labels, plus a UFDR of Item 1 for the Selection tab's paired"
        " audit; see docs/demo.md",
    }.get(kind, "scripted labels, no model; see docs/demo.md")
    print(f"demo case ready: {case.name} ({what}): {demo.summary(case)}")
    if a.build_only:
        return 0
    return cmd_serve(
        argparse.Namespace(
            db=None,
            cases=demo.cases_dir(root),
            port=a.port,
            expert=a.expert,
            open=not a.no_open,
            window=a.window,
        )
    )


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mabillon", description="Mabillon: audit claims about phone data."
    )
    sub = p.add_subparsers(dest="command", required=True)

    def add(name: str, fn, help_: str) -> argparse.ArgumentParser:  # noqa: ANN001
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("--db", type=Path, required=True)
        sp.set_defaults(fn=fn)
        return sp

    add("init", cmd_init, "create a case database")
    sp = add(
        "import",
        cmd_import,
        "import a phone report: Cellebrite (.xlsx, .pdf, .ufdr/.zip) or Magnet AXIOM (.xml, .xlsx)",
    )
    sp.add_argument("--report", type=Path, required=True)
    sp.add_argument("--source-id")
    sp.add_argument(
        "--date-order",
        choices=("mdy", "dmy"),
        help="the report's date order (month or day first), when the report does not decide it",
    )
    sp = sub.add_parser(
        "ufdr-check", help="check Mabillon's UFDR import against the package's own report.xml"
    )
    sp.set_defaults(fn=cmd_ufdr_check)
    sp.add_argument("--package", type=Path, required=True, help="the .ufdr (or .zip) file")
    sp.add_argument("--out", type=Path, required=True, help="an empty folder for the results")
    sp.add_argument("--sample", type=int, default=20, help="records per kind to compare in Reader")
    sp.add_argument("--date-order", choices=("mdy", "dmy"))
    sp = add("govdoc", cmd_govdoc, "import the government document (PDF)")
    sp.add_argument("--pdf", type=Path, required=True)

    sp = add("claims", cmd_claims, "list, add or review claims")
    sp.add_argument("action", choices=("list", "add", "set", "propose"))
    sp.add_argument("--id")
    sp.add_argument("--paragraph")
    sp.add_argument(
        "--only", action="append", help="propose: limit to this paragraph id (repeatable)"
    )
    sp.add_argument("--type", choices=[t.value for t in ClaimType])
    sp.add_argument("--text")
    sp.add_argument("--status", choices=("accepted", "edited", "removed"))
    sp.add_argument("--by")

    sp = add("stipulate", cmd_stipulate, "stipulate who used a device")
    sp.add_argument("--device", required=True)
    sp.add_argument("--person", required=True)
    who = sp.add_mutually_exclusive_group()
    who.add_argument(
        "--same-as", metavar="PERSON_ID", help="the person is this one, already named in the case"
    )
    who.add_argument(
        "--another-person", action="store_true", help="the person is somebody new to the case"
    )
    sp.add_argument("--by", required=True)

    sp = add(
        "set-device-zone",
        cmd_set_device_zone,
        "give the time zone of a phone whose extraction records none",
    )
    sp.add_argument("--device", required=True)
    sp.add_argument("--zone", required=True, help="a place name, such as America/New_York")
    sp.add_argument("--by", required=True)

    sp = add("name-device", cmd_name_device, "record the document's names for a device")
    sp.add_argument("--device", required=True)
    sp.add_argument(
        "--name", action="append", help="as the document writes it (repeatable; none clears)"
    )
    sp.add_argument("--by", required=True)

    sp = add(
        "name-account", cmd_name_account, "record the document's names for a number or account"
    )
    sp.add_argument("--identifier", required=True, help="the number or id, as the data holds it")
    sp.add_argument(
        "--name", action="append", help="as the document writes it (repeatable; none clears)"
    )
    sp.add_argument("--by", required=True)

    sp = add("audit", cmd_audit, "run the audit pipeline")
    sp.add_argument("--fake", action="store_true", help="test run with eval stand-ins")
    sp.add_argument(
        "--ai-review",
        action="store_true",
        help="also run the AI reviewer, a sorting aid that decides nothing",
    )
    sp.add_argument(
        "--label-all",
        action="store_true",
        help="also label claims a failed core check already contradicts (more model calls)",
    )
    sp.add_argument(
        "--challenge",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="look for what undercuts claims close to supported; stores only doubt (on by "
        "default, more model calls; --no-challenge skips it)",
    )

    sp = add("evidence", cmd_evidence, "accept, dismiss or reopen an evidence item")
    sp.add_argument("--id", required=True)
    sp.add_argument("--status", choices=("accepted", "dismissed", "open"), required=True)
    sp.add_argument("--reason", required=True)
    sp.add_argument("--by", required=True)

    sp = add(
        "acknowledge",
        cmd_acknowledge,
        "acknowledge an evidence item's withheld model rationale (needed before the verdict)",
    )
    sp.add_argument("--id", required=True)
    sp.add_argument("--by", required=True)

    sp = add("verdict", cmd_verdict, "confirm or override a verdict")
    sp.add_argument("--claim", required=True)
    g = sp.add_mutually_exclusive_group(required=True)
    g.add_argument("--confirm", action="store_true")
    g.add_argument("--set", choices=[v.value for v in Verdict])
    sp.add_argument("--note")
    sp.add_argument("--by", required=True)

    sp = add("report", cmd_report, "write the HTML claims report")
    sp.add_argument("--out", type=Path, required=True)
    add("verify-log", cmd_verify_log, "verify the audit log hash chain")
    sp = add("activity", cmd_activity, "show or export the examiner's activity trail")
    sp.add_argument("--claim", help="only steps on this claim")
    sp.add_argument("--csv", type=Path, help="write the whole trail as CSV here")
    sp.add_argument(
        "--in-report",
        choices=("on", "off"),
        help="put the activity table in this case's report, or leave it out (off by default)",
    )
    sp.add_argument("--by", help="with --in-report: expert:<name>, recorded in the audit log")
    sp = add(
        "export-bundle",
        cmd_export_bundle,
        "write the case's reproducibility bundle (the examiner's choice, on counsel's advice)",
    )
    sp.add_argument("--out", type=Path, required=True, help="a new file (a .zip)")
    sp.add_argument(
        "--by",
        required=True,
        help='who exports it: "expert:<your name>" (a plain name is taken as yours)',
    )
    sp.add_argument(
        "--include",
        default="",
        help="parts to add to what the verdicts rest on, comma separated: dismissed, irrelevant, "
        "prompts, records, history, feedback, activity; or all (the whole case)",
    )
    sp.add_argument(
        "--confirm-counsel-reviewed",
        action="store_true",
        help="confirm counsel reviewed what the bundle holds; without it nothing is written",
    )
    sp = sub.add_parser(
        "verify-bundle", help="check a reproducibility bundle offline; re-derives every verdict"
    )
    sp.set_defaults(fn=cmd_verify_bundle)
    sp.add_argument("bundle", type=Path, help="the bundle .zip")
    sp.add_argument("--inputs", type=Path, help="a folder holding the original input files")

    sp = add("flags", cmd_flags, "list expert flags, or export the redacted flag summary")
    sp.add_argument("action", choices=("list", "export"))
    sp.add_argument("--out", type=Path, help="export: where to write the summary (.json)")
    sp.add_argument("--pilot", help="export: the pilot's name, as you want it in the error log")
    sp = sub.add_parser(
        "flag-log", help="combine redacted flag summaries into the per-pilot error log"
    )
    sp.set_defaults(fn=cmd_flag_log)
    sp.add_argument("summaries", type=Path, nargs="+", help="flag summary .json files")
    sp.add_argument("--out", type=Path, help="write Markdown here instead of printing it")

    sp = add("redecide", cmd_redecide, "re-run the verdict rules after expert review (no model)")
    sp.add_argument("--by", required=True)

    sp = add("encrypt", cmd_encrypt, "encrypt a case's database and copied files (one way)")
    sp.add_argument("--by", required=True)
    sp = add("passphrase", cmd_passphrase, "change an encrypted case's passphrase")
    sp.add_argument("--by", required=True)
    sp = add("backup", cmd_backup, "copy a case folder to a new, verified backup folder")
    sp.add_argument("--by", required=True)
    sp.add_argument(
        "--to", type=Path, help="the folder to make the backup in (default ~/Mabillon/backups)"
    )
    sp = add("recovery-key", cmd_recovery_key, "make a new recovery key for an encrypted case")
    sp.add_argument("--by", required=True)

    sp = sub.add_parser("serve", help="open the expert's screen on this computer")
    sp.set_defaults(fn=cmd_serve)
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--db", type=Path, help="one case database")
    g.add_argument(
        "--cases",
        type=Path,
        help="the cases folder (default ~/Mabillon/cases, or ~/Baker/cases if only that exists)",
    )
    sp.add_argument("--port", type=int, default=8765)
    sp.add_argument("--expert", help="your name, recorded with every decision")
    sp.add_argument("--open", action="store_true", help="open it in the default browser")
    sp.add_argument(
        "--window", action="store_true", help="open it in Mabillon's own window (the app)"
    )
    sp = sub.add_parser("license", help="the Mabillon license on this computer")
    sp.set_defaults(fn=cmd_license)
    sp.add_argument("action", choices=["status", "import", "sign-out"])
    sp.add_argument("file", type=Path, nargs="?", help="the license file, for import")
    sp = sub.add_parser("model-check", help="check the local model before a first audit")
    sp.set_defaults(fn=cmd_model_check)
    sp = sub.add_parser("bug-report", help="write a bug report that holds no case data")
    sp.set_defaults(fn=cmd_bug_report)
    sp.add_argument("--db", type=Path, help="also describe this case (counts and states only)")
    sp.add_argument("--out", type=Path, help="write it to this file (default: print it)")
    sp = sub.add_parser("demo", help="reset the synthetic demo case and open it")
    sp.set_defaults(fn=cmd_demo)
    sp.add_argument("--port", type=int, default=8766, help="default 8766, beside a real `serve`")
    sp.add_argument("--expert", help="the name recorded with decisions made during the demo")
    sp.add_argument("--no-open", action="store_true", help="do not open the browser")
    sp.add_argument(
        "--window", action="store_true", help="open it in Mabillon's own window (the app)"
    )
    sp.add_argument("--build-only", action="store_true", help="reset the case, do not serve it")
    g = sp.add_mutually_exclusive_group()
    g.add_argument(
        "--from-case", type=Path, help="save this finished synthetic case01 audit as the demo"
    )
    g.add_argument("--scripted", action="store_true", help="forget a saved audit; use the script")
    g.add_argument(
        "--paired",
        action="store_true",
        help="scripted demo plus a UFDR of Item 1, to show what the curated report left out",
    )
    return p


_NO_CONSOLE = False  # set when started with no console (pythonw: the Windows shortcuts)


def _no_console_on_windows() -> bool:
    return _NO_CONSOLE and sys.platform == "win32"


def _restart_in_console() -> bool:
    """Start this same command again, without --window, under python.exe in a new console window
    (serve also opens the browser). False when that cannot be done."""
    import subprocess

    exe = Path(sys.executable).with_name("python.exe")
    if not exe.exists():
        return False
    args = [arg for arg in sys.argv[1:] if arg != "--window"]
    if args[:1] == ["serve"] and "--open" not in args:
        args.append("--open")
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x10)
    try:
        # this same command, from its own arguments
        subprocess.Popen([str(exe), "-X", "utf8", "-m", "cli", *args], creationflags=flags)  # noqa: S603
    except OSError:
        return False
    return True


def _log_when_no_console() -> None:
    """pythonw (the Windows Start-menu shortcuts) runs Mabillon with no console, so sys.stdout and
    sys.stderr are None and anything that writes to them, such as the screen's request log, would
    fail. Write them to this account's own log file instead."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    import os

    global _NO_CONSOLE
    _NO_CONSOLE = True

    base = os.environ.get("LOCALAPPDATA")
    folder = Path(base) / "Mabillon" if base else Path.home() / ".mabillon"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        log = open(folder / "Mabillon.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    except OSError:
        log = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stdout is None:
        sys.stdout = log
    if sys.stderr is None:
        sys.stderr = log


def main(argv: list[str] | None = None) -> int:
    _log_when_no_console()
    a = parser().parse_args(argv)
    try:
        return a.fn(a)
    except (actions.ReviewError, CaseLocked, audit_log.ChainBroken) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except OperationalError as e:
        if "is locked" not in str(e):
            raise
        print("error: the case database is busy (is an audit running?); try again", file=sys.stderr)
        return 2
    except pipeline.StoredVerdictInvalid as e:  # an old override's row: `redecide` replaces it
        print(f"error: {e} (mabillon redecide --db <case.db> --by expert:<name>)", file=sys.stderr)
        return 2


def baker_alias() -> int:
    """The `baker` command, Mabillon's name in development: kept for a release so scripts, the
    Desktop launchers and older notes keep working."""
    print(
        "note: `baker` is now `mabillon`; the old name will go in a later release", file=sys.stderr
    )
    return main()


if __name__ == "__main__":
    sys.exit(main())
