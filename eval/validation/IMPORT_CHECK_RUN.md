# Import check: the scored run (bars I1, I2, I6)

Who: a fresh session that did not write the checker, on `main` at the merge commit of #319
(or a later commit the overseer names). Nobody runs the checker on these packages before then.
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

Check each hash first (`sha256sum`); a package that differs is not run. LEAPP: the v5 LEAPP
package of a public phone, as the overseer names it (I1 and I6 only; I2 reads "UFDR only").

## Seed

`--seed-commit <merge commit of #319 on main>`: the seed is the first 8 hex digits of that
commit read as a number, so nobody could compute the sample before the merge. After any importer
fix, the next scored run uses the fix's merge commit. Record the commit in the results.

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
python -m eval.validation.import_check leapp <the v5 LEAPP zip> <out>/leapp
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
and callee), direction, time (raw, UTC, offset), text, app, source_ref; calls also duration
(absent is NULL, never 0); contacts name and identifiers. A record listed as a repeat or held
twice must be absent from the database. Write `hand_read.md`: locator, each field right or
wrong, and what the XML says where wrong.

## Pass rule

- I1: `i1.pass` true for every package (counts, explained skips, held-twice pairs, row digest).
- I2: every UFDR's `verdict` is "pass": every field of every kind met (checked on every record
  compared, 0 wrong), 300 compared per kind or all when fewer; `i2.sweep.pass` true (no stored
  message has its sender among its recipients, and no call has one party on both sides, unless
  the package writes the record so; every hit is counted); and the hand read finds every
  listed record right on every field. A field "not met" is a fail, even with 0 wrong.
- Also report, as a fact and not part of any pass: `i2.number_forms.count`, the phone numbers
  stored under more than one written form (such as `+19195550111` and `9195550111`), with the
  first 20 listed. A party looked up by one form misses rows stored under the other; storing
  one account per number is a later importer change.
- I6: record `import_seconds`, `peak_memory_bytes` and `machine_memory_bytes` for each package.
  Met when the largest package imports with a peak under 16 GB; say which machine it ran on.
  Also record `checker_peak_memory_bytes` (the checker's own, not part of I6). If the checker
  itself runs out of memory, stop and report that with the machine; do not shrink the sample.
- Report failures as found. Do not change the checker, the rules or the seed during the run.
