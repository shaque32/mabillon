## 2026-12-31: A LEAPP run on one file is no full extraction
- Changed: LEAPP can be run on a single file (its manifest then says `param_type` file), such as a
  message database without the log beside it that holds its newest messages. Mabillon stored that as a
  full extraction, so "no contact" and "at most" could pass on it. It is a curated report now, with no
  extraction type, and shows no absence; docs/ingest/leapp.md already named only fs, tar, zip and
  gz. Found by the stricter import check (#418). LEAPP importer 0.4.8.
- Where: branch claude/project-thread-jc9qvd
- Verified: on 2026-12-31, cloud container, made-up files, no model: a run on one file with messages
  before and after the day claimed passed "no contact" and "at most 1" before, and neither now; fs, tar,
  zip, gz and tgz still pass both (tests/checks/test_held_messages.py). The LEAPP, held message and
  import check tests pass.
- Open: a case imported before 0.4.8 keeps the old label until its file is imported again.
- Affects: capabilities (an absence on such a file stays Unproven)
- Status doc: pending: in the version list, LEAPP importer 0.4.8
