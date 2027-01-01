"""Background work started from the review screen: the audit, claim proposal, the model check.

One job at a time per screen. A job runs in its own thread with its own database connection, so
the screen stays usable: the expert can review finished claims while the audit labels the rest
(core/pipeline.py writes each claim in one short transaction after its model work, and keeps
run_claims current for the progress page).

The audit job:
- runs the model check first (core/casework/model_check.py) and stops with its plain message if
  the model is missing, is not the pinned file, or does not fit in memory;
- runs the claims in the expert's order and keeps the computer awake (core/casework/awake.py);
- stops between claims when the expert presses Stop (the run is stored as stopped);
- on a later start, resumes: claims finished before reuse their stored model outputs.

Time estimates are rough and say so: model calls per claim from synthetic case01 times the
seconds per call measured on this computer (stored in ~/.mabillon/speed.json after each audit), or,
before any measurement, the 43 s per call measured on a 24 GB Mac with the 14B model.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from core import encryption, paths, pipeline
from core.audit._llm_json import CloudPaused, ModelUnavailable
from core.audit._local_model import ModelConfigError
from core.audit.invariants import InvariantViolation
from core.casework.awake import keep_awake
from core.casework.model_check import ModelCheck
from core.db import connect_existing
from core.review.actions import ReviewError
from core.support import errors as support_errors

if TYPE_CHECKING:
    from core.claims.whole.job import WholeReader

DEFAULT_SECONDS_PER_CALL = 43.0  # Qwen3-14B Q4 on a 24 GB Mac (Wave 3, PR #28)
# Opus 5.5 at medium effort on case01: 493 calls in 1,558 s (cloud bench 2026-10-14c).
CLOUD_SECONDS_PER_CALL = 3.2
# how the note of an audit begins that stopped because its case closed (ui/app.py `_shut`)
CASE_CLOSED = "stopped because the case closed"
CALLS_PER_CLAIM = 25  # synthetic case01 after PR #29: 495 model calls for 20 claims
SPEED_FILE = paths.settings_file("speed.json")
MIN_CALLS_TO_MEASURE = 5

ComponentsFor = Callable[..., pipeline.Components]  # (conn, ai_review) -> Components
ExtractorFor = Callable[..., object]  # (conn) -> LocalClaimExtractor
ModelCheckFn = Callable[..., ModelCheck]  # (progress=...) -> ModelCheck


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Job:
    kind: str  # audit | propose | model_check
    db: Path
    started_at: datetime = field(default_factory=_now)
    state: str = "running"  # running | done | failed | stopped
    message: str = ""
    done: int = 0
    total: int = 0
    stage: str = ""  # what a proposal that reads a document whole is doing now
    awake: str = ""
    finished_at: datetime | None = None
    check: ModelCheck | None = None
    hashed: tuple[int, int] | None = None  # model check: bytes hashed of total
    components: pipeline.Components | None = None
    cloud: bool = False  # an audit's labels or a proposal's claims come from the cloud model
    stop: threading.Event = field(default_factory=threading.Event)
    closed: bool = False  # the case closed while this ran, so nothing it read may stay in memory
    # why, when nobody pressed Stop (CASE_CLOSED): the audit log names the examiner otherwise
    stopped: str = ""

    @property
    def running(self) -> bool:
        return self.state == "running"

    def end(self, state: str, message: str) -> None:
        self.message = message
        self.finished_at = _now()
        self.state = state

    def seconds_per_call(self) -> float | None:
        """Mean seconds per new model call in this job so far, once a few calls are made."""
        comps = self.components  # read once: a finished job drops it
        return None if comps is None else measured_seconds(comps)


class Jobs:
    """At most one running job. The last job stays readable after it ends."""

    def __init__(self) -> None:
        self.current: Job | None = None
        self._lock = threading.Lock()

    def busy(self) -> bool:
        return self.current is not None and self.current.running

    def start(self, job: Job, target: Callable[[Job], None]) -> Job:
        with self._lock:
            if self.busy():
                raise ReviewError(f"wait for the {_KIND[self.current.kind]} to finish")  # type: ignore[union-attr]
            self.current = job

        def run() -> None:
            try:
                target(job)
            except BaseException as e:  # noqa: BLE001 - a job never takes the screen down
                support_errors.note(job.kind, e)  # type and Mabillon frames only, for a bug report
                if job.running:
                    job.end("failed", f"Stopped on an unexpected error ({type(e).__name__}: {e}).")
            finally:
                if job.running:
                    job.end("done", job.message or "Finished.")

        threading.Thread(target=run, name=f"baker-{job.kind}", daemon=True).start()
        return job


_KIND = {"audit": "audit", "propose": "claim proposal", "model_check": "model check"}


# ---------------------------------------------------------------- estimates


def _new_call_seconds(c: pipeline.Components, local_only: bool = False) -> list[float]:
    ports = {
        id(p): p for p in (getattr(x, "model", None) for x in (c.labeler, c.reviewer, *c.recorders))
    }
    return [
        float(getattr(s, "seconds", 0.0))
        for p in ports.values()
        if isinstance(getattr(p, "stats", None), list)
        for s in p.stats
        if not getattr(s, "reused", False)
        and (not local_only or getattr(s, "where", "local") == "local")
    ]


def measured_seconds(c: pipeline.Components) -> float | None:
    """Mean seconds per new model call so far, once there are enough calls to say."""
    secs = _new_call_seconds(c)
    return sum(secs) / len(secs) if len(secs) >= MIN_CALLS_TO_MEASURE else None


def seconds_per_call(speed_file: Path = SPEED_FILE) -> tuple[float, str]:
    """(seconds per model call, where the number comes from)."""
    try:
        data = json.loads(speed_file.read_text(encoding="utf-8"))
        spc = float(data["seconds_per_call"])
        if spc > 0:
            return spc, (
                f"measured on this computer ({data.get('calls', '?')} calls, "
                f"{str(data.get('measured_at_utc', ''))[:10]})"
            )
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return DEFAULT_SECONDS_PER_CALL, "measured on a 24 GB Mac with the 14B model; not this computer"


def record_speed(c: pipeline.Components, speed_file: Path = SPEED_FILE) -> None:
    """The local model's measured speed, for later estimates. Cloud calls are not counted."""
    secs = _new_call_seconds(c, local_only=True)
    if len(secs) < MIN_CALLS_TO_MEASURE:
        return
    try:
        speed_file.parent.mkdir(parents=True, exist_ok=True)
        speed_file.write_text(
            json.dumps(
                {
                    "seconds_per_call": round(sum(secs) / len(secs), 2),
                    "calls": len(secs),
                    "measured_at_utc": _now().isoformat().replace("+00:00", "Z"),
                }
            ),
            encoding="utf-8",
        )
    except OSError:
        pass


def estimate_seconds(claims: int, spc: float, cloud_spc: float | None = None) -> float:
    """spc is the local model's seconds per call. With cloud_spc every call runs at the cloud
    rate, because a cloud case runs every model job on the cloud model."""
    return claims * CALLS_PER_CLAIM * (spc if cloud_spc is None else cloud_spc)


def duration(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        return f"about {minutes} min"
    h, m = divmod(minutes, 60)
    return f"about {h} h {m:02d} min"


# ---------------------------------------------------------------- jobs


def _open(db: Path):  # -> sqlite3.Connection
    conn = connect_existing(db)
    conn.execute("PRAGMA busy_timeout = 30000")  # the screen may be saving a decision
    return conn


def audit_job(
    *,
    actor: str,
    order: Sequence[str],
    components_for: ComponentsFor,
    model_check: ModelCheckFn | None,
    ai_review: bool = False,
    label_all: bool = False,
    cloud_opt_in: bool = False,
    challenge: bool = True,
) -> Callable[[Job], None]:
    """cloud_opt_in: every model step of the case runs on the cloud model. The screen then
    passes no model_check, since no local model is loaded."""

    def run(job: Job) -> None:
        conn = _open(job.db)
        try:
            pipeline.mark_stale_runs_stopped(conn)
            job.total = len(order)
            if model_check is not None:
                job.message = "Checking the model."

                def hashed(done: int, total: int) -> None:
                    job.hashed = (done, total)

                job.check = model_check(progress=hashed)
                if not job.check.ok:
                    job.end("failed", f"The audit did not start. {job.check.summary}")
                    return
            comps = components_for(conn, ai_review)
            comps.label_settled = label_all
            comps.challenge = challenge
            job.components = comps

            def progress(done: int, total: int, d: object) -> None:
                job.done = done
                if job.stop.is_set() and done < total:
                    why = job.stopped or f"stopped by {actor}"
                    raise pipeline.RunStopped(f"{why} after {done} of {total} claims")

            with keep_awake() as how:
                job.awake = how
                job.message = "Labeling."
                result = pipeline.run_audit(
                    conn,
                    comps,
                    claim_ids=list(order),
                    progress=progress,
                    config={"started_from": "review screen", "started_by": actor},
                )
            record_speed(comps)
            tally: dict[str, int] = {}
            for d in result.decisions:
                tally[d.verdict.value] = tally.get(d.verdict.value, 0) + 1
            words = ", ".join(f"{n} {v}" for v, n in sorted(tally.items()))
            job.end(
                "done",
                f"The audit finished all {len(result.decisions)} claims ({words}). Review them in "
                "the claims queue; no claim is supported until you accept its key evidence.",
            )
        except pipeline.RunStopped:
            job.end(
                "stopped",
                f"Stopped after {job.done} of {job.total} claims. Finished claims keep their "
                "work; resume to label the rest.",
            )
        except CloudPaused as e:
            job.end(
                "stopped",
                f"Paused after {job.done} of {job.total} claims: {e}. No claim was labeled by "
                "another model. Resume to try the cloud model again, or turn cloud AI off for "
                "this case in Setup and run the audit again to label the whole case locally.",
            )
        except (pipeline.ComponentsMissing, ModelConfigError) as e:
            support_errors.note("audit", e)
            job.end("failed", f"The audit did not start: {e}.")
        except (InvariantViolation, ModelUnavailable) as e:
            support_errors.note("audit", e)
            job.end(
                "failed",
                f"The audit stopped after {job.done} of {job.total} claims: {e}. Finished claims "
                "keep their work; resume to label the rest.",
            )
        finally:
            conn.close()
            job.components = None  # they hold the prompts sent, and on the cloud the API key
            if job.closed:
                encryption.forget_kept()

    return run


NO_DAYS = (
    " The AI did not say which day the undated paragraphs are about, so claims from them give"
    " no date: add it where the document does."
)
LONG_DAYS = (
    " The document is too long for the AI to read at once, so it was not asked which day the"
    " undated paragraphs are about. Claims from them give no date: add it where the document does."
)
NO_LINKS = (
    " The AI did not say what words such as \u201cthe same number\u201d point back to, so"
    " claims that use them say no more than their own paragraph does."
)


def propose_job(*, extractor_for: ExtractorFor) -> Callable[[Job], None]:
    """The case's model proposes claims, one paragraph per transaction, so a stop keeps what is
    done and starting again skips paragraphs that already have claims."""

    def run(job: Job) -> None:
        from core.audit._llm_json import PromptMissingError
        from core.audit.assumption_filler import forget_names
        from core.claims.left_out import repeats_a_kept_claim
        from core.claims.propose import (
            has_claims,
            load_paragraphs,
            propose_claims,
            whole_document,
        )
        from core.ingest.pdf_page import no_claims_from, not_read

        conn = _open(job.db)
        try:
            every = load_paragraphs(conn)
            todo = [p for p in every if not has_claims(conn, p.id)]
            unread = f" {said}" if (said := no_claims_from(not_read(conn))) else ""
            job.total = len(todo)
            if not every:
                job.end("done", f"The document has no paragraph to read claims from.{unread}")
                return
            if not todo:
                job.end("done", f"Every paragraph already has claims; nothing to propose.{unread}")
                return
            try:
                extractor = extractor_for(conn)
            except (ValueError, ModelConfigError, PromptMissingError) as e:
                support_errors.note("propose", e)
                job.end("failed", f"Claim proposal did not start: {e}.")
                return
            if (reader := getattr(extractor, "whole", None)) is not None:
                _read_whole(job, conn, reader, every, unread)
                return
            whole = whole_document(conn)
            proposed = dropped = cut = lost = 0
            no_days = long_days = no_links = False
            with keep_awake() as how:
                job.awake = how
                for p in todo:
                    if job.stop.is_set():
                        job.end(
                            "stopped",
                            f"Stopped after {job.done} of {job.total} paragraphs; {proposed} "
                            "claims proposed. Propose again to continue.",
                        )
                        return
                    r = propose_claims(conn, extractor, [p], whole=whole)  # type: ignore[arg-type]
                    proposed += len(r.claims)
                    unusable = sum(d.index is None for d in r.drops)
                    lost += unusable
                    dropped += sum(not repeats_a_kept_claim(d.reason) for d in r.drops) - unusable
                    cut += len(r.cut)
                    no_days |= r.days_failed and not r.days_too_long
                    long_days |= r.days_too_long
                    no_links |= r.links_failed
                    job.done += 1
            job.end(
                "done",
                _proposed(job, proposed, dropped, cut, lost)
                + (NO_DAYS if no_days else "")
                + (LONG_DAYS if long_days else "")
                + (NO_LINKS if no_links else "")
                + unread,
            )
        except ModelUnavailable as e:
            support_errors.note("propose", e)
            read = f"after {job.done:,} paragraph{'s' if job.done != 1 else ''}"
            if job.stage:
                read = "before the document was read to its end"
            go_on = " Its answers so far are kept: propose again to go on from there."
            job.end("failed", f"Claim proposal stopped {read}: {e}.{go_on if job.stage else ''}")
        finally:
            conn.close()
            forget_names()
            if job.closed:
                encryption.forget_kept()

    return run


def _read_whole(
    job: Job, conn: sqlite3.Connection, reader: WholeReader, every: list, unread: str
) -> None:
    """The proposal of a case whose documents are read whole (core/claims/whole/job.py): one
    transaction per document. Each answer is stored as it comes, so starting again after a stop
    goes on from there."""
    from core.claims.whole import job as whole

    docs = whole.to_read(conn, every)
    if not docs:
        job.end("done", f"The document has been read; nothing more to propose.{unread}")
        return
    claims = ask = lost = 0
    with keep_awake() as how:
        job.awake = how
        for n, paragraphs in enumerate(docs, 1):

            def tell(what: str, done: int, about: int, n: int = n) -> None:
                which = f"Document {n} of {len(docs)}: " if len(docs) > 1 else ""
                job.stage, job.done, job.total = f"{which}{what}", done, about

            try:
                r = whole.propose_document(
                    conn, reader, paragraphs, stopped=job.stop.is_set, tell=tell
                )
            except whole.Stopped:
                job.end(
                    "stopped",
                    "Stopped before the document was read to its end. Its answers so far are kept: "
                    "propose again to go on from there.",
                )
                return
            claims, ask, lost = claims + len(r.claims), ask + r.ask, lost + r.unread
    who = "Claude" if job.cloud else "The AI"
    what = "the whole document" if len(docs) == 1 else f"{len(docs):,} documents"
    found = f"{claims:,} claim{'' if claims == 1 else 's'}" if claims else "no claim"
    said = f"{who} read {what} and proposed {found}."
    if ask:
        one = ask == 1
        said += (
            f" {ask:,} place{' needs' if one else 's need'} your own reading: step 3 lists "
            f"{'it' if one else 'them'}."
        )
    if lost:
        said += (
            f" No usable answer came for {lost:,} paragraph{'' if lost == 1 else 's'}: propose "
            "again to read the document once more."
        )
    job.end("done", said + unread)


def _proposed(job: Job, claims: int, dropped: int, cut: int, lost: int) -> str:
    """ "Claude proposed 20 claims from 17 paragraphs."."""
    who = "Claude" if job.cloud else "The AI on this computer"
    read = f"{job.total:,} paragraph{'s' if job.total != 1 else ''}"
    said = (
        f"{who} proposed {claims:,} claim{'s' if claims != 1 else ''} from {read}."
        if claims
        else f"{who} read {read} and proposed no claim that passed its checks."
    )
    if dropped and claims:
        were = "was" if dropped == 1 else "were"
        said += (
            f" {dropped:,} more {were} left out by the claim checks: step 3 names each paragraph."
        )
    if lost:
        said += (
            f" The AI's answer for {lost:,} paragraph{'' if lost == 1 else 's'} could not be used, "
            f"so no claim came from {'it' if lost == 1 else 'them'}: step 3 names "
            f"{'it' if lost == 1 else 'them'}."
        )
    if cut:
        one = cut == 1
        said += (
            f" {cut:,} half sentence{' was' if one else 's were'} not sent to the AI, because "
            f"words may be missing where {'it starts or ends' if one else 'they start or end'}: "
            f"step 3 lists {'it' if one else 'them'}."
        )
    return said


def model_check_job(model_check: ModelCheckFn) -> Callable[[Job], None]:
    def run(job: Job) -> None:
        def hashed(done: int, total: int) -> None:
            job.hashed = (done, total)

        job.check = model_check(progress=hashed)
        job.end("done" if job.check.ok else "failed", job.check.summary)

    return run
