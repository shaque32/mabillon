# Security and privacy

For firms, examiners and counsel deciding whether to install Mabillon. As of 2026-10-24 (what a
cloud request carries and its open limitations, section 5; #101, the cloud gate's first entry;
earlier text as of `main` `19d8461`, after #68 and #74).

**Each case chooses where its AI runs: Fast (Claude Opus through Anthropic, recommended) or on
this computer.** Nothing is pre-chosen, and Mabillon proposes claims or runs an audit only once
the examiner chooses. A case marked as concerning sexual material or conduct involving a minor
(or someone presented as one), or whose protective order does not allow cloud AI, runs on this
computer. Fast is gated on a model passing Mabillon's signed
stance test. Two have, at medium effort with the cloud stance prompt, stance v1.2 (`PROBE_PASSED`
in `core/llm/cloud.py`): Claude Opus 5.6, the recommended one, and Claude Opus 5.5. The examiner
chooses one of them for each case. A Fast case sends one question at a
time to Anthropic for every model step, as below; a case on this computer sends nothing.
Statements about what a Fast case sends are marked "Fast case".

## 1. Data flow

```
 Expert's computer (everything happens here, except a Fast case's model questions)
 ┌─────────────────────────────────────────────────────────────────────────────┐
 │                                                                             │
 │  Original files ──read-only, SHA-256──▶ Case folder                          │
 │  (government PDF,                       ├─ inputs/   copies (AES-256-GCM     │
 │   Cellebrite / AXIOM                    │            if the case is encrypted)│
 │   reports)                              ├─ case.db   records, claims, labels,│
 │   never modified                        │            decisions, audit log    │
 │                                         │            (SQLCipher if encrypted)│
 │                                         ├─ case.key  case key, wrapped       │
 │                                         └─ case.json case name etc. (plain)  │
 │                                                ▲                             │
 │  Local model (Qwen3-14B, pinned SHA-256) ◀──────┤ claims, assumptions,       │
 │  (a case on this computer)                      │ stance labels, AI review   │
 │  Browser ◀── http://127.0.0.1 only ──▶ Mabillon screen                          │
 │                                                 │                            │
 │  Report (plain HTML) ◀── saved only when the expert downloads it             │
 │                                                                             │
 └───────────────────────────────┬─────────────────────────────────────────────┘
                                 │ Fast case only (Opus 5.6 or 5.5 at medium, the models
                                 │ that have passed the gate): one question per model
                                 │ step (claim proposal, assumption filling, stance
                                 │ label, AI review), sent up to 3 times on a network
                                 │ error, timeout, 408, 409, 429 or 5xx; each send
                                 │ logged first
                                 ▼
                     api.anthropic.com (Claude, a key from an organization with zero
                     data retention in writing)
```

| Data | A case on this computer | Fast case |
|---|---|---|
| Original evidence files | Stay on the computer, never modified | Same. Never sent |
| Case database (all records, claims, decisions, audit log) | Stays on the computer | Same. Never sent |
| Claim proposal, assumption filling, optional AI review | Local model | The case's Claude model (Opus 5.6 or 5.5). Claim proposal sends the government document one paragraph at a time, with the earlier sentences or table rows it cites; assumption filling sends the claim, its paragraph, the check templates and the case's channel names; AI review sends the assumption, the quoted words and the messages around them. Each send logged before it goes |
| Claim search (what do the records show for each part of this claim?) | Does not run: its prompt does not fit the local model's window | The same Claude model. Each request holds the claim, the document's paragraphs that explain it, an outline of the case and the results of the searches asked so far, up to 100,000 characters of them; up to 9 requests a claim. Each send logged before it goes |
| Stance labels (does this record support, contradict or complicate this assumption?) | Local model | The same Claude model. Each request holds the filled-in stance prompt: the assumption, one record, its nearby messages, the claim text and, for a group chat, the member list. A send that fails on a network error, timeout, 408, 409, 429 or 5xx is sent again, up to 3 sends in all, each logged before it goes |
| Report | Written only where the expert saves it | Same |
| Telemetry, analytics, crash reports, accounts, license server | None | None |

Install-time downloads, before any case exists:

- **Model file (both platforms):** checked against its pinned SHA-256 before use; a file with any
  other hash is refused.
- **Windows:** Python and Mabillon's packages ship inside the installer, so Setup itself downloads
  only the optional model. The installer is built in CI: the embedded Python and the model runtime's
  source are pinned by SHA-256 (`packaging/windows/pins.json`); the CUDA toolkit is pinned by
  version only, and Mabillon's other Python packages come from PyPI without hash pinning. Check the installer's own SHA-256 before
  running it.
- **Mac:** the installer runs uv's install script from astral.sh, lets uv fetch Python 3.12, and
  installs Mabillon's Python packages and the model runtime (`llama-cpp-python`, version pinned) from
  the package index. **These are not hash-pinned**: they trust astral.sh, the Python download
  source and PyPI over HTTPS. A firm that needs more can read `packaging/mac/install.sh` before running it, or wait
  for a signed Mac package (not built yet). Copying an installed `~/Mabillon` folder to another Mac is
  not supported: the environment and launchers hold paths from the computer that installed it.

An offline computer can take the model from a USB drive.

## 2. Encryption at rest

Full design: `docs/encryption.md`.

- **What is encrypted.** `case.db` with SQLCipher 4 (AES-256 per page, HMAC-SHA512 per page) and
  every file in `inputs/` with AES-256-GCM in authenticated 1 MiB chunks.
- **Default.** New cases made in the browser are encrypted by default (the box can be unticked).
  `mabillon init` on the command line and the synthetic demo make plain cases. An existing plain case
  is never encrypted silently; the expert presses "Encrypt this case" or runs `mabillon encrypt`.
- **Not encrypted.** `case.json`, so a locked case can be listed. It holds the case name, when the
  case was made, who made it (the name entered on the screen), the claim order (claim ids only) and
  the timeline tolerance and gap settings. Don't put a client's name in the case name if that
  matters. In an encrypted case each file imported from the screen is renamed in `inputs/` to a
  random name (`input-` and 24 hex digits) once its import is stored; its real name is then only
  in the encrypted database. While the import runs, or if Mabillon stops during it, the copy
  carries the name it was uploaded with. A reproducibility bundle exported from a plain case is a
  plain zip; from an encrypted case it is encrypted. On a Mac or Linux, case folders and backups
  made by this version are readable by this account only, and older ones in Mabillon's own
  folders are made so when Mabillon starts. Older cases in a folder you chose keep the permissions
  they had. On Windows, a case under the user's own folder (the default)
  is protected by that folder's permissions; a cases folder placed elsewhere keeps the permissions
  of where it is. Still not encrypted: the names of files under `inputs/` imported before the case was encrypted (they
  keep their original names, so rename files that identify a client or exhibit before uploading
  to a plain case), downloaded reports, and anything on screen while a case is unlocked.
- **Hashes** are of the plain bytes, so a file's SHA-256 matches the original whether or not the
  case is encrypted.
- Use the computer's own disk encryption too (FileVault, BitLocker). Python cannot guarantee memory
  is wiped, and an SSD can keep old blocks of a case that was encrypted after it was made.

## 3. Key handling

- **Case key.** Each case has its own random 256-bit key. It is never stored in the clear:
  `case.key` holds it wrapped with AES-256-GCM twice, once under a key derived from the expert's
  passphrase (scrypt) and once under a recovery key shown once, when the case is encrypted.
- **Unlocked key.** Lives only in the memory of the running Mabillon. Stopping Mabillon or pressing
  "Lock this case now" locks the case. The OS keychain is not used.
- **Passphrase entry.** The command line asks for it in the terminal. It is never read from an
  option or an environment variable, so it stays out of shell history.
- **Lost both passphrase and recovery key.** Nobody can open the case, Mabillon included.
- **Cloud API key (Fast case).** The Anthropic key the expert saves: one Mabillon supplies from its own
  Anthropic organization, which has zero data retention in writing, or the firm's own key if its
  organization has the same. Mabillon runs no server and never sees the requests: they go from this
  computer straight to Anthropic. It is read from `$MABILLON_ANTHROPIC_API_KEY`; or, in an encrypted
  case where the expert chose Only this case, from the key saved in that case, sealed with AES-256-GCM under the case key, so it is unreadable while the case is
  locked; or from `~/.mabillon/cloud.json` (`~/.baker/cloud.json` on a computer set up before the
  rename), an owner-only (0600) plain file, where a key saved for every case goes. The key travels in a
  request header and is never written to the audit log.

## 4. Retention and deletion

**On the computer.** Mabillon deletes nothing on a schedule. A case is kept until the expert deletes
it. Mabillon has no "delete case" button: delete the case folder (under `~/Mabillon/cases` by default),
plus any backups of it (`~/Mabillon/backups` by default, and wherever you copied them), any downloaded reports, any request draft downloaded from the case
(`mabillon-request-draft.txt`: file names, device labels, extraction details, hashes) and any
`mabillon ufdr-check` output folder (`ufdr-check-private.md` holds sample records), any
reproducibility bundle exported from the case, and `Mabillon.log`. Outside the case folders
Mabillon writes:
- small settings under `~/.mabillon` (`~/.baker` on a computer set up when the product was called
  Baker): `model.json` (which model file to use), `model-check.json` (the model file's checked
  hash), `speed.json` (seconds per model call), `reviewer.json` (the examiner's name, so it is not
  asked again), `screen/<port>.key` (the running screen's key, owner-only, removed when Mabillon
  stops) and, if the expert saves an Anthropic key for every case (or outside a case), `cloud.json`, which holds the
  key;
- a log, `Mabillon.log`, when Mabillon runs as the Mac app (`~/Library/Logs/Mabillon.log`) or from
  the Windows Start menu (`%LOCALAPPDATA%\Mabillon\Mabillon.log`): the pages opened (by address,
  without record ids), error types and start and stop lines. It never holds case text; a test
  runs a whole encrypted case and checks it;
- while a LEAPP database over 2 GB is imported, a plain temporary copy of it in the system's
  temporary folder, removed when the import ends (`docs/encryption.md`).

None of the settings files holds case content. Each case folder also has
`case.db.anchors.jsonl`, unencrypted, beside `case.db` (audit-log entry numbers and hashes, no case content).

For an encrypted case, first lock it ("Lock this case now") or stop Mabillon, because a running Mabillon
keeps an unlocked case's key in memory. Then destroy `case.key` and every copy of the recovery key,
and check that the case no longer opens. The case database and the input file contents are then
unreadable. `case.json` (case name, examiner name, times) and the names of any input files imported
before the case was encrypted stay readable, so delete the case folder and every backup of it to remove those too. The old plain files of a case encrypted after it was made may remain in free SSD blocks;
disk encryption covers that.

**At Anthropic (Fast case only).** Requests go to the Claude API under an Anthropic organization with zero
data retention in writing (Mabillon's, or the examiner's own), so Anthropic's terms for that
organization apply, not Mabillon's. Read them rather than our summary:

- [How long Anthropic stores an organization's data](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data)
- [API and data retention, including zero data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention)
- [Commercial Terms](https://www.anthropic.com/legal/commercial-terms)

Checked 2026-10-15 on the API retention page: under a zero data retention (ZDR) arrangement
Anthropic does not store prompts or responses at rest after the response is returned; ZDR is
requested per organization from Anthropic, so Mabillon cannot turn it on; and if a request is flagged
by Anthropic's trust and safety systems, inputs and outputs may be kept for up to 2 years. The
Commercial Terms say Anthropic may not train models on customer content from its services. Check
the current pages before relying on any of this.

## 5. Cloud policy

A case runs every model step on the cloud only when the examiner chose Fast and **all** of these
hold; otherwise it waits with the reason, or runs on this computer if the examiner chose that:

1. The expert attests, for this case, that "This case's protective order (or the court's or the
   government's written consent) allows excerpts of its evidence to be sent to Anthropic for AI
   processing. The Anthropic key used for it belongs to an organization with zero data retention
   in writing. My client has given informed consent. This case does not concern sexual material
   or conduct involving a minor, or someone presented as a minor." The attestation, who made it
   and when go into the case's hash-chained audit log. A case attested under earlier words must
   choose again.
2. The case is **not** marked as concerning sexual material or conduct involving a minor, or
   someone presented as a minor (for example child sexual abuse material, enticement, sextortion
   or trafficking). Child sexual abuse material stays in the government's control (18 U.S.C.
   3509(m)). A provider that learns of apparent child sexual abuse material, enticement of a
   minor or child sex trafficking must report it to NCMEC (18 U.S.C. 2258A), and Anthropic may
   keep a request its safety systems flag for up to 2 years. So a marked case never uses cloud,
   whatever the attestation says.
3. An Anthropic key from an organization with zero data retention in writing is set up. For Claude
   Opus 5.6, Anthropic must also have approved that organization to use it with zero data retention.
   Without that approval Anthropic refuses the first question, the audit pauses, and Mabillon says
   to choose Claude Opus 5.5 or this computer. Do not turn data retention on to get past this:
   Anthropic would then keep what the key's workspace sends for 30 days. Mabillon cannot see an
   account's retention setting.
4. The model passed Mabillon's signed stance test at its configured effort with the cloud stance
   prompt, and Arsh signed its entry. Two have, at medium effort with stance v1.2: Claude Opus 5.6
   (tested 2026-12-31: 11 of 11 contradicts right on the signed set and 14 of 14 on new items) and
   Claude Opus 5.5 (signed 2026-10-20). With the earlier prompt, v1.1, Opus 5.5 scored 73% contradicts precision against
   a 90% bar (2026-10-15); with v1.2, 10 of 10 on the signed set, and no wrong contradicts on new
   items. With another model, another effort or a changed cloud prompt, the case waits and says why,
   until you fix it or choose this computer.

Further rules for a Fast case:

- **No mixed models.** In a Fast case every answer of every model step comes from the cloud. If
  the cloud fails, the audit pauses; the examiner retries, or chooses this computer and the whole
  case runs again locally.
- **Logged before sent.** Each request body is written to the case's audit log (`cloud.sent`)
  before it is sent. If that entry can't be written, nothing is sent.
- **Pinned endpoint.** Only `https://api.anthropic.com`; a stray `ANTHROPIC_BASE_URL` cannot
  redirect case data. If the computer has a proxy set (`HTTPS_PROXY` or `ALL_PROXY`, or the Mac or
  Windows proxy settings), the connection goes through it; `NO_PROXY` can send it direct.
  Certificates come from the computer's own store, never from a file named in
  `SSL_CERT_FILE`. A proxy that the computer trusts to inspect encrypted traffic, common on
  managed lab computers, can read the requests: ask the firm's IT before a Fast case on such a
  computer, or run it on this computer.
- **No request bodies in logs.** The cloud library's own debug logging is kept off, so no request
  reaches `Mabillon.log` even if `ANTHROPIC_LOG` is set.
- **Same checks.** A cloud answer must be valid JSON and its quote must pass the verbatim check,
  exactly like a local answer. Cloud labels never set verdicts.

**What one cloud request carries (Fast case).** One request per (assumption, record) pair,
the filled-in cloud stance prompt and nothing else (`core/audit/stance.py` `create`,
`core/audit/prompts/stance_cloud.md`):

- the claim's text, as the government document states it, for an assumption that refers to "the
  claim";
- the assumption, with people, phones and accounts by the names the case gives them
  (`core/audit/readable.py`);
- the record's full text: a message's body, or the rendered line of a call, contact or
  attachment (for an attachment, its file name, never the file);
- up to 20 messages on each side of the record (same chat, or for a call the same phone by
  time), each with its device-local time, sender line and full text, and for a chat record a
  line listing up to 20 of the chat's members (`core/audit/context.py`). Sender and member lines
  carry app handles, phone numbers, the names the phone saved for them, and the people an
  expert confirmed for an account;
- the model name, effort, answer length limit and the answer's JSON schema.

The other steps send only what their signed prompts name: claim proposal, one paragraph
of the government document at a time with the earlier sentences or table rows it cites
(`core/audit/prompts/claims.md`); assumption filling and the testability
step, the claim, its paragraph, the check templates, the case's channel names and, for the
testability step, what the claim's words mean in the case (`assumptions.md`,
`agent_testability.md`); the AI reviewer, the assumption, the quoted words and the messages
around them (`reviewer.md`).

The claim search sends more than any other step, because the model reads search results. For each
claim the rules left unproven it sends up to nine requests (`core/audit/claim_search.py`,
`core/audit/prompts/claim_search.md`). Each holds:

- the claim, and up to ten paragraphs of the government document that explain it (its own, the one
  before it, and those that define its names), each up to 1,500 characters;
- an outline of the case: each phone's label, model, system, time zone and source file name; each
  app with its message and call counts and first and last times; the people the case names, with
  other names and the accounts an expert tied to them; numbers and accounts the examiner entered
  under the document's names; dated case events; and up to 12 messages, in full, whose words suggest
  that somebody other than the phone's owner was writing;
- the results of the searches the model asked for so far, up to 100,000 characters. A line holds a
  message's text, sender, receiver, chat, time, app and attached file names, or a call's or a
  contact's details, for any record in the case that matches, not only those near a quote. It also
  holds the record's id, which names its place in the source file (such as `Chats!948`);
- the model's last answer, when code refused it, and why.

No request carries an input file, the case database, a file hash, the case's name, the examiner's
name or any other case's data. Only the claim search's requests carry records' ids, which name their
place in the source, and source file names. Each request's body is in
the case's audit log exactly as sent (`cloud.sent`), so the examiner can show what went out, and
each answer's API request id, message id and the model the API says answered are logged with it
(`cloud.received`).

**Open limitations (Fast case).** Before a first real case that uses cloud AI, check each:

1. **Zero retention is the organization's agreement, not something Mabillon can see.** It holds
   only under a written ZDR agreement with Anthropic, and flagged requests may be kept up to 2
   years even then (above).
2. **Only a key saved into an encrypted case is sealed.** Such a key is sealed under the case key.
   A key in `$MABILLON_ANTHROPIC_API_KEY` (read first, for every case) or in
   `~/.mabillon/cloud.json` (owner-only but unencrypted, used when the case holds no key of its
   own) is not, even when the case itself is encrypted. A machine set up before the rename may
   still use `$BAKER_ANTHROPIC_API_KEY` or `~/.baker/cloud.json` the same way. To keep the key
   sealed, save it in the encrypted case with **Use it for: Only this case**, and leave the
   variable and the file unset.
3. **The attestation is self-certified.** Mabillon records who attested, when and the exact words,
   but cannot check the protective order, the government's consent or the client's consent.
4. **Hosted labels cannot be regenerated.** The same request to the same model can answer
   differently later. What can be re-checked is the recorded labels and the rules applied to them
   (the reproducibility bundle, `docs/bundle.md`). The report says so in its "What can be checked
   again" section.
5. **A proxy the computer trusts can read requests.** See Pinned endpoint above.
6. **On Windows the saved key is protected only by the user account.** A key saved for every case
   sits in a plain file in the user's profile folder. Windows' folder permissions keep other
   non-administrator accounts out, but any program running as this user, and any administrator,
   can read it. Mabillon limits the harm: each pilot examiner gets their own key with a spending
   cap, and it is turned off when the pilot ends. Encrypting it with Windows' own key protection
   (DPAPI) is not done yet.

**For a case where the tool's reliability may be challenged in court,** running on this computer is the
safer choice: the local model's file is pinned by SHA-256 and run with a fixed seed, nothing
leaves the computer, and no third party holds any of the case. Choosing cloud AI is the
examiner's and counsel's call per case.

Whether cloud AI may be used is a decision for the case's protective order and counsel. This
document is not legal advice.

## 6. How to verify the network claim

**Read the tests.** These run on every CI push, on Ubuntu and Windows:

| Test | What it checks |
|---|---|
| `tests/test_govdoc.py::test_core_makes_no_network_imports` | No file in `core/` imports `socket`, `ssl`, `urllib`, `http`, `requests`, `httpx`, `aiohttp`, `ftplib` or `smtplib`, except that `core/llm/cloud.py` imports `ssl` to check the cloud provider's certificate |
| `tests/test_llm_runtime.py::test_core_llm_has_no_network_imports` | No file in `core/` imports `requests`, `httpx`, `urllib`, `socket` or `huggingface_hub`, and only `core/llm/cloud.py` may import `anthropic` |
| `tests/test_cloud.py::test_only_the_cloud_file_in_core_imports_a_network_client` | `core/llm/cloud.py` is the only file in `core/` that imports the Anthropic client |
| `tests/test_review_screen.py::test_screen_code_imports_no_network_client` | The screen and report code import no network client |
| `tests/test_review_screen.py::test_the_whole_flow_makes_no_network_call` | A full review, re-decide and report download with every socket connect and DNS lookup made to fail: none is attempted |
| `tests/test_review_screen.py::test_server_binds_loopback_only_and_answers` | The screen binds 127.0.0.1 only |
| `tests/test_packaging.py::test_no_network_tool_ships_in_core` | The Windows installer script downloads with the model's pinned SHA-256 (`DownloadTemporaryFile`, `ModelSha256`), and no `core/` file names Hugging Face. The test does not prove the model is the installer's only download; that comes from reading `packaging/windows/baker.iss`, whose two download calls (`DownloadPage.Download` in `NextButtonClick` and `DownloadTemporaryFile` in `PlaceModel`, interactive and silent) both fetch the model and only when the expert ticks the box |

Run them yourself from a source checkout (7 passed on 2026-10-15, Linux, main `19d8461` plus #82):

```
python -m pytest -q \
  tests/test_govdoc.py::test_core_makes_no_network_imports \
  tests/test_llm_runtime.py::test_core_llm_has_no_network_imports \
  tests/test_cloud.py::test_only_the_cloud_file_in_core_imports_a_network_client \
  tests/test_review_screen.py::test_screen_code_imports_no_network_client \
  tests/test_review_screen.py::test_the_whole_flow_makes_no_network_call \
  tests/test_review_screen.py::test_server_binds_loopback_only_and_answers \
  tests/test_packaging.py::test_no_network_tool_ships_in_core
```

**Watch the computer.** The tests check Mabillon's own code, not the inside of the libraries it uses
(the model runtime, PDF and OCR libraries). To check everything, observe the running program:

1. Turn off Wi-Fi and unplug the network, then run the demo and a synthetic audit. Both work
   offline.
2. Or, with the network on, list Mabillon's connections while an audit runs. Mac:
   `lsof -i -n -P | grep -i python`. Windows (PowerShell): `Get-NetTCPConnection | Where-Object
   OwningProcess -in (Get-Process python).Id`. The only entries should be the screen listening on
   `127.0.0.1:8765` (8766 for the demo) and your browser's connections to it.
3. A firewall that asks per connection (for example Little Snitch on a Mac) shows the same.

`mabillon serve --open` asks the operating system to open your browser at the local address; that is
the browser's connection to 127.0.0.1, not an outside one.

A Fast case adds HTTPS connections to `api.anthropic.com` (through the computer's proxy, if one is
set), and only those; each request appears in the case's audit log as `cloud.sent`, before it is
sent. A test sends a whole synthetic case through the real cloud library to a stand-in network
and checks that every request went to that address and matches its log entry byte for byte.

## 7. Other safeguards

- Inputs are opened read-only and SHA-256 hashed on import. In the browser workflow, a copy whose
  bytes no longer match the upload's hash is refused before anything parses or stores it: the
  screen says the file changed, with both hashes, the copy is deleted and the case database is
  unchanged (#88). Nothing should change a copied input, so if you see that error, check the case
  folder.
- The local model file is checked against its pinned SHA-256 before loading.
- The screen accepts requests only from the same computer and loads nothing from outside: no
  scripts, no CDN.
- Every review decision (evidence, verdicts, claims, stipulations) is written to a hash-chained
  audit log under the examiner's name, anchored in a file beside the database. The claim order
  on the setup page is saved in `case.json`, and each move of a claim in it is logged
  (`claim.move`). Each backup made with "Back up this case" or `mabillon backup` is logged
  (`case.backup`, with the folder it went to). Each case page the examiner
  opens is logged there too, as a page view (time, name, page, item ids and the source location
  of an opened evidence record, no record text); it stays in the case database, encrypted with
  it, and is never sent. The log is checked on open and before every report, and a failure blocks the case. The
  report prints the result and the last hash (see `docs/METHODS.md` for what the chain does and doesn't detect).
- The Windows installer is code-signed (Microsoft Artifact Signing, publisher Shayan Haque);
  only builds of `main` sign. Check its SHA-256 and the publisher before running it
  (`docs/install.md`).
