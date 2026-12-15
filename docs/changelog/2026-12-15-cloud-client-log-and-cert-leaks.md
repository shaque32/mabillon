## 2026-12-15: Cloud client: no request bodies in logs, no certificate file from the environment; leak audit tests (#296)
- Changed: a privacy validation pass (plan: `baker/plans/validate-privacy.md` in the project
  files) found two ways a Fast case's excerpts could leave the encrypted case, both set by the
  computer's environment rather than by Mabillon. Both are closed in `core/llm/cloud.py`.
  - Logs: with `ANTHROPIC_LOG=debug` set, the Anthropic SDK wrote every request body (the
    filled-in prompt: claim, record, nearby messages) to the error stream, which the Mac app
    (`~/Library/Logs/Mabillon.log`) and the Windows shortcuts (`%LOCALAPPDATA%\Mabillon\Mabillon.log`)
    keep as a plain file. `quiet_sdk_logs()` now holds the SDK's and its HTTP library's loggers at
    WARNING before the client is built and before every send.
  - Certificates: the SDK's client trusted a certificate file or folder named in
    `SSL_CERT_FILE` or `SSL_CERT_DIR`, which any program on the account can set to let a proxy
    read the requests. The client is now built with `trust_env=False`, and the `cloud` and `bench`
    extras ask for `httpx2>=2.3` (earlier versions, which anthropic 1.x allows, used a bundled
    certifi file), so certificates come from the computer's own store. That moves the choice of an inspecting proxy from the user account
    to whoever administers the computer; it does not stop a proxy the computer itself trusts (a
    managed lab PC with TLS inspection can still read requests). A proxy in `HTTPS_PROXY` is
    still used, on anthropic 1.x (a test checks the tunnel request; an SDK major bump must pass
    it). Checked at this PR's head from the cloud container, keyless: a send answers 401 and
    GET / answers 404 from api.anthropic.com, so the run path still reaches the API.
  - `core/support/errors.py`: its docstring said Mabillon writes no log file; it now names the
    apps' Mabillon.log and what goes in it.
  - CI installs the `cloud` extra, so the tests that drive the real SDK (on a stand-in
    transport, no network, no spend) run instead of skipping, including two older ones in
    `tests/test_cloud.py`.
- Where: PR #296
- Verified: new `tests/test_privacy_leaks.py` (7 tests, 8 cases; Linux, Python 3.13, anthropic 1.17.0,
  2026-12-15). On the old `cloud.py` the log, logger-level and certificate tests fail, and pass
  with the fix; the proxy test checks the client still asks HTTPS_PROXY for a tunnel to
  api.anthropic.com; the store test checks httpx2 is 2.3 or later and, on a Mac or Windows PC,
  that the context is the operating system's (truststore). The others check behavior that already held and now has a test: (a) an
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
  (same SentLog path). `docs/SECURITY_PRIVACY.md` still says nothing about Mabillon.log or the
  proxy and certificate behavior: wording waits on Arsh.
- Affects: privacy
- Status doc: pending: section 5 (External services), under the #68 line add: "The cloud client
  trusts only the computer's own certificate store, never SSL_CERT_FILE or SSL_CERT_DIR, and uses
  a proxy set in HTTPS_PROXY; the SDK's debug logging is held off, so no request body reaches
  the app's log (#296, `tests/test_privacy_leaks.py`)." Section 8, item 7 (Pilot support):
  replace "Recent unexpected errors are kept in memory only, without messages; no log file." with
  "Recent unexpected errors are kept in memory only, without messages. Mabillon keeps no error
  log of its own; the Mac app and the Windows shortcuts keep what it prints in Mabillon.log
  (request paths and error types, no case text, `tests/test_privacy_leaks.py`)."
