import ast
import hashlib
import re
import shutil
import sqlite3
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.pdfgen import canvas

from core.contracts import DocKind, GovDocIngester, SourceKind
from core.db import apply_schema
from core.ingest.govdoc import (
    AlreadyImportedError,
    GovDocIngestError,
    OcrUnavailableError,
    PdfGovDocIngester,
)
from eval.synthetic import govdocs as syn

FIXED = datetime(2026, 10, 6, 12, 0, tzinfo=UTC)


def _has_tesseract() -> bool:
    if shutil.which("tesseract") is None:
        return False
    out = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True)  # noqa: S603, S607
    return "eng" in out.stdout.split()


needs_ocr = pytest.mark.skipif(not _has_tesseract(), reason="Tesseract is not installed")


@pytest.fixture(scope="session")
def fixtures(tmp_path_factory) -> dict[str, Path]:
    out = tmp_path_factory.mktemp("govdoc")
    return {name: make(out / name) for name, make in syn.FIXTURES.items()}


@pytest.fixture
def conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.execute("PRAGMA foreign_keys = ON")
    apply_schema(c)
    return c


def ingester(**kw) -> PdfGovDocIngester:
    return PdfGovDocIngester(clock=lambda: FIXED, **kw)


def flat(text: str) -> str:
    return " ".join(text.split())


def merged(paragraphs) -> list[str]:
    """Paragraph texts with page-break continuations joined back together."""
    out: dict[int, list[str]] = {}
    for p in paragraphs:
        out.setdefault(p.para_no, []).append(p.text)
    return [flat(" ".join(parts)) for _, parts in sorted(out.items())]


def expected(paras: tuple[syn.Para, ...]) -> list[str]:
    return [flat(f"{p.number}. {p.text}" if p.number else p.text) for p in paras]


def test_satisfies_contract():
    _: GovDocIngester = PdfGovDocIngester()


# ---------------------------------------------------------------- text-layer documents


def test_affidavit_paragraphs_match_source(fixtures):
    r = ingester().parse(fixtures["affidavit.pdf"])
    assert merged(r.paragraphs) == expected(syn.AFFIDAVIT)
    assert r.ocr_pages == ()
    assert r.govdoc.doc_kind == DocKind.AFFIDAVIT
    assert r.govdoc.title == syn.AFFIDAVIT_TITLE


def test_spans_are_exact_slices_of_page_text(fixtures):
    for name in ("affidavit.pdf", "police_report.pdf"):
        r = ingester().parse(fixtures[name])
        pages = {p.page: p.text for p in r.pages}
        for p in r.paragraphs:
            assert pages[p.page][p.char_start : p.char_end] == p.text


def test_paragraph_across_page_break_keeps_one_para_no(fixtures):
    r = ingester().parse(fixtures["affidavit.pdf"])
    seven = [p for p in r.paragraphs if p.text.startswith("7.")][0]
    parts = [p for p in r.paragraphs if p.para_no == seven.para_no]
    assert [p.page for p in parts] == [1, 2]
    assert parts[1].text.startswith("February 20, 2026")
    assert len({(p.page, p.para_no) for p in r.paragraphs}) == len(r.paragraphs)
    assert len({p.id for p in r.paragraphs}) == len(r.paragraphs)


def test_para_no_counts_document_order(fixtures):
    r = ingester().parse(fixtures["affidavit.pdf"])
    nos = [p.para_no for p in r.paragraphs]
    assert nos == sorted(nos)
    assert sorted(set(nos)) == list(range(1, len(set(nos)) + 1))
    # the printed number stays in the text so the expert can cite it as written
    printed = [re.match(r"(\d+)\.", p.text) for p in r.paragraphs]
    assert [int(m.group(1)) for m in printed if m] == list(range(1, 11))


def test_label_is_the_printed_paragraph_number(fixtures):
    r = ingester().parse(fixtures["affidavit.pdf"])
    by_label = {}
    for p in r.paragraphs:
        if p.label is not None:
            by_label.setdefault(p.label, []).append(p)
    assert sorted(by_label, key=int) == [str(n) for n in range(1, 11)]
    # printed paragraph 7 is the tenth paragraph and runs onto page 2 under the same label
    seven = by_label["7"]
    assert [(p.page, p.para_no) for p in seven] == [(1, 10), (2, 10)]
    for p in r.paragraphs:
        if p.label is None:
            assert not re.match(r"\d+\.", p.text)
        assert p.ocr is False


def test_excerpt_numbered_from_mid_document_keeps_printed_labels(tmp_path):
    """An affidavit excerpt that opens at paragraph 21 ('paragraphs 1 to 20 omitted')."""
    numbered = [p for p in syn.AFFIDAVIT if p.number is not None]
    excerpt = (
        syn.Para("EXCERPT: PARAGRAPHS 1 TO 20 OMITTED", heading=True),
        *(syn.Para(p.text, p.number + 20) for p in numbered),
    )
    path = tmp_path / "excerpt.pdf"
    syn._write(syn._layout(excerpt, indent_style=False), path, "Excerpt")
    r = ingester().parse(path)
    labels = [p.label for p in r.paragraphs if p.label is not None]
    assert list(dict.fromkeys(labels)) == [str(p.number + 20) for p in numbered]
    for p in r.paragraphs:
        if p.label is not None:
            assert p.text.startswith(f"{p.label}.") or p.page > 1


def test_lone_number_mid_document_does_not_start_numbering(tmp_path):
    """A '2.' with no 3 and 4 after it is a wrapped line, not paragraph numbering."""
    paras = (
        syn.Para("An unnumbered statement about two phones, items 1 and"),
        syn.Para("Neither phone was examined on scene."),
    )
    lines = syn._layout(paras, indent_style=False)
    x, y, _t = lines[0][1]
    lines[0][1] = (x, y, "2. Neither phone was examined on scene.")
    path = tmp_path / "lone.pdf"
    syn._write(lines, path, "Lone")
    assert all(p.label is None for p in ingester().parse(path).paragraphs)


def test_unnumbered_document_has_no_labels(fixtures):
    r = ingester().parse(fixtures["police_report.pdf"])
    assert all(p.label is None for p in r.paragraphs)


def test_headers_footers_kept_out_of_paragraphs_but_listed(fixtures):
    r = ingester().parse(fixtures["affidavit.pdf"])
    for p in r.paragraphs:
        assert "NOT A REAL CASE" not in p.text
        assert "Page 1 of 2" not in p.text
    assert (1, "Page 1 of 2") in r.furniture
    assert sum(1 for _, t in r.furniture if "NOT A REAL CASE" in t) == 2


def test_police_report_indents_and_mid_sentence_page_break(fixtures):
    r = ingester().parse(fixtures["police_report.pdf"])
    assert merged(r.paragraphs) == expected(syn.POLICE_REPORT)
    assert r.govdoc.doc_kind == DocKind.POLICE_REPORT
    # no metadata title, so the title comes from the first line on the page
    assert r.govdoc.title == syn.POLICE_TITLE
    split = [p for p in r.paragraphs if p.text.startswith("an envelope")]
    assert split and split[0].page == 2


def test_wrapped_line_starting_with_a_number_is_not_a_new_paragraph(fixtures):
    # "...under item numbers 1 and\n2. Neither phone..." in the police report
    r = ingester().parse(fixtures["police_report.pdf"])
    assert not any(p.text.startswith("2. Neither") for p in r.paragraphs)


def test_doc_kind_override(fixtures):
    r = ingester(doc_kind=DocKind.OTHER).parse(fixtures["affidavit.pdf"])
    assert r.govdoc.doc_kind == DocKind.OTHER


# ---------------------------------------------------------------- inputs and storage


def test_input_is_hashed_and_not_modified(fixtures, tmp_path):
    path = tmp_path / "affidavit.pdf"
    shutil.copy(fixtures["affidavit.pdf"], path)
    path.chmod(0o444)
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    r = ingester().parse(path)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert r.source.sha256 == hashlib.sha256(before[0]).hexdigest()
    assert r.source.kind == SourceKind.GOVDOC
    assert r.source.file_name == "affidavit.pdf"
    assert str(tmp_path) not in r.source.model_dump_json()


def test_ingest_writes_rows(fixtures, conn):
    govdoc, paragraphs = ingester().ingest(fixtures["affidavit.pdf"], conn)
    row = conn.execute("SELECT kind, sha256, imported_at_utc FROM sources").fetchone()
    assert row[0] == "govdoc"
    assert row[2] == "2026-10-06T12:00:00Z"
    assert conn.execute("SELECT id, doc_kind FROM govdocs").fetchone() == (
        govdoc.id,
        "affidavit",
    )
    stored = conn.execute(
        "SELECT id, page, para_no, label, char_start, char_end, text, ocr"
        " FROM govdoc_paragraphs ORDER BY page, para_no"
    ).fetchall()
    assert stored == [
        (p.id, p.page, p.para_no, p.label, p.char_start, p.char_end, p.text, int(p.ocr))
        for p in paragraphs
    ]


def test_ids_are_stable_across_imports(fixtures, conn):
    a = ingester().parse(fixtures["affidavit.pdf"])
    b = ingester().parse(fixtures["affidavit.pdf"])
    assert [p.id for p in a.paragraphs] == [p.id for p in b.paragraphs]
    assert a.paragraphs[0].id == f"para:{a.source.sha256[:16]}:1:1"


def test_reimport_same_file_is_a_no_op(fixtures, conn):
    first = ingester().ingest(fixtures["affidavit.pdf"], conn)
    again = ingester().ingest(fixtures["affidavit.pdf"], conn)
    assert first == again
    assert conn.execute("SELECT count(*) FROM sources").fetchone() == (1,)


def test_reimport_refuses_to_overwrite_when_parse_differs(fixtures, conn):
    ingester().ingest(fixtures["affidavit.pdf"], conn)
    conn.execute("UPDATE govdoc_paragraphs SET text = 'changed' WHERE para_no = 4")
    with pytest.raises(AlreadyImportedError):
        ingester().ingest(fixtures["affidavit.pdf"], conn)


def test_not_a_pdf(tmp_path):
    bad = tmp_path / "x.pdf"
    bad.write_bytes(b"not a pdf")
    with pytest.raises(GovDocIngestError):
        ingester().parse(bad)


def test_password_protected_pdf(tmp_path):
    path = tmp_path / "locked.pdf"
    c = canvas.Canvas(str(path), encrypt=StandardEncryption("pw", ownerPassword="pw"))
    c.drawString(72, 720, "secret")
    c.save()
    with pytest.raises(GovDocIngestError, match="password"):
        ingester().parse(path)


def test_blank_page_has_no_paragraphs_and_no_ocr(tmp_path):
    path = tmp_path / "blank.pdf"
    c = canvas.Canvas(str(path))
    c.showPage()
    c.save()
    r = ingester().parse(path)
    assert r.paragraphs == [] and r.ocr_pages == ()


# ---------------------------------------------------------------- scanned documents


@needs_ocr
def test_scanned_document_falls_back_to_ocr(fixtures):
    r = ingester().parse(fixtures["scanned_affidavit.pdf"])
    assert r.ocr_pages == (1, 2)
    assert all(p.ocr for p in r.paragraphs)
    assert [p.label for p in r.paragraphs if p.label] == ["1", "2", "3", "4", "5"]
    assert re.search(r"ocr:tesseract-[\d.]+:eng:pages=1,2$", r.source.tool_version or "")
    assert r.govdoc.doc_kind == DocKind.AFFIDAVIT
    # Bates stamps are the only text layer; they are furniture, not paragraphs
    assert {t for _, t in r.furniture} == {"BKR-SYN-000001", "BKR-SYN-000002"}
    # OCR is not verbatim, so compare on words, and require one paragraph per source paragraph
    assert len(merged(r.paragraphs)) == len(syn.SCANNED)
    for got, want in zip(merged(r.paragraphs), expected(syn.SCANNED), strict=True):
        words = lambda s: re.findall(r"[a-z0-9@]+", s.lower())  # noqa: E731
        w, g = words(want), set(words(got))
        assert sum(x in g for x in w) / len(w) >= 0.85, (want, got)
    pages = {p.page: p.text for p in r.pages}
    for p in r.paragraphs:
        assert pages[p.page][p.char_start : p.char_end] == p.text


def test_scan_without_tesseract_fails_loudly(fixtures):
    with pytest.raises(OcrUnavailableError, match="page 1 of this PDF is a scan") as e:
        ingester(tesseract_cmd="no-such-tesseract").parse(fixtures["scanned_affidavit.pdf"])
    assert "Ask for a text PDF" in str(e.value)


@needs_ocr
def test_scan_without_language_data_fails_loudly(fixtures, tmp_path):
    missing = tmp_path / "no-tessdata"
    missing.mkdir()
    with pytest.raises(OcrUnavailableError, match="page 1"):
        ingester(tessdata=str(missing)).parse(fixtures["scanned_affidavit.pdf"])


# ---------------------------------------------------------------- safety


NETWORK_MODULES = re.compile(r"(socket|ssl|urllib|http|requests|httpx|aiohttp|ftplib|smtplib)\w*")


# The one exception: the cloud model client (CLAUDE.md, Data safety) builds its own certificate
# check with ssl, so no SSL_CERT_FILE can choose what it trusts. Nothing else, and nothing more.
ALLOWED_NETWORK_IMPORTS = {"llm/cloud.py": {"ssl"}}


def _imported_packages(source: str) -> set[str]:
    """The top-level package of every module a file imports, each name of a combined import
    (`import ssl, smtplib`) and imports inside functions included."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


def test_core_makes_no_network_imports():
    root = Path(__file__).resolve().parents[1] / "core"
    offenders = []
    for p in root.rglob("*.py"):
        rel = p.relative_to(root).as_posix()
        network = {m for m in _imported_packages(p.read_text(encoding="utf-8"))
                   if NETWORK_MODULES.fullmatch(m)}  # fmt: skip
        if network - ALLOWED_NETWORK_IMPORTS.get(rel, set()):
            offenders.append(rel)
    assert offenders == []
