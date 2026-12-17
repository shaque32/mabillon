## 2026-12-15: Cloud client: no request bodies in logs, no certificate file from the environment; leak audit tests (#296)
- Changed: a privacy validation pass (plan: `baker/plans/validate-privacy.md` in the project
  files) found two ways a Fast case's excerpts could leave the encrypted case, both set by the
  computer's environment rather than by Mabillon. Both are closed in `core/llm/cloud.py`.
  - Logs: with `ANTHROPIC_LOG=debug` set, the Anthropic SDK wrote every request body (the
    filled-in prompt: claim, record, nearby messages) to the error stream, which the Mac app's launcher
    (`~/Library/Logs/Mabillon.log`) and, on Windows with no console, Mabillon itself
    (`%LOCALAPPDATA%\Mabillon\Mabillon.log`, `cli/main.py`) keep as a plain file. `quiet_sdk_logs()` now holds the SDK's and its HTTP library's loggers at
    WARNING before the client is built and before every send.
  - Certificates: the SDK's client trusted a certificate file or folder named in
    `SSL_CERT_FILE` or `SSL_CERT_DIR`, which any program on the account can set to let a proxy
    read the requests. The client now gets its certificates from `tls_context()` in
    `cloud.py`: the operating system's verifier (truststore) on a Mac or Windows PC, OpenSSL's
    compiled-in locations on Linux (the distribution bundle when those are missing or
    empty, or a bundle OpenSSL will not load, the next one), and `trust_env=False` keeps the
    HTTP library from reading the variables. Left to the library this varied by version (httpx2 before 2.3 used a bundled
    certifi file; on Linux, truststore reads both variables at each handshake), so the choice
    is made in Mabillon's code; the `cloud` extra names `truststore` and `httpx2>=2.3`. That moves the choice of an inspecting proxy from the user account
    to whoever administers the computer; it does not stop a proxy the computer itself trusts (a
    managed lab PC with TLS inspection can still read requests). A proxy in `HTTPS_PROXY` is
    still used, on anthropic 1.x (a test checks the tunnel request; an SDK major bump must pass
    it). Checked at this PR's head from the cloud container, keyless: a send answers 401 and
    GET / answers 404 from api.anthropic.com, so the run path still reaches the API.
  - Traces: anthropic 1.14 and later can record OpenTelemetry traces, and with
    `ANTHROPIC_OPEN_TELEMETRY_TRACES_CONTENT_MODE=content` in the environment put each
    request's messages on them for any tracer the process has. The client is now built with
    `open_telemetry=False` where the SDK has the option (older 1.x SDKs record no traces).
  - `core/support/errors.py`: its docstring said Mabillon writes no log file; it now names the
    apps' Mabillon.log and what goes in it.
  - CI installs the `cloud` extra, so the tests that drive the real SDK (on a stand-in
    transport, no network, no spend) run instead of skipping, including two older ones in
    `tests/test_cloud.py`.
  - `tests/test_govdoc.py`'s guard against network imports in `core/` now allows exactly one:
    `ssl` in `core/llm/cloud.py`, for `tls_context()`; any other is still refused.
- Where: PR #296
- Verified: new `tests/test_privacy_leaks.py` (10 tests, 11 cases; Linux, Python 3.13, anthropic 1.17.0,
  2026-12-15). On the old `cloud.py` the debug log case, the logger-level test and the certificate
  test fail, and pass with the fix (the info log case passed already: at INFO neither library
  logs a body; it guards against that changing); the proxy test checks the client still asks HTTPS_PROXY for a tunnel to
  api.anthropic.com; a handshake test names an inspecting proxy's authority in both variables and
  points api.anthropic.com at a stand-in holding a certificate it signed: the client refuses the
  handshake and the stand-in reads nothing (with the library's default context, or truststore on
  Linux, the request arrives, checked 2026-12-15); the store test checks the context is
  truststore on a Mac or Windows PC; on Linux, an empty, unhashed or unloadable compiled-in store
  falls through to a distribution bundle, and with the content mode set the built client's
  traces are off (both fail on the code before the fix). The others check behavior that already held and now has a test: (a) an
  encrypted case on this computer, through the real screen server: three uploads, claims, a full
  audit, every page, report and bug report, lock, with an API key in the environment and in
  `~/.mabillon/cloud.json`: no socket connect or name lookup except the screen's own, no cloud
  client built, no case text (message bodies, government-document paragraphs, claims; over 50
  markers) in stdout or stderr, in any file under home or the temporary folder outside the case,
  or in the locked case folder; planting a leak into the server's output or a temp file makes it
  fail; (b) a cloud stance run of synthetic case01 on the real SDK with a recording transport:
  498 requests, all to api.anthropic.com/v1/messages, each already in the audit log when sent,
  logged bodies equal to sent bodies in order, the key in no body, and a planted record no
  claim's search reaches in no request (moved next to a retrieved record, it is sent as context,
  so the check can fail). `tests/test_cloud.py`, `tests/test_llm_runtime.py`: pass.
- Open: the leak scan runs on CI's Linux and Windows jobs, not on a Mac install; the LEAPP plain
  temp copy for databases over 2 GB is still there (disclosed in `docs/encryption.md`); claim
  proposal, assumption filling and the AI reviewer on the cloud are not in the byte-for-byte test
  (same SentLog path). The `docs/SECURITY_PRIVACY.md` sentence that case folders and backups are
  readable by this account only waits for the local-hardening PR that makes it true. Caveat to
  the approved section 2 wording (CodeRabbit, verified): if the random rename fails
  (`os.replace` error, `core/casework/cases.py` `_hide_name`), the import still succeeds and the
  copy keeps its uploaded name; the local-hardening PR is to surface that to the examiner.
- Affects: privacy; customer-facing claims (`docs/SECURITY_PRIVACY.md`, wording approved by Arsh
  2026-12-15: files outside the case folders including Mabillon.log and the LEAPP temp copy;
  proxy, certificate store and the inspecting-proxy limit, added as open limitation 5; no
  request bodies in logs; import-time file names and plain bundles from plain cases; bundle and
  Mabillon.log on the delete list; the byte-for-byte cloud test)
- Status doc: pending: section 5 (External services), under the #68 line add: "The cloud client
  trusts only the computer's own certificate store, never SSL_CERT_FILE or SSL_CERT_DIR, and uses
  a proxy set in HTTPS_PROXY; the SDK's debug logging and its OpenTelemetry tracing are held
  off, so no request body reaches the app's log or a trace (#296, `tests/test_privacy_leaks.py`)." Section 8, item 7 (Pilot support):
  replace "Recent unexpected errors are kept in memory only, without messages; no log file." with
  "Recent unexpected errors are kept in memory only, without messages. With no console, what
  Mabillon prints goes to a Mabillon.log (on Windows Mabillon writes it, in
  %LOCALAPPDATA%\Mabillon; the Mac app's launcher writes ~/Library/Logs/Mabillon.log): request
  paths and error types, no case text (`tests/test_privacy_leaks.py`)."
