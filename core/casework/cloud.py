"""Whether a case's model steps run on the cloud model, decided per case.

Each case needs the expert's explicit choice before the app proposes claims or starts the audit
(chosen): Fast (the cloud model, the recommended choice at setup for an ordinary case, CLAUDE.md)
or on this computer. Nothing is pre-chosen and the attestation is never pre-ticked, since it is
the expert's statement. A case runs every model step (stance labels, assumption filling, claim
proposal, the AI reviewer and the testability step) on the cloud model (core/llm/cloud.py) only
when all of these hold. A case set to this computer runs on the local model; one set to the cloud
that misses one of them waits and says why, until that is fixed or the expert chooses this computer
(core/casework/cases.py where_ai_runs):
1. The expert attested, for this case, that its protective order allows cloud AI and that it
   concerns no sexual material or conduct involving a minor (ATTESTATION).
2. The expert did not mark the case as concerning sexual material or conduct involving a minor,
   or someone presented as one (CSAM_NOTE; child sexual abuse material included). Such material
   stays in the government's control (18 U.S.C. 3509(m)), and a provider that learns of apparent
   CSAM, enticement of a minor or child sex trafficking must report it to NCMEC (18 U.S.C.
   2258A), so a marked case never uses cloud, whatever (1) says.
3. An Anthropic key is set up on this computer (Mabillon's or the firm's; Mabillon runs no server).
4. The case's model, at the configured effort, passed Mabillon's signed stance test with the
   cloud stance prompt it would read (core/audit/prompts/stance_cloud.md; core/llm/cloud.py,
   PROBE_PASSED). Opus 5.6 and Opus 5.5 at medium effort are listed.

The case's model is the one its expert chose with the cloud (models), kept in the same entry. An
entry from before the choice existed names none: such a case stays on the model that answered it
last, and one nobody asked anything takes the configured model.

Then every answer of every model step in the case comes from the cloud model; a step's answers
never mix models. If
the cloud model stops answering, the audit pauses (core/audit/_local_model.py, CloudPort) and
the expert resumes to retry it, or turns cloud AI off here and runs the case again locally.
Every request is logged in the case's audit log before it is sent (SentLog).

The choice lives only in the case's hash-chained audit log (inside the case database, so an
encrypted case keeps it encrypted): the latest set_cloud entry by an expert, with who made it,
when, and the words they agreed to. Nothing about it is written to the readable case.json.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from core import db
from core.audit._local_model import SENT_ACTION
from core.llm import cloud as cloud_llm
from core.review.actions import _expert

ACTION = "set_cloud"
# Approved by Arsh 2026-11-10 07:27Z, and its last sentence on 2026-11-10 19:12Z
# (/mnt/project-files/baker/plans/minor-sexual-stay-local.md). A case attested under an earlier
# text reads as not chosen (case_cloud), so the expert chooses again rather than drifting to
# either side.
ATTESTATION = (
    "This case's protective order (or the court's or the government's written consent) allows "
    "excerpts of its evidence to be sent to Anthropic for AI processing. The Anthropic key used "
    "for it belongs to an organization with zero data retention in writing. My client has given "
    "informed consent. This case does not concern sexual material or conduct involving a minor, "
    "or someone presented as a minor."
)
FAST = "Fast: Opus through Anthropic"
LOCAL = "On this computer"
# Approved by Arsh 2026-11-10 07:27Z, the setup page's explanation of Fast. Its opening, up to
# "never leave this computer.", approved 2026-11-10 19:12Z (plans/minor-sexual-stay-local.md,
# item 6): the earlier text left out that claim proposal sends each paragraph of the
# government's document (core/audit/prompts/claims.md) and that assumption filling sends the
# case's app names (assumptions.md), which docs/SECURITY_PRIVACY.md section 5 already lists.
# The claim proposal sentence approved 2026-12-29 22:11Z
# (plans/claims-prompt-v1.2/DAYS_OFF_WORDING.md).
FAST_EXPLAINED = (
    "With Fast, Mabillon sends one question at a time to Anthropic. To propose claims, it sends "
    "each paragraph of the government's document on its own, with the earlier sentences or table "
    "rows it cites. To test a claim, it sends the claim and its "
    "paragraph, the assumption being tested, one record and the messages around it, the names "
    "of the case's apps, and for a group chat its member list. The phone extractions themselves "
    "and the case database never leave this computer. Under a zero-retention account Anthropic "
    "keeps no prompts or answers after it replies, except content its safety systems flag (kept "
    "up to 2 years) or what the law requires, and it never trains on them. Every request is "
    "recorded in the case's audit log before it is sent. If the cloud model stops answering, the "
    "audit pauses and you choose to retry or run the whole case on this computer."
)
# The stay-local box, approved by Arsh 2026-11-10 19:12Z (same plan as the attestation's last
# sentence). It covers more than CSAM: enticement, sextortion and trafficking cases are mostly
# chat text, often with an officer presented as a minor. The stored field keeps its first name,
# csam, so earlier entries still read; each entry records the words the expert ticked
# (csam_note).
CSAM_NOTE = (
    "This case concerns sexual material or conduct involving a minor, or someone presented as a "
    "minor: for example child sexual abuse material, enticement, sextortion or trafficking."
)
# The same category in the short messages: the stay-local reason and the setup page's replies.
MINOR_CONTENT = "sexual material or conduct involving a minor"


@dataclass(frozen=True)
class CloudChoice:
    use: bool
    why: str  # one plain sentence for the screen, the run's config and the report
    config: cloud_llm.CloudConfig | None = None

    def record(self) -> dict[str, Any]:
        out: dict[str, Any] = {"use": self.use, "why": self.why}
        if self.config is not None:
            out["model"] = self.config.model
            out["effort"] = self.config.effort
        return out


SENT = "Questions from this case were sent to Anthropic."


class Sent:
    """Whether a case's audit log holds a question sent to the cloud. Every page asks, so each
    entry is read once: the last one read is kept with its hash, and a log that no longer holds
    it is another case's file and is read from its start."""

    def __init__(self) -> None:
        self._last: tuple[int, str] = (0, "")
        self._found = False

    def any(self, conn: sqlite3.Connection) -> bool:
        seq, seen = self._last
        row = conn.execute("SELECT hash FROM audit_log WHERE seq = ?", (seq,)).fetchone()
        if row is None or row[0] != seen:
            seq, self._found = 0, False
        for at, digest, action in conn.execute(
            "SELECT seq, hash, action FROM audit_log WHERE seq > ? ORDER BY seq", (seq,)
        ):
            self._last = (at, digest)
            self._found = self._found or action == SENT_ACTION
        return self._found


def case_cloud(conn: sqlite3.Connection) -> dict[str, Any]:
    """The case's current cloud choice: the latest set_cloud entry an expert made in its audit
    log, or {} if there is none. Cloud counts as allowed only when that entry carries the
    attestation text word for word; anything else reads as not allowed."""
    try:
        row = conn.execute(
            "SELECT at_utc, actor, payload_json FROM audit_log WHERE action = ?"
            " AND actor LIKE 'expert:%' ORDER BY seq DESC LIMIT 1",
            (ACTION,),
        ).fetchone()
    except db.OperationalError:
        return {}
    if row is None:
        return {}
    try:
        payload = json.loads(row[2])
    except ValueError:
        return {}
    if not isinstance(payload, dict):
        return {}
    csam = payload.get("csam") is True
    asked = payload.get("allowed") is True and not csam
    allowed = asked and payload.get("attestation") == ATTESTATION
    # chosen: the expert picked a side under the current text. Asking for cloud under another
    # attestation text is no choice at all: the case waits for the expert to choose again.
    out: dict[str, Any] = {"allowed": allowed, "csam": csam, "chosen": allowed or not asked}
    if allowed:
        out["attested_by"] = row[1]
        out["attested_at"] = row[0]
    # kept while the case runs on this computer, so a way back to the cloud does not change it
    model = payload.get("model") or _named(conn) or _answered_by(conn)
    if model:
        out["model"] = str(model)
    return out


def _named(conn: sqlite3.Connection) -> str | None:
    """The cloud model an expert chose last for the case."""
    row = conn.execute(
        "SELECT json_extract(payload_json, '$.model') FROM audit_log WHERE action = ?"
        " AND actor LIKE 'expert:%' AND json_valid(payload_json)"
        " AND json_extract(payload_json, '$.model') IS NOT NULL ORDER BY seq DESC LIMIT 1",
        (ACTION,),
    ).fetchone()
    return row[0] if row is not None else None


def _answered_by(conn: sqlite3.Connection) -> str | None:
    """The cloud model the case asked last."""
    row = conn.execute(
        "SELECT model_name FROM model_runs WHERE model_sha256 LIKE ?"
        " ORDER BY started_at_utc DESC, rowid DESC LIMIT 1",
        (f"{cloud_llm.SHA_PREFIX}%",),
    ).fetchone()
    return row[0] if row is not None else None


def models() -> tuple[str, ...]:
    """The cloud models a case can choose, the recommended one first: those that passed the signed
    stance test at the default effort with the prompt they would read now."""
    now = (cloud_llm.DEFAULT_EFFORT, _stance_prompt_version())
    passed = {model for model, *rest in cloud_llm.PROBE_PASSED if tuple(rest) == now}
    return tuple(sorted(passed, key=lambda m: (m != cloud_llm.DEFAULT_MODEL, m)))


def chosen(conn: sqlite3.Connection) -> bool:
    """Has an expert chosen where this case's AI runs (Fast or on this computer)? The app's
    audit and claim proposal wait for this, so no case drifts to either side by accident."""
    return case_cloud(conn).get("chosen") is True


def choose(
    conn: sqlite3.Connection,
    load: Callable[[], cloud_llm.CloudConfig] = cloud_llm.load_config,
) -> CloudChoice:
    """The cloud decision for one case, from its audit log and the expert's key."""
    c = case_cloud(conn)
    if c.get("csam") is True:
        return CloudChoice(False, f"Local model: the case is marked as concerning {MINOR_CONTENT}"
                                  ", so it never uses cloud AI.")  # fmt: skip
    if c.get("allowed") is not True:
        return CloudChoice(False, "Local model: nobody has attested that this case's protective "
                                  "order allows cloud AI.")  # fmt: skip
    try:
        cfg = load()
    except cloud_llm.CloudConfigError as e:
        return CloudChoice(False, f"Local model: cloud AI is allowed for this case, but {e}.")
    cfg = replace(cfg, model=c.get("model") or cfg.model)
    version = _stance_prompt_version()
    if (cfg.model, cfg.effort, version) not in cloud_llm.PROBE_PASSED:
        return CloudChoice(
            False,
            f"Local model: cloud AI is allowed for this case, but {cfg.model} ({cfg.effort} "
            "effort) has not passed "
            "Mabillon's signed stance test with the cloud stance prompt.",
        )
    who = str(c["attested_by"]).removeprefix("expert:")
    when = str(c["attested_at"])[:10]
    return CloudChoice(
        True,
        f"Cloud model {cfg.model} ({cfg.effort} effort) for every model step, attested by "
        f"{who} on {when}; if it stops answering, the audit pauses rather than mix in local "
        "answers.",
        cfg,
    )


def _stance_prompt_version() -> str | None:
    from core.audit._llm_json import PromptMissingError, load_prompt, prompt_version
    from core.audit.stance import CLOUD_PROMPT_FILE

    try:
        return prompt_version(load_prompt(CLOUD_PROMPT_FILE))
    except PromptMissingError:
        return None


def set_cloud(
    conn: sqlite3.Connection,
    actor: str,
    *,
    allowed: bool,
    csam: bool,
    model: str | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[str, Any]:
    """Record the expert's cloud choice for a case in its audit log (inside the case database,
    so an encrypted case keeps it encrypted; nothing goes in the readable case.json). model: the
    cloud model chosen; choose() uses it only if it passed the signed stance test."""
    from core.casework.cases import _logged

    _expert(actor)
    payload: dict[str, Any] = {"allowed": bool(allowed) and not csam, "csam": bool(csam)}
    if payload["allowed"]:
        payload["attestation"] = ATTESTATION
        if model is not None:
            payload["model"] = model
    if csam:
        payload["csam_note"] = CSAM_NOTE
    _logged(conn, clock(), actor, ACTION, payload)
    return case_cloud(conn)
