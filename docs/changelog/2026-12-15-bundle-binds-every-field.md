## 2026-12-15: verify-bundle binds every field of every table, or names it (#299)
- Changed: The fidelity validation (bar F5, baker/plans/bundle-hardening.md) edited every
  field of a bundle with bundle.json's hashes rewritten. On a scoped iOS 15 bundle 17 of 190
  fields still verified when edited (a phone's model, OS, zone and locator; the document's
  paragraphs; a claim's progress times and model-call count; who added a person; a source's
  extraction time; verdict citations that kept their meaning; withheld reasons), and on a full
  case01 bundle so did the phone's uncited records and any character put between a stored date
  and time. Now: each importer and the government document reader log `import.rows` after
  their last write (core/ingest/rows_digest.py: per table, its columns, row count and one
  SHA-256 over per-row hashes) and verify-bundle recomputes it, in a scoped bundle from the
  rows it holds and the row hashes withheld.jsonl now lists for the rest (so a scope claim in
  bundle.json cannot turn an edit into a note, and only record rows, in a scope without the records part, may be listed); the audit log writes every entry's time in UTC whatever zone the caller's clock is in; each claim's audit-log entry
  binds its run_claims row (`progress_sha256`); verify also checks that every stored UTC time is
  written exactly as Mabillon writes one, that verdict JSON is stored exactly as written, that a
  person was added by the expert its logged action names, that a withheld item's reason names a
  part the bundle left out, and that each pasted exhibit's excerpts and matches are what
  matching gives again (core/restore/store.derived_rows, now shared with matching).
  A source with no import in the log at all (neither its import entry nor its digest) now fails, where it was noted like a source imported before digests; only a source holding nothing but a government document and its paragraphs (read before documents were logged) is still noted, and NOT_BOUND lists it. Bundle JSONL is split only at "\n", so a text holding U+2028, U+2029 or U+0085 exports and verifies (export raised JSONDecodeError before; also on main). Versions: importers axiom 0.3.1, cellebrite 0.4.1, leapp 0.3.2, ufdr 0.4.1 and pipeline 0.2.1 name the new log entries; the document parser keeps govdoc-pdf/3, since the digest changes no paragraph it reads. verify.NOT_BOUND lists what no check binds (translations, which no released step writes; a
  left-out log entry's time, actor and action; a withheld item's exact part). Bundle format 1.3.0 (METHOD.md names the import check).
- Where: PR #299
- Verified: new tests/test_bundle_fields.py edits every column of every schema table in a full
  case01 bundle (with an alias, a defined event and a pasted exhibit) and the hosted bundle: each
  edit fails, except NOT_BOUND and the two tables no fixture fills (locations, bound by the
  import digest; translations); a new column fails it until bound or listed. tests/test_bundle.py
  and tests/test_restore_case01.py pass; a scoped bundle that lists a document paragraph, a phone, or a message while records are included as withheld fails. Free replay of the Hickman iOS 15 UFDR on this branch
  (no model calls, $0, cloud container, 2026-12-15): same verdicts as before (2 supported, 93
  unproven, 11 contradicted); its scoped bundle verifies; 190 of 190 field edits fail (was 173
  of 190) and 218 of 220 random edits (the 2 left are a left-out log entry's time, now listed). make eval identical to main 5d9e6bf (CI on
  f924dab: case01 model-free accuracy 1.00, 0 false supported; case02 aggregate 0.90, 0 false
  supported).
- Open: a scoped bundle grows by the left-out rows' hashes (iOS 15 default scope: 1.13 MB to
  1.83 MB, 18,875 row hashes). A scoped bundle without the phone's other messages cannot
  re-derive exhibit matches; verify notes it. Imported rows are bound to their import's digest, not re-parsed from the original files.
  Cases imported before this release carry no import digest: verify notes each such source.
- Affects: customer-facing claims (what a bundle lets someone re-check now covers every field;
  docs/bundle.md "What no check binds" lists the rest); capabilities (verify-bundle); privacy:
  none (the digest holds hashes and column names only); performance: one hashing pass over a
  source's rows at import, about 5 microseconds a row (0.01 s for the v5 iOS 17 LEAPP package
  whose LAVA database is 5.58 GB, 0.10 s for iOS 15 UFDR's 19,295 rows; cloud container,
  2026-12-15).
- Status doc: pending: in the bundle section, bundle format 1.3.0; verify-bundle binds each
  import's rows (import.rows), claim progress rows, time format, verdict JSON and exhibit
  matches, and lists what it does not bind (docs/bundle.md "What no check binds").
