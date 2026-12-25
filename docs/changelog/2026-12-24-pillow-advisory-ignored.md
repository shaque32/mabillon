## 2026-12-24: The dependency audit lets one Pillow advisory through (#382)
- Changed: `dependency-audit` failed on every push to main since 2026-12-22 on CVE-2026-137940
  (Pillow, every version up to 13.0.0, no fixed version yet), and a red main stops all merges
  (`docs/MERGING.md`, section 5). The workflow now ignores that one advisory. The fault is a crash
  in Pillow's ImageMath on a pixel from a crafted image file. Mabillon never uses ImageMath and
  never opens an image file with Pillow: its one use saves a page drawn by pdfium as a PNG for
  Tesseract (`core/ingest/govdoc.py`); `eval/synthetic/govdocs.py` does the same with a synthetic
  page. A new test fails if any file in `account/`, `cli/`, `core/`, `eval/` or `ui/` (all the
  Python the installer ships; the held-out case's files are not opened) reaches Pillow another way,
  if the installer ships a directory of Python the test does not scan, or if the workflow ignores
  an advisory the test does not list.
- Where: PR #382
- Verified: pip-audit on pillow 13.0.0 names the advisory without the ignore and passes with it;
  the new tests pass; the workflow runs on this PR, since it changes the workflow file.
- Open: remove the ignore and raise the Pillow floor in `pyproject.toml` once a fixed Pillow is
  out. Only Mabillon's own code is checked for how it reaches Pillow, not its other packages.
- Affects: none (CI only)
- Status doc: pending: in section 10, after "CI also runs pip-audit (`dependency-audit` workflow)",
  add ", which ignores one Pillow advisory (CVE-2026-137940) that Mabillon's code never reaches
  and that has no fixed version yet (#382),"
