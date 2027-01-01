# Import check: the scored run (bars I1, I2, I6)

Who: a fresh session that did not write the checker, on `main` at the merge commit of #319
for the UFDRs, and at the merge commit of the LEAPP field-sample PR for the LEAPP zips (or a
later commit the overseer names). Nobody runs the checker on these packages before then.
Never open anything under `baker/validation/v6/`, the Digital Corpora Android 10, iOS 13.3.1 or
iOS 13.4.1 images, or the sealed Cellebrite CTF sets.

## Inputs

Public Cellebrite Reader 7.48 packages (Josh Hickman's public images; report.xml only), in
project files at `/mnt/project-files/baker/ufdr-public/packages/`:

| Package | SHA-256 | report.xml |
|---|---|---|
| a12.ufdr (Android 12) | bf09fbe358ebb5c68eed1b3d5e2c0c503ce8a76586c0923940e6ac206ee35682 | 1,386,901,507 bytes |
| a13.ufdr (Android 13) | 4e35731ce028cc184bfdb179023f7fe6e033c2157f897f9533fc36f0adb6a675 | 969,208,812 bytes |
| ios.ufdr (iOS 15.3.1) | affc8bfe406375cd94c0e55ae62c8f4d8e50b8a92564d4e62406231f17068335 | 1,963,252,861 bytes |

LEAPP (the v5 LAVA zips of public Digital Corpora phones, as the overseer named them), in
`/mnt/project-files/baker/validation/v5/heldout/` (hashes in its `SHA256SUMS`):

| Package | SHA-256 |
|---|---|
| a14.zip (ALEAPP, Android 14) | 03004ff7a4967814735bd3044ffce1eb3d65109f2e4dd10c26f6d690133f0ea5 |
| ios17.zip (iLEAPP, iOS 17.3) | d8847fa3c76031a1a8976a1636135775d9e4347b075c00522c3a585320ceb0a3 |

ios17.zip is kept as six parts: `cat ios17-parts/ios17.zip.part* > <scratch>/ios17.zip`, then
check its hash. Its database unpacks to about 5.6 GB and the check unpacks it twice (the import
and the plain side), so allow about 12 GB free on disk.

Check each hash first (`sha256sum`); a package that differs is not run.

## Seed

`--seed-commit <merge commit>`: the seed is the first 8 hex digits of that commit read as a
number, so nobody could compute the sample before the merge. UFDRs: #319's merge commit
(2d77f71f). LEAPP: the merge commit of the LEAPP app-tables PR (import_check 1.3.0), which
samples the phone's own tables again and the app tables in an order of their own. After any
importer fix, the next scored run uses the fix's merge commit.
Record the commit in the results.

## Python

The plain reader for `ios.ufdr` runs on Python 3.13 (`--plain-python python3.13`): Python
3.12's expat refused that 1.96 GB report.xml in the fidelity trace. a12 and a13 run on the
default interpreter. `result.json` records both versions. If the plain reader fails on a
package, that package's I1 and I2 are "not run": never substitute Mabillon's importer or
ufdr-check for it.

## Commands

From the repository root, one package at a time (each copies report.xml out, so allow about
twice its size free on disk):

```
python -m eval.validation.import_check ufdr <packages>/a12.ufdr <out>/a12 --seed-commit <sha>
python -m eval.validation.import_check ufdr <packages>/a13.ufdr <out>/a13 --seed-commit <sha>
python -m eval.validation.import_check ufdr <packages>/ios.ufdr <out>/ios --seed-commit <sha> \
    --plain-python python3.13
python -m eval.validation.import_check leapp <heldout>/a14.zip <out>/a14 --seed-commit <sha>
python -m eval.validation.import_check leapp <scratch>/ios17.zip <out>/ios17 --seed-commit <sha>
```

`<out>` = `/mnt/project-files/baker/validation/ingestion/import-check-<date>/`.

## Hand read (the common-mode check)

`import_rules.py` was written by the importer's author, so a misreading can sit on both sides.
For each UFDR, read every locator in `sample.json`'s `hand_read` (30 drawn from the seeded
order, then one record of each app and kind those 30 miss, drawn by the same seed: the earliest
in that kind's seeded order, never a chat's first message as such; every defect so far was one
app's or one chat shape's) straight from
`<out>/<pkg>/plain/report.xml` (the locator is an XML path, docs/ingest/ufdr.md "Ids and
locators") and compare each with its row in `<out>/<pkg>/case.db` by SQL, without
`import_rules.py` or `dump_ufdr.py`. Check every field: party (sender and recipients, or caller
and callee), direction, time (raw, UTC, offset), text, app, thread, attachment names and hashes,
record state, forwarded and bookmarked marks, source_ref; calls also duration
(absent is NULL, never 0); contacts name and identifiers. A record listed as a repeat or held
twice must be absent from the database. Write `hand_read.md`: locator, each field right or
wrong, and what the XML says where wrong.

For each LEAPP zip, read every locator in `sample.json`'s `hand_read` (30 drawn from the phone
tables' order, then one per app and kind they miss, the earliest in the phone tables' order or
else in the app tables' order, `app_order`: every app chat and call table met is read by hand
at least once per kind) straight from the
LAVA database in `<out>/<pkg>/lava/` with any SQLite reader, without `leapp_rules.py` or
`dump_lava.py`. A locator is `<table>/<column>=<value>` or `<table>/rowid=<n>`
(docs/ingest/leapp.md); the manifest's `column_map` gives each column's header. An SMS or iOS
message is every row with that Message Row ID or MSG ID; a Google Messages message is the rows
sharing its conversation, time, direction and sender. An app chat or call record is one row
(`<table>/rowid=<n>`); its columns are the ones docs/ingest/leapp.md "Other chat apps" and "App
calls" name (a chat's through the manifest's `data_views.conversation`, ALEAPP Telegram's through
the columns the docs list), and a Telegram row whose text is a call notice is a call, never a
message. Compare every field with its row in
`<out>/<pkg>/case.db`, as for a UFDR: times are LEAPP's UTC epoch seconds, stored with offset 0
and the raw value as the cell holds it. A record met as `copy_skipped` must be
absent from the database.

## Pass rule

- I1: `i1.pass` true for every package (counts, explained skips, held-twice pairs, row digest).
  Since 1.4.6 it also fails when two records under one model id say different things and either is
  not stored, or the second is not flagged and listed with the first
  (`i1.repeats_that_say_something_else`: `count` of them, and `problems`). Report `i1.types_read_here_not_imported` (record types
  the importer does not read, with their counts) as a coverage fact, not part of I1.
- I2: every UFDR's `verdict` is "pass": every field of every kind met (checked on every record
  compared, 0 wrong), 300 compared per kind or all when fewer; `i2.sweep.pass` true (no stored
  message has its sender among its recipients, and no call has one party on both sides, unless
  the package writes the record so; every hit is counted); `i2.every_row.pass` true (since 1.4.6:
  every stored record, embedded message, thread and account, not only the 300, and
  `the file and its phone`: the rows that say what the file and the phone are, their time zone and
  when the phone recorded it and whether an absence can be shown included, and the log; a field the rules
  could not work out on a record fails it and is listed in `not_checked`); and the hand read finds every
  listed record right on every field. A field "not met" is a fail, even with 0 wrong.
- LEAPP I1 also needs `i1.phone_tables_by_locator.pass` (every covered table's records stored
  under their own locator and kind, the phone's own and the app tables alike).
- LEAPP I2: `i2.phone_tables_pass` and `i2.app_tables_pass` true (each sample, every stored row
  since 1.4.6 (`i2.every_row.phone` and `.app`), and the sweep over every covered table; sweep hits on a table the rules do not cover are counted as
  `i2.sweep.outside_scope`, not failed; `i2.sweep_by_group` says which group a hit fails),
  `i2.hand_read.every_app_and_kind` true, and the hand read every listed record right: an app
  that holds records but has none read by hand fails the run. Report it as written in
  `verdict`: "LEAPP I2: phone and app tables", with the app records compared, and the tables
  the importer does not import (`i2.not_imported_by_importer`) beside it as a coverage fact,
  not part of I2. If
  the verdict lists any table as not covered and the covered tables pass, `i2.pass` is None
  and the verdict says "pass on the covered tables only": report it so, with those tables and
  their counts, never as a plain pass. A failure stays False ("fail on the covered tables
  only") whatever is not covered.
- Not compared, so never say it was: the keys of the coverage record in `not_compared` of `the file
  and its phone` (`NOT_COMPARED` in `import_file.py`, each with its reason). Say "all an import
  stores but the `NOT_COMPARED` list", never "everything". `apps_read_in_full`, the lists of
  records that leave a claim open and `leapp.device.zone_spans` (from when to when the phone kept
  each time zone it recorded) bear on verdicts.
- Report the `notes` of `the file and its phone`. A LEAPP phone stored with no time zone though its
  tables name one is noted, not failed: the examiner is then asked.
- Also report `may_be_the_phones_own` (in `i2.every_row`'s accounts): accounts the file marks the
  owner's only in a place the rules restate no outcome for, so neither answer is judged; and
  `titled_by_the_phones_own_side` (in LEAPP's threads): threads a sent MMS opens, which leapp 0.4.6
  titles by the MMS's own From (docs/ingest/leapp.md), counted and not failed.
- Also report, as a fact and not part of any pass: `i2.number_forms.count`, the phone numbers
  stored under more than one written form (such as `+19195550111` and `9195550111`), with the
  first 20 listed. A party looked up by one form misses rows stored under the other; storing
  one account per number is a later importer change.
- I6: record `import_seconds`, `peak_memory_bytes` and `machine_memory_bytes` for each package.
  Met when the largest package imports with a peak under 16 GB; say which machine it ran on.
  Also record `checker_peak_memory_bytes` (the checker's own, not part of I6). If the checker
  itself runs out of memory, stop and report that with the machine; do not shrink the sample.
- Report failures as found. Do not change the checker, the rules or the seed during the run.
