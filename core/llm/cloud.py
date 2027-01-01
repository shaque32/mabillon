"""The one cloud model in core/: Claude, on the key the expert saved (Mabillon's or the firm's).

This is the only file in core/ that makes a network call, and only for a case the expert
attested may use cloud AI (core/casework/cloud.py). Such a case runs every model job on it: the
stance labeler, claim proposal, assumption filling, the AI reviewer and the testability step
(core/audit/_local_model.py, open_cloud_run). Every other case sends nothing.

What goes out: one filled-in prompt per request, the text its signed prompt names (for stance:
the assumption, one record, its nearby messages and the claim). Never an input file or the case
database. What comes back is checked exactly like the local model's answer: strict JSON, and a
quote that code verifies verbatim before anything is stored.

Certificates come from the computer's own store (tls_context: the operating system's verifier
on a Mac or Windows PC, OpenSSL's compiled-in locations on Linux), never from SSL_CERT_FILE or
SSL_CERT_DIR, which any program this account runs can set. That moves the choice of which
inspecting proxy may read the requests from the user account to whoever administers the
computer; it does not stop one the computer itself trusts (a managed lab PC with TLS
inspection). The computer's proxy settings are still used (the SDK reads them through
urllib's getproxies): HTTPS_PROXY or ALL_PROXY, NO_PROXY, which can send the call direct, and,
when none of those is set, the Mac or Windows system proxy settings. HTTP_PROXY is not used for
the https API (tests/test_privacy_leaks.py checks the tunnel request); a plain tunnel carries the
TLS connection to the API unread. A proxy's user name
and password never show in a pause message (_error_text).

The Anthropic SDK and its HTTP library log each request's body (case excerpts) when
ANTHROPIC_LOG is set to debug or info, and the Mac and Windows apps keep what Mabillon writes
to its error stream in a plain Mabillon.log outside the case. So before a client is built their
loggers are held at WARNING whatever the environment says (quiet_sdk_logs).

The key is one Mabillon supplies from its own Anthropic organization or the firm's own, either
with zero data retention in writing; Mabillon runs no server and the calls go straight to the API.
It is read from $MABILLON_ANTHROPIC_API_KEY; else, for an encrypted case where the expert saved
it for that case only, from the key sealed in that case (core/encryption.py seal_secret), so it is
unreadable while the case is locked; else from ~/.mabillon/cloud.json (owner-only), where a key
saved for every case goes, and which also holds the other settings:

    {"api_key": "sk-ant-...", "model": "claude-opus-5-6", "effort": "medium"}

The model named there is used only by a case whose own choice names none (core/casework/cloud.py).

The API address is pinned to https://api.anthropic.com, the recipient the expert's per-case
consent names; a config naming any other host is refused, and an ANTHROPIC_BASE_URL left in the
environment can never redirect case data.

Failures never pass silently. A call that cannot be answered raises CloudError. A case's labels
never mix models: a sticky failure pauses the audit (core/audit/_local_model.py, CloudPort), and
the expert chooses to retry the cloud model or run the whole case locally.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import re
import ssl
import tempfile
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from core import paths
from core.llm.runtime import ModelOutput, parse_json_output

KEY_ENV = "MABILLON_ANTHROPIC_API_KEY"
CONFIG_ENV = "MABILLON_CLOUD_CONFIG"
DEFAULT_MODEL = "claude-opus-5-6"
# Anthropic keeps what is sent to Opus 5.6 for 30 days unless it has approved the account to use it
# with zero data retention; until then such an account gets an error for every request
# (plain_failure). Opus 5.5 asks for no such approval, so a case can choose it.
NEEDS_NO_APPROVAL = "claude-opus-5-5"
DEFAULT_EFFORT = "medium"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
API_BASE_URL = "https://api.anthropic.com"
# One stance answer takes seconds (about 4 s on synthetic case01), so a stalled request gives up
# after two minutes and at most two retries (SentLog sends and logs each), then the audit pauses.
# (model, effort, stance prompt version) entries that passed the signed stance probe set:
# supports recall >= 90%, contradicts precision >= 90%, nothing contradicting labeled supports.
# A case uses the cloud model only with an entry listed here (core/casework/cloud.py). Adding
# one needs a recorded, preregistered run of that exact model, effort and prompt version that
# meets those bars on
# the signed set AND on new held-out items nobody used to write or tune the prompt, plus Arsh's
# sign-off on the entry (its comment names the results file).
# The prompt version is the cloud stance prompt's (core/audit/prompts/stance_cloud.md), the one
# a cloud model reads, so any change to that prompt drops its entries until it passes again.
# With stance prompt v1.1 (2026-10-15) Opus 5.5 scored 73% contradicts precision on the signed set
# (bar 90%). With the cloud prompt, v1.2, at medium effort (preregistered, 2026-10-15): on the
# signed set contradicts precision 10/10, supports recall 33/33, nothing contradicting labeled
# supports; on 50 new items, both sets at medium (24, of which 22 were scored, and 26), no
# wrong contradicts and every scored control kept; on synthetic case01 with the signed sheet,
# 95% accuracy and 0 false supported (2026-10-20, cloud-bench/2026-10-20-case01-v12). Every
# item's answers:
# eval/probe/results/2026-10-15-opus-5-5-medium-stance-v1-2.jsonl. Signed by Arsh on
# 2026-10-20 ("Sign the entry", 00:39Z, "Audit our model scoring").
# Opus 5.6 with the same prompt at medium effort (preregistered, 2026-12-31): on the signed set
# contradicts precision 11/11, supports recall 33/33, nothing contradicting labeled supports; on 56
# new items contradicts precision 14/14, supports recall 18/18, nothing contradicting labeled
# supports, and 2 of 20 open items labeled supports (a joke and a hearsay); on synthetic case01
# with the signed sheet, 95% accuracy and 0 false supported. Every item's answers:
# eval/probe/results/2026-12-31-opus-5-6-medium-stance-v1-2.jsonl.
# Signed by Arsh on 2026-12-31 ("Approve all three parts", 11:01Z, "Compare Opus 5.6 with 5.5").
PROBE_PASSED: frozenset[tuple[str, str, str]] = frozenset(
    {
        ("claude-opus-5-5", "medium", "sha256:2863d8dbf66960f6"),
        ("claude-opus-5-6", "medium", "sha256:2863d8dbf66960f6"),
    }
)
REQUEST_TIMEOUT_SECONDS = 120.0
MAX_RETRIES = 2
SHA_PREFIX = "api:"  # model_runs.model_sha256 of a cloud model: there is no file to hash

# JSON Schema keywords the API's structured outputs do not take. They are dropped from the
# schema sent; the full schema is still checked here on the answer.
UNSUPPORTED_SCHEMA_KEYS = frozenset(
    {
        "minLength",
        "maxLength",
        "pattern",
        "minimum",
        "maximum",
        "multipleOf",
        "format",
        "minItems",
        "maxItems",
    }  # fmt: skip
)


class CloudConfigError(RuntimeError):
    """No usable cloud key or config. The case runs on the local model instead."""


# The start of the message when no key is saved anywhere. It reaches the examiner's screen (Set
# up), the run's config and the report, so it names no variable or file; the command line adds
# NO_KEY_CLI, and docs/SECURITY_PRIVACY.md names both.
NO_KEY = "no cloud key is saved yet"
NO_KEY_CLI = f"From the command line, set {KEY_ENV} or save a key in Set up."


class CloudError(RuntimeError):
    """A cloud call that produced no answer. `sticky` failures (no network, a rejected key, the
    API down) pause the audit; the others (a refusal, an answer cut off or off its schema) drop
    this label only.
    `retryable` ones (no connection, a timeout, 408, 409, 429, 5xx) may be sent again; Mabillon
    retries them itself (core/audit/_local_model.py SentLog), so every send is logged first.
    `response` is the API's answer when there was one that Mabillon refused (another model, a
    refusal, a cut-off answer), so its ids and raw text are logged like any answer's.
    `too_large` ones say that this request is too long for the model: sending it again can never
    work, while a shorter one still does."""

    def __init__(
        self,
        reason: str,
        *,
        sticky: bool,
        retryable: bool = False,
        response: Any = None,
        plain: str | None = None,
        too_large: bool = False,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.sticky = sticky
        self.retryable = retryable
        self.response = response
        self.too_large = too_large
        # what the examiner reads when the audit pauses: what happened and what to do
        self.plain = plain or reason


RETRY_STATUS = frozenset({408, 409, 429})
# The loggers that can carry a request's or an answer's body: the SDK's own, and its HTTP
# client's under either name (httpx, or httpx2 in newer SDKs) with the transport below it.
SDK_LOGGERS = ("anthropic", "httpx", "httpx2", "httpcore", "httpcore2")


# Where a Linux computer keeps its certificate authorities when OpenSSL's compiled-in paths are
# missing or empty (in some Python builds, such as the standalone ones uv installs): truststore's
# and httpx2's list of distribution bundles, plus the older Fedora/RHEL path.
LINUX_CA_FILES = (
    "/etc/ssl/cert.pem",  # Alpine, Arch
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",  # Fedora, RHEL 7+
    "/etc/pki/tls/cert.pem",  # Fedora, RHEL
    "/etc/ssl/certs/ca-certificates.crt",  # Debian, Ubuntu, Gentoo
    "/etc/pki/tls/certs/ca-bundle.crt",  # older Fedora, RHEL
    "/etc/ssl/ca-bundle.pem",  # openSUSE
)


def _nonempty_file(path: str) -> bool:
    """An empty bundle file would make the load fail, so a later one is tried instead."""
    try:
        return os.path.isfile(path) and os.path.getsize(path) > 0
    except OSError:
        return False


def _hashed_folder(folder: str) -> bool:
    """OpenSSL reads a certificate folder only through hash-named links (such as 5ad8a5d6.0);
    a folder of plain files gives it nothing."""
    try:
        return any(re.fullmatch(r"[0-9a-fA-F]{8}\.\d+", name) for name in os.listdir(folder))
    except OSError:
        return False


def tls_context() -> ssl.SSLContext:
    """The certificates the cloud connection trusts: the computer's own store, never a file or
    folder named in SSL_CERT_FILE or SSL_CERT_DIR (any program on the account can set those to
    let a proxy read the requests). Built here rather than left to the HTTP library, whose
    choice differs between versions (certifi before httpx2 2.3; on Linux, truststore reads both
    variables at every handshake)."""
    if platform.system() in ("Windows", "Darwin"):
        import truststore  # the operating system's verifier; comes with httpx2 2.3 and later

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    # OpenSSL's compiled-in locations, not set_default_verify_paths(), which reads SSL_CERT_*;
    # then each distribution bundle, in case those are missing, empty or unreadable.
    paths = ssl.get_default_verify_paths()
    cafile = paths.openssl_cafile if _nonempty_file(paths.openssl_cafile) else None
    capath = paths.openssl_capath if _hashed_folder(paths.openssl_capath) else None
    attempts = [(cafile, capath)] if cafile else []
    attempts += [(f, capath) for f in LINUX_CA_FILES if _nonempty_file(f)]
    if capath:
        attempts.append((None, capath))
    for bundle, folder in attempts:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # verifies the chain and the host name
        try:
            context.load_verify_locations(bundle, folder)
        except ssl.SSLError:
            continue  # a bundle that holds no certificate: try the next one
        return context
    raise ssl.SSLError("no certificate store found on this computer")


def _no_tracing(anthropic: Any) -> dict[str, Any]:
    """SDKs from 1.14 record OpenTelemetry traces, and ANTHROPIC_OPEN_TELEMETRY_TRACES_CONTENT_MODE
    set to content puts the messages (case excerpts) on them, for any tracer the process has.
    Turned off where the SDK has the option; older SDKs record no traces."""
    import inspect

    try:
        params = inspect.signature(anthropic.Anthropic.__init__).parameters
    except (TypeError, ValueError):  # a stand-in SDK with no readable signature
        return {}
    return {"open_telemetry": False} if "open_telemetry" in params else {}


def quiet_sdk_logs() -> None:
    """Hold the SDK's and its HTTP client's loggers at WARNING, so no request or answer body
    (case excerpts) is ever written to the error stream, which the apps keep in Mabillon.log.
    ANTHROPIC_LOG=debug or info lowers them when the SDK is imported; this undoes that."""
    for name in SDK_LOGGERS:
        logger = logging.getLogger(name)
        if logger.level < logging.WARNING:  # NOTSET (0) too: never inherit a lower root level
            logger.setLevel(logging.WARNING)


# A login in a URL, with or without a scheme ("http://user:pw@host", or "user:pw@host" as a
# proxy variable may hold it): everything in a word up to its last "@" goes, keeping a leading
# scheme, so a password holding any character but a space goes too. Over-removal (a word's
# start, such as "URL('") only shortens an error message.
_URL_LOGIN = re.compile(r"(?i)(^|\s)([a-z][a-z0-9+.-]*://)?\S*@(?=\S)")


def _error_text(e: BaseException) -> str:
    """An exception as the pause message shows it, with any user name and password removed from
    the URLs in it: a proxy set as http://user:password@host must not land on the screen."""
    text = _URL_LOGIN.sub(r"\1\2", str(e))
    return f"{type(e).__name__}: {text}"


ASK_KEY_GIVER = "ask whoever gave you the key (Mabillon, for a pilot key)"


_KEY_TEXT = re.compile(r"sk-ant-[A-Za-z0-9_-]+")


def model_name(model: str) -> str:
    """ "claude-opus-5-6" as Anthropic writes it: "Claude Opus 5.6"."""
    found = re.fullmatch(r"claude-([a-z]+)-(\d+)-(\d+)(?:-\d{8})?", model)
    return f"Claude {found[1].capitalize()} {found[2]}.{found[3]}" if found else model


# what plain_failure says of an account that may not use the model, for the pages to tell it by
NOT_APPROVED = "with zero data retention until Anthropic approves it"


def needs_approval(e: BaseException) -> bool:
    """The answer Anthropic's API gives an account with zero data retention that it has not approved
    for this model: HTTP 400, "In order to access this model, your organization or workspace must
    have data retention enabled." (platform.claude.com/docs, API and data retention, read
    2026-12-31)."""
    return getattr(e, "status_code", None) == 400 and "must have data retention" in str(e).lower()


def plain_failure(e: BaseException, model: str = DEFAULT_MODEL) -> str:
    """One plain sentence for a failed API call: what happened and what the examiner can do,
    then, in brackets for support, the error's type, HTTP status and Anthropic's request id. Only
    a failure of no known kind adds the API's own message (its first 200 characters, any key in
    it blanked), since there is nothing else to go on."""
    status = getattr(e, "status_code", None)
    name = type(e).__name__
    text = str(e).lower()
    if status == 401 or name == "AuthenticationError":
        fix = (
            f"change the key in {key_env_in_use()}"
            if key_from_environment()
            else "save a new key in Set up"
        )
        say = (f"Anthropic did not accept the cloud key; it may be mistyped, turned off or "
               f"expired. To fix it, {fix}, or {ASK_KEY_GIVER}")  # fmt: skip
    elif needs_approval(e):
        # never "turn data retention on": no provider may keep what a case sends (CLAUDE.md)
        other = "" if model == NEEDS_NO_APPROVAL else f"{model_name(NEEDS_NO_APPROVAL)} or "
        say = (f"this Anthropic account cannot use {model_name(model)} {NOT_APPROVED}; choose "
               f"{other}this computer in step 2 of Set up and run")  # fmt: skip
    elif status == 403 or name == "PermissionDeniedError":
        say = f"Anthropic refused this key for this model; {ASK_KEY_GIVER}"
    elif status == 402 or any(w in text for w in ("credit balance", "usage limit", "spend limit")):
        say = (f"the cloud key reached its spending limit; {ASK_KEY_GIVER} to raise it, then "
               "resume")  # fmt: skip
    elif status == 429 or name == "RateLimitError":
        say = "Anthropic is limiting how fast this key can send; wait a few minutes, then resume"
    elif isinstance(status, int) and status >= 500:
        say = "Anthropic's service is busy or down; wait a while, then resume"
    elif "Connection" in name or "Timeout" in name:
        say = "Mabillon could not reach Anthropic; check the internet connection, then resume"
    else:
        clean = _KEY_TEXT.sub("sk-ant-...", _URL_LOGIN.sub(r"\1\2", str(e)))
        detail = " ".join(clean.split())[:200]
        say = f"the cloud call failed: {detail}" if detail else "the cloud call failed"
    code = f", HTTP {status}" if isinstance(status, int) else ""
    rid = getattr(e, "request_id", None)
    req = f", request {rid}" if isinstance(rid, str) and rid else ""
    return f"{say} ({name}{code}{req})"


def is_retryable(e: BaseException) -> bool:
    """The failures Anthropic's SDK would retry: no connection, a timeout, 408/409/429, 5xx."""
    status = getattr(e, "status_code", None)
    if isinstance(status, int):
        return status in RETRY_STATUS or status >= 500
    name = type(e).__name__
    return "Connection" in name or "Timeout" in name


def is_too_large(e: BaseException) -> bool:
    """The two answers Anthropic's API gives a request that is itself too long: HTTP 413, or 400
    with "prompt is too long" (platform.claude.com/docs, API errors and context windows, read
    2026-12-24). A 400 for a spending limit is neither."""
    status = getattr(e, "status_code", None)
    return status == 413 or (status == 400 and "prompt is too long" in str(e).lower())


@dataclass(frozen=True)
class CloudConfig:
    api_key: str
    model: str = DEFAULT_MODEL
    effort: str = DEFAULT_EFFORT
    base_url: str = API_BASE_URL

    def __repr__(self) -> str:  # never print the key
        return f"CloudConfig(model={self.model!r}, effort={self.effort!r}, key=<hidden>)"


def config_path() -> Path:
    env = paths.env("CLOUD_CONFIG")
    return Path(env).expanduser() if env else paths.settings_file("cloud.json")


CASE_SECRET = "cloud-key"  # case.db -> case.cloud-key


def case_key(case_db: Path | None) -> str | None:
    """The key saved in an encrypted case, or None (no case, a plain case, or none saved)."""
    from core import encryption

    if case_db is None or not encryption.is_encrypted_case(case_db):
        return None
    try:
        return encryption.open_secret(case_db, CASE_SECRET)
    except (encryption.CaseLocked, encryption.EncryptionError) as e:
        raise CloudConfigError(f"the case's saved key cannot be read: {e}") from None


def load_config(path: Path | None = None, case_db: Path | None = None) -> CloudConfig:
    """The expert's cloud settings. The key in $MABILLON_ANTHROPIC_API_KEY wins; then, for an
    encrypted case, the key sealed in it; then the config file's."""
    path = path or config_path()
    raw: dict[str, Any] = {}
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise CloudConfigError(f"bad cloud config {path}: {e}") from None
        if not isinstance(raw, dict):
            raise CloudConfigError(f"bad cloud config {path}: not a JSON object")
    key = (
        paths.env("ANTHROPIC_API_KEY")
        or (case_key(case_db) or "").strip()
        or str(raw.get("api_key") or "").strip()
    )
    if not key:
        raise CloudConfigError(f"{NO_KEY}: paste it in Set up")
    model = str(raw.get("model") or DEFAULT_MODEL).strip()
    effort = str(raw.get("effort") or DEFAULT_EFFORT).strip()
    if effort not in EFFORTS:
        raise CloudConfigError(f"bad cloud config {path}: effort must be one of {EFFORTS}")
    base_url = str(raw.get("base_url") or API_BASE_URL).strip().rstrip("/")
    if base_url != API_BASE_URL:  # the setup screen tells the expert the prompts go to Anthropic
        raise CloudConfigError(f"bad cloud config {path}: base_url must be {API_BASE_URL}")
    return CloudConfig(api_key=key, model=model, effort=effort, base_url=base_url)


def key_source(path: Path | None = None, case_db: Path | None = None) -> str | None:
    """Where the key load_config would use comes from: "environment", "case" (sealed in this
    encrypted case), "file" (the plain cloud config on this computer), or None."""
    if key_from_environment():
        return "environment"
    try:
        if (case_key(case_db) or "").strip():
            return "case"
    except CloudConfigError:
        return None
    path = path or config_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        return None
    return "file" if isinstance(raw, dict) and str(raw.get("api_key") or "").strip() else None


def remove_key(path: Path | None = None, case_db: Path | None = None) -> str | None:
    """Remove the saved key load_config would use: the one sealed in this case, else the
    config file's. Returns where it was ("case" or "file"), or None if none was saved."""
    from core import encryption

    where = key_source(path, case_db)
    if where == "case" and case_db is not None:
        encryption.secret_path(case_db, CASE_SECRET).unlink(missing_ok=True)
        return "case"
    if where == "file":
        path = path or config_path()
        data = json.loads(path.read_text(encoding="utf-8"))
        data.pop("api_key", None)
        _write_owner_only(path, data)
        return "file"
    return None


def _new_owner_only(path: Path) -> tuple[int, Path]:
    """A new temporary file beside path, readable by this user only (0600 on a Mac or Linux; on
    Windows the mode is ignored and the folder's permissions apply). Its name is unique, so two
    saves at once never write the same file, and a stale one from a crash is never reused with
    whatever mode it had."""
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    return fd, Path(name)


def _write_owner_only(path: Path, data: dict[str, Any]) -> None:
    """Replace path with data as JSON, through a new owner-only temporary file. A write that
    fails part way removes that file, so no copy of the key is left beside the config."""
    fd, tmp = _new_owner_only(path)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def key_from_environment() -> bool:
    return bool(paths.env("ANTHROPIC_API_KEY"))


def key_env_in_use() -> str:
    """The variable a key from the environment is read from (MABILLON_ or Baker-era BAKER_)."""
    return paths.env_in_use("ANTHROPIC_API_KEY")


def save_key(
    api_key: str,
    path: Path | None = None,
    case_db: Path | None = None,
    *,
    every_case: bool = False,
) -> Path:
    """Save the key. In an encrypted case it is sealed under the case key, beside the case,
    and the plain config file is not touched; otherwise it goes in the expert's cloud config,
    readable by this user only. `every_case` puts it in the cloud config even from an encrypted
    case, so every case on this computer without a key of its own uses it (a pilot key, pasted
    once), and drops a key sealed in that case, which would otherwise win over the new one.
    Refused while $MABILLON_ANTHROPIC_API_KEY is set: that key wins, so a saved one would never
    be used."""
    from core import encryption

    if key_from_environment():
        raise CloudConfigError(
            f"the key in {key_env_in_use()} is the one in use; change or unset it there instead"
        )
    key = api_key.strip()
    if not key:
        raise CloudConfigError("empty key")
    encrypted = case_db is not None and encryption.is_encrypted_case(case_db)
    if encrypted and not every_case:
        try:
            return encryption.seal_secret(case_db, CASE_SECRET, key)
        except (encryption.CaseLocked, encryption.EncryptionError) as e:
            raise CloudConfigError(f"could not save the key in this case: {e}") from None
    path = path or config_path()
    data: dict[str, Any] = {}
    if path.is_file():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
            data = old if isinstance(old, dict) else {}
        except (OSError, ValueError):
            data = {}
    data["api_key"] = key
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_owner_only(path, data)
    if encrypted and case_db is not None:  # the new key is for this case too
        encryption.secret_path(case_db, CASE_SECRET).unlink(missing_ok=True)
    return path


def api_schema(schema: Any) -> Any:
    """The schema without keywords the API rejects, recursively. Never edits the input."""
    if isinstance(schema, dict):
        return {k: api_schema(v) for k, v in schema.items() if k not in UNSUPPORTED_SCHEMA_KEYS}
    if isinstance(schema, list):
        return [api_schema(v) for v in schema]
    return schema


def is_cloud_sha(sha: str | None) -> bool:
    return bool(sha) and str(sha).startswith(SHA_PREFIX)


@dataclass(frozen=True)
class CloudParams:
    """What a model run records for a cloud call, in place of the local settings."""

    model: str
    effort: str
    max_tokens: int = 16000
    seed: int | None = None  # the API takes no seed
    endpoint: str = API_BASE_URL  # part of the run's identity: another service never reuses

    def as_record(self) -> dict[str, str | int | float | bool]:
        return {"api_model": self.model, "effort": self.effort, "max_tokens": self.max_tokens,
                "grammar": "json_schema", "where": "cloud", "endpoint": self.endpoint}  # fmt: skip


class ClaudeModel:
    """The local runtime's generate_json surface, backed by the Claude API.

    Unlike core.llm.runtime, a call that gets no answer raises CloudError instead of returning
    an empty output: a sticky one pauses the audit (core/audit/_local_model.py, CloudPort), so a
    failure is never mistaken for a run that found nothing.
    """

    where = "cloud"

    def __init__(
        self, cfg: CloudConfig, client: Any = None, timeout: float = REQUEST_TIMEOUT_SECONDS
    ) -> None:
        self.cfg = cfg
        self.timeout = timeout
        self.name = cfg.model
        self.sha256 = f"{SHA_PREFIX}{cfg.model}"
        self.params = CloudParams(cfg.model, cfg.effort, endpoint=cfg.base_url)
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                import anthropic  # optional dependency: pip install ".[cloud]"
            except ImportError as e:
                raise CloudError(
                    'the Anthropic client is not installed (pip install ".[cloud]")', sticky=True
                ) from e
            quiet_sdk_logs()  # after the import, which reads ANTHROPIC_LOG
            try:
                self._client = anthropic.Anthropic(
                    api_key=self.cfg.api_key,
                    base_url=self.cfg.base_url,
                    timeout=self.timeout,
                    max_retries=0,  # Mabillon retries itself, logging each send (SentLog)
                    # Certificates from the computer's own store (tls_context), never
                    # SSL_CERT_FILE or SSL_CERT_DIR; trust_env=False keeps the HTTP library
                    # from reading them too. The SDK's client still takes the proxy settings
                    # (see the module docstring).
                    http_client=anthropic.DefaultHttpxClient(trust_env=False, verify=tls_context()),
                    **_no_tracing(anthropic),
                )
            except Exception as e:  # noqa: BLE001 - a bad local proxy or HTTP setting
                raise CloudError(
                    f"the Anthropic client could not be set up ({_error_text(e)})",
                    sticky=True,
                ) from e
        return self._client

    def prepare(self) -> None:
        """Build the client (CloudError if it cannot be), so nothing is logged as sent unless a
        request can actually go out."""
        self._get_client()

    def request(self, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        """The request body sent to the API, exactly (the key travels in a header, not here)."""
        return {
            "model": self.cfg.model,
            "max_tokens": self.params.max_tokens,
            "output_config": {
                "effort": self.cfg.effort,
                "format": {"type": "json_schema", "schema": api_schema(schema)},
            },
            "messages": [{"role": "user", "content": prompt}],
        }

    def generate_json(self, prompt: str, schema: dict[str, Any], params: Any = None) -> ModelOutput:
        client = self._get_client()
        quiet_sdk_logs()  # every send: a level lowered since the client was built is raised again
        start = time.perf_counter()
        try:
            resp = client.messages.create(**self.request(prompt, schema))
        except Exception as e:  # noqa: BLE001 - network, key, rate limit, server: all sticky
            raise CloudError(
                _error_text(e),
                sticky=True,
                retryable=is_retryable(e),
                plain=plain_failure(e, self.cfg.model),
                too_large=is_too_large(e),
            ) from e
        elapsed = time.perf_counter() - start
        served = getattr(resp, "model", None)
        blocks = getattr(resp, "content", None) or ()
        text = "".join(b.text for b in blocks if getattr(b, "type", "") == "text")
        u = getattr(resp, "usage", None)
        answer = ModelOutput(
            raw_text=text,
            parsed=None,
            error=None,
            prompt_tokens=int(getattr(u, "input_tokens", 0) or 0),
            completion_tokens=int(getattr(u, "output_tokens", 0) or 0),
            seconds=elapsed,
            served_model=_text_or_none(served),
            message_id=_text_or_none(getattr(resp, "id", None)),
            request_id=_text_or_none(getattr(resp, "_request_id", None)),
            stop_reason=_text_or_none(getattr(resp, "stop_reason", None)),
        )
        if served != self.cfg.model:
            # Only the model that passed the signed stance test may label, and a case's labels
            # never mix models, so an answer from any other model pauses the run.
            raise CloudError(
                f"the API answered as {served!r}, not {self.cfg.model!r}",
                sticky=True,
                response=answer,
            )
        if resp.stop_reason == "refusal":
            raise CloudError("the cloud model declined to answer", sticky=False, response=answer)
        if resp.stop_reason == "max_tokens":
            raise CloudError("the cloud model's answer was cut off", sticky=False, response=answer)
        if resp.stop_reason == "schema_enforcement_failed":
            # raised, since the callers read the raw text themselves and it can be whole JSON
            raise CloudError(
                "the cloud model's answer did not keep to the asked form",
                sticky=False,
                response=answer,
            )
        parsed, error = parse_json_output(text, schema)
        return replace(answer, parsed=parsed, error=error)


def _text_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value else None
