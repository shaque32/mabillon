"""Case folders, made and filled from the review screen.

    <cases folder>/<case>/
        case.db       the case database (core/schema.sql)
        case.json     the case name, when it was made, the expert's claim order
        inputs/       read-only copies of every imported file
        case.key      only in an encrypted case: its wrapped key (core/encryption.py); the
                      database and every copy in inputs/ are then encrypted too, and each
                      copy imported since is named input-<random> (its name is in the database)

The cases folder is $MABILLON_CASES, else ~/Mabillon/cases (core/paths.py: or the Baker-era
$BAKER_CASES, ~/Baker/cases). `mabillon serve --db some.db` works on a single database the
same way: its settings sit beside it (some.json) and its copies in some-inputs/.

Importing a file. The upload is written into the case's inputs folder and SHA-256 hashed as it
is written, then made read-only. The importer then opens that copy read-only and hashes exactly
the bytes it parses (core/ingest/source_file.py, core/ingest/govdoc.py); the two hashes must
agree or nothing is stored. The expert's original file is never opened by Mabillon. A file whose
hash is already in the case is refused, so nothing is imported twice. In an encrypted case the
upload is encrypted as it is written, and the hashes are of the plain bytes, so they still
match the expert's original file.

Encrypting a case made before encryption existed is a separate, deliberate step
(core/casework/protect.py); nothing here encrypts or changes an existing plain case.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import stat
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, BinaryIO

from core import encryption, paths
from core.db import Error, OperationalError, apply_schema, connect, together
from core.ingest.pick import REPORT_SUFFIXES
from core.ingest.source_file import InputChanged, require_sha256, sha256_input
from core.review import audit_log
from core.review.actions import ReviewError, _expert

CASES_ENV = "MABILLON_CASES"
DB_NAME = "case.db"
UPLOAD_PREFIX = ".upload-"
HIDDEN_PREFIX = "input-"  # an encrypted case's copies: input-<random>, the real name encrypted

GOVDOC_SUFFIXES = (".pdf",)

Clock = Callable[[], datetime]


def cases_home() -> Path:
    env = paths.env("CASES")
    return Path(env).expanduser() if env else paths.user_folder("cases")


def _now(clock: Clock | None) -> datetime:
    return (clock or (lambda: datetime.now(UTC)))()


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class Case:
    db: Path

    @property
    def folder(self) -> Path:
        return self.db.parent

    @property
    def settings_path(self) -> Path:
        return self.db.with_suffix(".json")

    @property
    def inputs(self) -> Path:
        name = "inputs" if self.db.name == DB_NAME else f"{self.db.stem}-inputs"
        return self.folder / name

    @property
    def settings(self) -> dict:
        try:
            data = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    @property
    def name(self) -> str:
        return str(self.settings.get("name") or self.db.stem)

    def save_settings(self, **changes: object) -> None:
        data = {**self.settings, **changes}
        tmp = self.settings_path.with_name(f".{self.settings_path.name}.{secrets.token_hex(4)}")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.settings_path)


def list_cases(home: Path) -> list[Case]:
    if not home.is_dir():
        return []
    return sorted(
        (Case(d / DB_NAME) for d in home.iterdir() if _is_case(d)),
        key=lambda c: c.name.lower(),
    )


def _is_case(folder: Path) -> bool:
    """Its database is there, or cannot be read: such a case is listed as one, never left out."""
    try:
        return (folder / DB_NAME).is_file()
    except OSError:
        return True


def _slug(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower()[:40]
    return slug or "case"


def check_case_name(name: str) -> str:
    name = " ".join(name.split())
    if not name or len(name) > 80 or any(not ch.isprintable() for ch in name):
        raise ReviewError("name the case (up to 80 characters)")
    return name


def create_case(
    home: Path,
    name: str,
    actor: str,
    clock: Clock | None = None,
    passphrase: str | None = None,
    kdf: encryption.Kdf | None = None,
) -> Case:
    """A new case folder with an empty case database. The audit log records who made it.

    With a passphrase the case is encrypted from the start (core/encryption.py) and unlocked
    in this process; read its recovery key once with `recovery_key_for` right after."""
    _expert(actor)
    name = check_case_name(name)
    if passphrase is not None:
        try:
            encryption.check_new_passphrase(passphrase)
            encryption.require()
        except (ValueError, encryption.EncryptionError) as err:
            raise ReviewError(str(err)) from err
    home.mkdir(parents=True, exist_ok=True)
    if is_mabillons_own(home, "cases"):  # case folders carry case names: no one else lists them
        owner_only(home)
    base = _slug(name)
    folder, n = home / base, 1
    while folder.exists():
        n += 1
        folder = home / f"{base}-{n}"
    folder.mkdir(mode=OWNER_ONLY_DIR)  # other accounts on this computer cannot read it
    owner_only(folder)  # mkdir's mode is cut by the umask but never widened; chmod sets it
    case = Case(folder / DB_NAME)
    case.inputs.mkdir(mode=OWNER_ONLY_DIR)
    now = _now(clock)
    try:
        if passphrase is not None:
            _new_recovery[case.db] = encryption.create_key(case.db, passphrase, kdf, now)
        conn = connect(case.db)
        try:
            apply_schema(conn)
            _logged(
                conn,
                now,
                actor,
                "case.create",
                {"name": name, "encrypted": True} if passphrase is not None else {"name": name},
            )
        finally:
            conn.close()
        case.save_settings(name=name, created_at_utc=_iso(now), created_by=actor)
        if passphrase is not None:
            case.save_settings(**{RECOVERY_UNCONFIRMED: True})  # until the expert writes it down
    except BaseException:  # e.g. the disk is full: no key stays in memory for a case not made
        if passphrase is not None:
            _new_recovery.pop(case.db, None)
            encryption.lock(case.db)
        raise
    return case


_new_recovery: dict[Path, str] = {}
# In case.json while a recovery key was made but the expert has not said it is written down.
# A restart, or a lock, before then loses the only copy; the screen then offers a new key.
RECOVERY_UNCONFIRMED = "recovery_unconfirmed"


def recovery_key_for(case: Case) -> str | None:
    """The recovery key of a case this process just encrypted, once; None after that."""
    return _new_recovery.pop(case.db, None)


def _logged(conn: sqlite3.Connection, at: datetime, actor: str, action: str, payload: dict) -> None:
    """One audit-log entry in its own write transaction (taken before the log reads its last
    entry, so a concurrent writer cannot take the same seq)."""
    if conn.in_transaction:
        conn.commit()
    with together(conn) as one:
        audit_log.append(one, at, actor, action, payload)


# ---------------------------------------------------------------- claim order


def document_order(conn: sqlite3.Connection) -> list[str]:
    """Claims that are not removed, in the order their paragraphs appear, then by id."""
    rows = conn.execute(
        "SELECT c.id FROM claims c LEFT JOIN govdoc_paragraphs p ON p.id = c.paragraph_id"
        " WHERE c.status != 'removed'"
        " ORDER BY p.govdoc_id, p.page, p.para_no, c.id"
    )
    return [r[0] for r in rows]


def claim_order(case: Case, conn: sqlite3.Connection) -> list[str]:
    """The expert's order: claims they placed first, the rest in document order."""
    live = document_order(conn)
    saved = [c for c in case.settings.get("claim_order") or [] if c in live]
    return saved + [c for c in live if c not in saved]


def move_claim(
    case: Case,
    conn: sqlite3.Connection,
    claim_id: str,
    delta: int,
    actor: str,
    clock: Clock | None = None,
) -> list[str]:
    """Move one claim up or down the expert's order. A move that changes the order is written
    to the audit log (`claim.move`: the claim and its old and new places, counted from 1) before
    the order is saved in case.json, so the order an audit ran in can be traced to who set it."""
    _expert(actor)
    order = claim_order(case, conn)
    if claim_id not in order:
        raise ReviewError(f"no claim {claim_id} to move")
    i = order.index(claim_id)
    j = max(0, min(len(order) - 1, i + delta))
    if i == j:
        return order  # already at the top or the bottom: nothing changed, nothing logged
    order.insert(j, order.pop(i))
    _logged(
        conn, _now(clock), actor, "claim.move", {"claim_id": claim_id, "from": i + 1, "to": j + 1}
    )
    case.save_settings(claim_order=order)
    return order


# ---------------------------------------------------------------- importing files


def safe_file_name(name: str) -> str:
    """The base name only, with characters every file system accepts."""
    base = re.split(r"[\\/]", name or "")[-1].strip()
    base = re.sub(r"[^\w .()\-]", "_", base).strip(" .")
    if not base or base.startswith(UPLOAD_PREFIX):
        base = "file" + base
    stem, dot, suffix = base.rpartition(".")
    if not dot:
        stem, suffix = base, ""
    stem = stem[:100] or "file"
    return f"{stem}.{suffix.lower()}" if suffix else stem


def input_writer(case: Case) -> Callable[[BinaryIO], BinaryIO] | None:
    """For an encrypted case, what wraps an upload's file so it is encrypted as it is
    written (CaseLocked when the case is locked); None for a plain case."""
    if not encryption.is_encrypted_case(case.db):
        return None
    key_id, dek = encryption.case_key(case.db)
    return lambda f: encryption.EncryptedWriter(f, dek, key_id)  # type: ignore[return-value]


OWNER_ONLY_DIR = 0o700


def owner_only(folder: Path) -> None:
    """Make a case folder (or a backup of one) this account's alone on Mac and Linux, so other
    accounts on the computer cannot read a plain case or copy an encrypted case's key file.
    Windows ignores the mode; there the user profile's own permissions keep other accounts out.
    Best effort: a folder on a disk that takes no permissions keeps the ones it has."""
    try:
        folder.chmod(OWNER_ONLY_DIR)
    except OSError:
        pass


def tighten_case_folder(folder: Path) -> None:
    """A case folder, or a backup of one, made before folders were owner-only: the folder and
    its inputs/ to 0700, the key file to 0600 and each input to 0400 (best effort, as
    owner_only). Only a folder that holds a case database is touched."""
    try:
        if folder.is_symlink() or not (folder / DB_NAME).is_file():
            return
        owner_only(folder)
        key = encryption.key_path(folder / DB_NAME)
        if key.is_file() and not key.is_symlink():
            key.chmod(0o600)
        inputs = folder / "inputs"
        if inputs.is_dir() and not inputs.is_symlink():
            owner_only(inputs)
            for f in inputs.iterdir():
                if f.is_file() and not f.is_symlink():
                    f.chmod(stat.S_IRUSR)
    except OSError:
        pass  # a folder this account cannot read or change keeps what it has; never stop here


def is_mabillons_own(folder: Path, name: str) -> bool:
    """Whether `folder` is Mabillon's own ~/Mabillon/<name> (cases or backups), which only
    Mabillon fills and so may be made owner-only. A folder the expert named instead (--cases,
    MABILLON_CASES, a backup folder) may be shared on purpose and keeps its permissions."""
    try:
        return folder.resolve() == paths.user_folder(name).resolve()
    except OSError:
        return False


def tighten_home(home: Path) -> None:
    """Mabillon's own ~/Mabillon/cases when the screen starts: the folder itself, so other
    accounts cannot list case names, and every case in it made before folders were owner-only,
    including ones only listed and never opened. Any other cases folder is left as it is."""
    if not is_mabillons_own(home, "cases"):
        return  # a folder the expert named may be shared on purpose: its cases stay as they are
    try:
        if not home.is_dir():
            return
        owner_only(home)
        for case in list_cases(home):
            if not case.folder.is_symlink():  # never a folder elsewhere that a link points to
                tighten_case_folder(case.folder)
    except OSError:
        pass  # best effort: the screen starts whatever this account may not read


def upload_path(case: Case) -> Path:
    case.inputs.mkdir(parents=True, exist_ok=True)
    return case.inputs / f"{UPLOAD_PREFIX}{secrets.token_hex(8)}"


def _make_writable(path: Path) -> None:
    try:
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def discard(path: Path) -> None:
    if path.exists():
        _make_writable(path)
        path.unlink()


def _place(case: Case, upload: Path, file_name: str, taken: frozenset[str] = frozenset()) -> Path:
    """Move the finished upload to its own name in inputs/ and make it read-only. taken: the names
    the case's files have, since an encrypted case keeps none of them in inputs/ (_hide_name)."""
    target = case.inputs / file_name
    stem, suffix = target.stem, target.suffix
    n = 1
    while target.exists() or target.name in taken:
        n += 1
        target = case.inputs / f"{stem} ({n}){suffix}"
    os.replace(upload, target)
    target.chmod(stat.S_IRUSR)  # read-only, and for this account only
    return target


@dataclass(frozen=True)
class Imported:
    source_id: str
    file_name: str
    sha256: str
    path: Path
    summary: str


def import_upload(
    case: Case,
    conn: sqlite3.Connection,
    upload: Path,
    upload_sha256: str,
    original_name: str,
    kind: str,
    actor: str,
    clock: Clock | None = None,
    date_order: str | None = None,
) -> Imported:
    """Import one uploaded file: 'report' (Cellebrite Excel, PDF or UFDR, or Magnet AXIOM XML
    or Excel) or 'govdoc' (PDF).

    `date_order` ('mdy' or 'dmy') is the report's date order when the expert states it; left
    out, the importer works it out from the report or leaves ambiguous dates unread.

    `upload` is the file the screen just wrote into inputs/ and `upload_sha256` the hash taken
    while writing it. The importer refuses to store bytes with any other hash. On any error the
    upload is deleted and nothing is stored."""
    _expert(actor)
    try:
        name = safe_file_name(original_name)
        suffix = Path(name).suffix.lower()
        if kind == "report" and suffix not in REPORT_SUFFIXES:
            raise ReviewError(
                "a phone report is a Cellebrite Excel (.xlsx), PDF (.pdf) or UFDR (.ufdr or .zip) "
                "file, or a Magnet AXIOM XML (.xml) or Excel (.xlsx) report"
            )
        if kind == "govdoc" and suffix not in GOVDOC_SUFFIXES:
            raise ReviewError("the government document is imported from a PDF")
        if kind not in ("report", "govdoc"):
            raise ReviewError("choose what kind of file this is")
        date_order = date_order or None
        if date_order not in (None, "mdy", "dmy"):
            raise ReviewError("the date order is month first or day first")
        if encryption.input_size(upload) == 0:
            raise ReviewError(f"{name} is empty")
        dup = conn.execute(
            "SELECT id, file_name FROM sources WHERE sha256 = ?", (upload_sha256,)
        ).fetchone()
        if dup is not None:
            raise ReviewError(f"this file is already in the case, as {dup[1]}")
    except BaseException:
        discard(upload)
        raise

    taken = frozenset(n for (n,) in conn.execute("SELECT file_name FROM sources"))
    path = _place(case, upload, name, taken)
    stored_sha: str | None = None  # the hash a committed source was stored under
    left_out: list[dict[str, Any]] = []  # what the document reader left out, for the log
    try:
        if kind == "govdoc":
            from core.ingest.govdoc import PdfGovDocIngester

            result = PdfGovDocIngester(expected_sha256=upload_sha256).ingest_full(path, conn)
            src = result.source
            stored_sha = src.sha256
            ocr = f", OCR on pages {list(result.ocr_pages)}" if result.ocr_pages else ""
            summary = f"{len(result.paragraphs)} paragraphs{ocr}{_left_out_words(result)}"
            left_out = _left_out(result)
        else:
            from core.ingest.coverage import summary as coverage_summary
            from core.ingest.pick import report_importer

            # An .xlsx is told apart by opening it, so check the copy before anything reads it.
            require_sha256(name, upload_sha256, sha256_input(path))
            Importer = report_importer(path)  # noqa: N806 - a class

            src = Importer(
                date_order=date_order,
                expected_sha256=upload_sha256,
                source_id=_free_source_id(conn, path, upload_sha256),
            ).import_source(path, conn)
            stored_sha = src.sha256
            _refuse_unusable_report(conn, src.id, name, suffix, date_order, actor, clock)
            summary = (
                "coverage not known"
                if src.fidelity.value == "unknown"
                else src.fidelity.value.replace("_", " ")
            )
            cov = coverage_summary(conn, src.id)
            if cov is not None:
                summary += f". {cov.headline.removesuffix('.')}"
        if src.sha256 != upload_sha256:  # the importers refuse this first; kept as a backstop
            raise ReviewError(
                f"{name} changed between upload and import (SHA-256 {upload_sha256} then "
                f"{src.sha256}); nothing should change a copied input, so check the case folder"
            )
    except InputChanged as err:  # refused before anything was stored
        _forget(conn, path, {upload_sha256, stored_sha})
        raise ReviewError(
            f"{name} changed between upload and import (SHA-256 {err.expected} then "
            f"{err.actual}); nothing was stored. Nothing should change a copied input, so check "
            "the case folder"
        ) from err
    except BaseException:
        _forget(conn, path, {upload_sha256, stored_sha})
        raise
    shown = path.name  # the name the case database keeps and the screen and report show
    if encryption.is_encrypted_case(case.db):
        hidden = _hide_name(case, path)
        if hidden == path:  # the rename failed: say so, rather than let the name sit unseen
            summary += (
                f". The copy in the case's inputs folder kept its name ({path.name}): it could "
                "not be given a random one, so anyone who can list that folder sees the name"
            )
        path = hidden
    _logged(
        conn,
        _now(clock),
        actor,
        "case.import",
        {
            "kind": kind,
            "source_id": src.id,
            "original_name": original_name[:200],
            "copied_to": str(path.relative_to(case.folder)),
            "sha256": src.sha256,
            **({"left_out": left_out} if left_out else {}),
        },
    )
    return Imported(src.id, shown, src.sha256, path, summary)


def _left_out(result: Any) -> list[dict[str, Any]]:
    """What the document reader left out of the paragraphs, page by page: header and footer
    lines, then footnote marks (core/ingest/govdoc.py), for the import's audit-log entry."""
    marks = set(result.marks)
    return [
        {"page": page, "text": text[:200],
         "why": "footnote mark" if (page, text) in marks else "header or footer"}
        for page, text in result.furniture
    ]  # fmt: skip


def _left_out_words(result: Any) -> str:
    """'; 3 header or footer lines and 1 footnote mark left out (listed in the audit log)'."""
    marks = len(result.marks)
    lines = len(result.furniture) - marks
    parts = [f"{n} {word}{'' if n == 1 else 's'}" for n, word in
             ((lines, "header or footer line"), (marks, "footnote mark")) if n]  # fmt: skip
    if not parts:
        return ""
    return f"; {' and '.join(parts)} left out (listed in the audit log)"


def _hide_name(case: Case, path: Path) -> Path:
    """In an encrypted case, give an imported copy a random name once its import is stored, so
    inputs/ shows no file name that could identify a client or an exhibit. The real name stays
    in the encrypted database (sources.file_name, and the import's audit-log entry, which also
    records the copy's new name). Nothing reads a copy by its name: removing a file finds it
    through that log entry, and a bundle matches copies by hash."""
    target = case.inputs / f"{HIDDEN_PREFIX}{secrets.token_hex(12)}"
    try:
        os.replace(path, target)
    except OSError:
        return path  # the import is stored and logged either way; the copy keeps its name
    return target


def _free_source_id(conn: sqlite3.Connection, path: Path, sha256: str) -> str:
    """The importers' own id for the file (its stem, or src_<sha12>), made unique in the case:
    item1.xlsx and item1.ufdr, Cellebrite's names for one extraction, are item1 and item1-2."""
    base = path.stem if re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", path.stem) else f"src_{sha256[:12]}"
    sid, n = base, 1
    while conn.execute("SELECT 1 FROM sources WHERE id = ?", (sid,)).fetchone():
        n += 1
        sid = f"{base[:60]}-{n}"
    return sid


class _Unusable(ReviewError):
    """A report that imported, but cannot be what the expert meant: its rows are taken out."""


def _counter(payload: object, name: str) -> int:
    if isinstance(payload, dict):
        return sum(
            (v if k == name and isinstance(v, int) else _counter(v, name))
            for k, v in payload.items()
        )
    if isinstance(payload, list):
        return sum(_counter(v, name) for v in payload)
    return 0


def _refuse_unusable_report(
    conn: sqlite3.Connection,
    source_id: str,
    name: str,
    suffix: str,
    date_order: str | None,
    actor: str = "system",
    clock: Clock | None = None,
) -> None:
    """Take back an import the expert cannot have meant, with what to do instead: a PDF with no
    report tables in it (often the government document in the wrong slot), or a report whose
    dates contradict the date order the expert stated. StillHeld when it cannot be taken back."""
    problem = None
    if suffix == ".pdf" and _records(conn, source_id) == 0:
        problem = (
            f"{name} holds no Cellebrite report tables, so nothing was imported. If it is the "
            "government document, import it under Government document"
        )
    elif date_order is not None:
        n = _contradicting(conn, source_id)
        if n:
            stated = "day first" if date_order == "dmy" else "month first"
            other = "month first" if date_order == "dmy" else "day first"
            problem = (
                f"{n:,} dates in {name} can only be read {other}, not {stated} as chosen, so "
                f"nothing was imported. Import it again with {other}, or let Mabillon work it out"
            )
    if problem is not None:
        from core.casework.remove import wipe_removed

        try:
            _take_back(conn, source_id, f"refused on import: {problem}", actor, clock)
        except (*Error, OSError, MemoryError) as err:
            why = _why_refused(conn, source_id)
            raise StillHeld(_still_held(name, why)) from err
        wipe_removed(conn, clock)
        raise _Unusable(problem)


def _records(conn: sqlite3.Connection, source_id: str) -> int:
    return sum(
        conn.execute(f"SELECT COUNT(*) FROM {t} WHERE source_id = ?", (source_id,)).fetchone()[0]  # noqa: S608
        for t in ("messages", "calls", "contacts", "locations")
    )


def _contradicting(conn: sqlite3.Connection, source_id: str) -> int:
    """How many of a report's dates contradict the date order stated at its import."""
    row = conn.execute(
        "SELECT payload_json FROM source_coverage WHERE source_id = ?", (source_id,)
    ).fetchone()
    return _counter(json.loads(row[0]), "values_contradicting_stated_date_order") if row else 0


def _take_back(
    conn: sqlite3.Connection, source_id: str, reason: str, actor: str, clock: Clock | None
) -> None:
    """The importer's own `import` entry is already in the log: the take-back is logged as a
    removal, in the same write, so the log never names a source the case no longer holds
    (verify-bundle reads it so)."""
    from core.casework.remove import ACTION, delete_rows

    row = conn.execute(
        "SELECT file_name, kind, sha256 FROM sources WHERE id = ?", (source_id,)
    ).fetchone()
    with conn:
        delete_rows(conn, source_id)
        audit_log.append(
            conn,
            _now(clock),
            actor,
            ACTION,
            {
                "source_id": source_id,
                "file_name": row[0] if row else None,
                "kind": row[1] if row else None,
                "sha256": row[2] if row else None,
                "copied_to": None,
                "reason": reason[:500],
            },
        )


# ---------------------------------------------------------------- refused, and still in the case


class StillHeld(ReviewError):
    """A report that was refused at import and could not be taken back out of the case."""


def _still_held(name: str, why: str) -> str:
    return (
        f"{name} is still in this case, though {why}: Mabillon could not take it out. No audit can "
        "start until it is out. Free some disk space, close other programs and open the case again."
    )


def _why_refused(conn: sqlite3.Connection, source_id: str) -> str:
    """Why the import refused a report that the case holds, "" when it had no reason to."""
    if _contradicting(conn, source_id):
        return "its dates contradict the date order chosen for it"
    kind = conn.execute("SELECT kind FROM sources WHERE id = ?", (source_id,)).fetchone()
    if kind is not None and kind[0] == "cellebrite_pdf" and _records(conn, source_id) == 0:
        return "it holds no Cellebrite report tables"
    return ""


def _held_refused(case: Case, conn: sqlite3.Connection) -> list[tuple[str, str, str, Path]]:
    """(id, name, why, Mabillon's copy) of each report whose import was refused and that is still
    in the case. The importer logged it, no `case.import` entry follows, and its copy is in the
    case folder: a report the command line imported has no copy there, and none is meant."""
    out = []
    for sid, name in conn.execute(
        "SELECT id, file_name FROM sources WHERE kind != 'govdoc' ORDER BY id"
    ).fetchall():
        copy = case.inputs / name
        why = _why_refused(conn, sid)
        if why and copy.is_file() and _last_import(conn, sid) == "import":
            out.append((sid, name, why, copy))
    return out


def _last_import(conn: sqlite3.Connection, source_id: str) -> str:
    """The last entry on the import of the source: the importer's own, or the examiner's."""
    entries = conn.execute(
        "SELECT action, payload_json FROM audit_log WHERE action IN ('import', 'case.import')"
        " ORDER BY seq DESC"
    )
    return next((a for a, p in entries if json.loads(p).get("source_id") == source_id), "")


def take_back_refused(case: Case, conn: sqlite3.Connection, clock: Clock | None = None) -> bool:
    """Take out what a refused import left in the case, when it opens. False when there is nothing
    to take out, or it still cannot be done: the case keeps saying so, and no audit starts."""
    done = False
    for sid, _name, why, copy in _held_refused(case, conn):
        try:
            _take_back(conn, sid, f"refused on import: {why}", "system", clock)
            discard(copy)
        except (*Error, OSError, MemoryError):
            continue
        done = True
    return done


def _forget(conn: sqlite3.Connection, path: Path, shas: set[str | None]) -> None:
    """Undo a failed import: the copy is deleted. The importers store nothing until they have
    parsed the whole file and checked its hash against the upload's, so the database needs no
    clean-up. If a step after an importer's commit failed, the stored source still cites this
    copy, so the copy is kept: `shas` holds the upload's hash and the stored source's, and no
    source had the upload's hash before this import (import_upload refuses duplicates)."""
    if conn.in_transaction:
        conn.rollback()
    for sha in shas - {None}:
        if conn.execute("SELECT 1 FROM sources WHERE sha256 = ?", (sha,)).fetchone():
            return
    discard(path)


def source_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """Records per source, for the setup page."""
    out: dict[str, int] = {}
    for table in ("messages", "calls", "contacts", "locations"):
        try:
            rows = conn.execute(
                f"SELECT source_id, COUNT(*) FROM {table} GROUP BY source_id"  # noqa: S608
            ).fetchall()
        except OperationalError:
            continue
        for sid, n in rows:
            out[sid] = out.get(sid, 0) + n
    return out


# ---------------------------------------------------------------- ready to audit?


@dataclass(frozen=True)
class Ready:
    ok: bool
    text: str
    blocks: bool = True  # the audit cannot start until this is ok
    acknowledge: str | None = None  # form field that lets the expert go on anyway
    step: str = ""  # the setup step it belongs to: files, claims, owners or model
    held: bool = False  # a file refused at import that is still in the case (_held_refused)


def readiness(case: Case, conn: sqlite3.Connection, cloud: object | None = None) -> list[Ready]:
    """What must be true before the audit starts, in the order the setup page shows it.
    `cloud` is the case's CloudChoice (core/casework/cloud.py choose) when the caller has it: a
    case whose expert chose Fast but whose cloud model cannot run then waits, rather than
    running on the local model."""
    out: list[Ready] = []
    govdocs = conn.execute("SELECT COUNT(*) FROM govdocs").fetchone()[0]
    reports = conn.execute("SELECT COUNT(*) FROM sources WHERE kind != 'govdoc'").fetchone()[0]
    out.append(
        Ready(
            bool(govdocs),
            "The government document is imported."
            if govdocs
            else "Import the government document.",
            step="files",
        )
    )
    out.append(
        Ready(
            bool(reports),
            f"{reports} phone report(s) imported."
            if reports
            else "Import at least one phone report.",
            step="files",
        )
    )
    out += [
        Ready(False, _still_held(name, why), step="files", held=True)
        for _, name, why, _ in _held_refused(case, conn)
    ]
    proposed = conn.execute("SELECT COUNT(*) FROM claims WHERE status = 'proposed'").fetchone()[0]
    order = claim_order(case, conn)
    if not order:
        out.append(
            Ready(False, "Add claims: propose them with the model, or add your own.", step="claims")
        )
    elif proposed:
        out.append(
            Ready(
                False,
                f"{proposed} proposed claim(s) still need your decision: accept, edit "
                "or remove each one.",
                step="claims",
            )
        )
    else:
        out.append(
            Ready(True, f"{len(order)} claim(s) to audit, in the order shown.", step="claims")
        )
    devices = list(conn.execute("SELECT id FROM devices ORDER BY id"))
    stipulated = {
        r[0]
        for r in conn.execute(
            "SELECT subject_id FROM stipulations WHERE kind = 'device_owner'"
            " AND status = 'confirmed'"
        )
    }
    missing = [d for (d,) in devices if d not in stipulated]
    if devices and missing:
        files = dict(
            conn.execute(
                "SELECT d.id, s.file_name FROM devices d JOIN sources s ON s.id = d.source_id"
            )
        )
        named = [f"the phone in {files[d]}" if d in files else d for d in missing]
        out.append(
            Ready(
                False,
                f"Say who used each phone: {', '.join(named)} "
                f"{'has' if len(named) == 1 else 'have'} no stipulated user. "
                "Without one, checks on who sent a message come back inconclusive.",
                acknowledge="owners_ok",
                step="owners",
            )
        )
    elif devices:
        out.append(Ready(True, "Every phone has a stipulated user.", step="owners"))
    out.append(where_ai_runs(conn, cloud))
    return out


def where_ai_runs(conn: sqlite3.Connection, cloud: object | None = None) -> Ready:
    """The expert's choice of where the case's AI runs (core/casework/cloud.py). Nothing is
    pre-chosen: the app proposes claims and starts the audit only once it is made."""
    from core.casework import cloud as cloud_policy

    saved = cloud_policy.case_cloud(conn)
    if saved.get("chosen") is not True:
        return Ready(
            False,
            f"Choose where the AI runs for this case: {cloud_policy.FAST} (recommended) or "
            f"{cloud_policy.LOCAL.lower()}.",
            step="model",
        )
    if saved.get("allowed") is not True:
        return Ready(True, f"Where the AI runs: {cloud_policy.LOCAL.lower()}.", step="model")
    if cloud is not None and not bool(getattr(cloud, "use", False)):
        why = str(getattr(cloud, "why", "")).removeprefix("Local model: ")
        return Ready(
            False,
            f"Fast is chosen, but it cannot run: {why} Fix that, or choose "
            f"{cloud_policy.LOCAL.lower()}.",
            step="model",
        )
    return Ready(True, "Where the AI runs: Fast, Opus through Anthropic.", step="model")
