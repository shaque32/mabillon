"""Affidavit read check (plan addition X5): is the affidavit text claim proposal sees the text
on the page?

EVAL ONLY, synthetic documents. For each PDF, the product's ingester (core/ingest/govdoc.py)
is compared with an independent reader:
- with a reference text (`NAME=PDF=TXT`, the text the document's author wrote, numbered
  paragraphs "1. ..."): every numbered paragraph must be ingested under the same printed number,
  with the same words in the same order (whitespace and line breaks aside), and nothing else
  (no margin line numbers, headers or footnote text mixed in); and every unlabeled ingested
  paragraph (caption, heading, jurat, footnote) may hold only words of the reference's
  unnumbered text, so body text can never hide in a paragraph with no number;
- with no reference text (`NAME=PDF`): pdfplumber reads each page, and every ingested
  paragraph's words must appear in that order on its page, and every line pdfplumber reads as
  starting a numbered paragraph must be an ingested label. This mode cannot tell whether a
  paragraph took in words from elsewhere on its page, so it reports contamination as
  "not checked".
A PDF the ingester refuses is reported with its message, so a scan without OCR can be checked
for a plain refusal. Only counts, labels and word differences are printed, never the text.

Usage:
  python -m eval.probe.govdoc_read_check --doc x4a=/tmp/x4a/affidavit.pdf=/tmp/x4a/affidavit.txt
      [--doc case03=eval/out/case03/affidavit.pdf] [--out DIR]
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path
from typing import Any

from core.contracts import DocKind
from core.ingest.govdoc import GovDocIngestError, PdfGovDocIngester

_NUMBERED = re.compile(r"^\s*(\d{1,3})\.\s+\S")
_TOKEN = re.compile(r"\S+")


def tokens(text: str) -> list[str]:
    t = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    t = re.sub(r"\[\d{1,3}\]", "", t)  # a reference text's footnote mark, "[1]"
    t = re.sub(r"-\s*\n\s*", "-", t)  # a word hyphenated across a line break
    return _TOKEN.findall(t)


def _word(token: str) -> str:
    return re.sub(r"^\W+|\W+$", "", token).casefold()


def reference_unnumbered(txt: str) -> set[str]:
    """Words of the author's text outside every numbered paragraph (caption, headings, jurat,
    signature, footnotes), for the unlabeled-paragraph check. Paragraph bounds as in
    reference_paragraphs."""
    out: set[str] = set()
    inside = after_blank = False
    for line in txt.splitlines():
        if _NUMBERED.match(line):
            inside = True
        elif inside and line.strip() and after_blank:
            inside = False
        if not inside:  # a footnote's own number, "[1] ...", prints as "1"
            out |= {_word(t) for t in tokens(re.sub(r"\[(\d{1,3})\]", r" \1 ", line))}
        after_blank = not line.strip()
    return out - {""}


def reference_paragraphs(txt: str) -> dict[str, list[str]]:
    """Numbered paragraphs of the author's text: from a line "N. ..." to the next such line or
    a blank line followed by an unnumbered line."""
    out: dict[str, list[str]] = {}
    current: str | None = None
    after_blank = False
    for line in txt.splitlines():
        m = _NUMBERED.match(line)
        if m:
            current = m.group(1)
            out[current] = []
        elif current is not None and line.strip() and after_blank:
            current = None  # unnumbered text after a blank line: a heading, a jurat, a signature
        if current is not None:
            out[current] += tokens(line)
        after_blank = not line.strip()
    return out


def ingested(pdf: Path) -> tuple[dict[str, list[str]], list[Any], Any]:
    res = PdfGovDocIngester(DocKind.AFFIDAVIT).parse(pdf)
    by_label: dict[str, list[str]] = {}
    for p in res.paragraphs:
        if p.label is not None:
            by_label.setdefault(p.label, [])
            by_label[p.label] += tokens(p.text)
    return by_label, res.paragraphs, res


def diff_counts(a: list[str], b: list[str]) -> dict[str, int]:
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    missing = extra = 0
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op in ("delete", "replace"):
            missing += i2 - i1
        if op in ("insert", "replace"):
            extra += j2 - j1
    return {"missing_words": missing, "extra_words": extra}


def check_with_reference(pdf: Path, txt: Path) -> dict[str, Any]:
    text = txt.read_text(encoding="utf-8")
    ref = reference_paragraphs(text)
    outside = reference_unnumbered(text)
    got, paras, res = ingested(pdf)
    bad = {}
    for label, words in ref.items():
        if label not in got:
            continue
        d = diff_counts(words, got[label])
        if d["missing_words"] or d["extra_words"]:
            bad[label] = d
    contaminated: dict[int, int] = {}  # unlabeled para_no -> words not in unnumbered text
    for p in paras:
        if p.label is None:
            foreign = [w for w in map(_word, tokens(p.text)) if w and w not in outside]
            if foreign:
                contaminated[p.para_no] = contaminated.get(p.para_no, 0) + len(foreign)
    return {
        "reference_paragraphs": len(ref),
        "ingested_labels": len(got),
        "ingested_paragraphs": len({p.para_no for p in paras}),
        "unlabeled_paragraphs": len({p.para_no for p in paras if p.label is None}),
        "missing_labels": sorted(set(ref) - set(got), key=int),
        "extra_labels": sorted(set(got) - set(ref), key=int),
        "paragraphs_differing": bad,
        "unlabeled_with_body_words": {str(k): v for k, v in sorted(contaminated.items())},
        "ocr_pages": list(res.ocr_pages),
        "furniture_lines": len(res.furniture),
        "pass": not (set(ref) ^ set(got)) and not bad and not contaminated,
    }


def check_with_pdfplumber(pdf: Path) -> dict[str, Any]:
    import pdfplumber

    got, paras, res = ingested(pdf)
    with pdfplumber.open(pdf) as doc:
        pages = {i + 1: (pg.extract_text() or "") for i, pg in enumerate(doc.pages)}
    page_tokens = {n: tokens(t) for n, t in pages.items()}
    bad = []
    for p in paras:
        want = tokens(p.text)
        have = page_tokens.get(p.page, [])
        sm = difflib.SequenceMatcher(a=want, b=have, autojunk=False)
        kept = sum(b.size for b in sm.get_matching_blocks())
        if kept < len(want):
            bad.append({"para_no": p.para_no, "page": p.page, "unmatched_words": len(want) - kept})
    starts = {
        m.group(1)
        for t in pages.values()
        for line in t.splitlines()
        if (m := _NUMBERED.match(line))
    }
    return {
        "ingested_labels": len(got),
        "pdfplumber_numbered_lines": len(starts),
        "numbered_lines_not_labels": sorted(starts - set(got), key=int),
        "paragraphs_not_on_page": bad,
        "contamination": "not checked",  # no reference text: stray words are not detected
        "ocr_pages": list(res.ocr_pages),
        "pass": not bad and not (starts - set(got)),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--doc", action="append", required=True, help="NAME=PDF[=TXT]")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)
    results: dict[str, Any] = {}
    for spec in args.doc:
        name, pdf, *txt = spec.split("=")
        try:
            if txt:
                results[name] = check_with_reference(Path(pdf), Path(txt[0]))
            else:
                results[name] = check_with_pdfplumber(Path(pdf))
        except GovDocIngestError as e:
            results[name] = {"refused": f"{type(e).__name__}: {e}", "pass": None}
    text = json.dumps(results, indent=2)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "read_check.json").write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
