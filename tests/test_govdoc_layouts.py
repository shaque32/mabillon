"""Layouts the paragraph reader used to cut (claim extraction and fidelity checks, 2026-12-15):
a short all-caps last line, superscript footnote marks, a footnote block at the foot of a page
that a paragraph runs past, and pleading paper's line-number column. Every document here is
drawn in the test; none comes from a real case."""

import html
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from core.claims.propose import load_paragraphs
from core.contracts import GovDocParagraph
from core.db import apply_schema
from core.ingest.govdoc import (
    _SHORT_FORMS,
    _TITLES,
    PARSER_VERSION,
    CutEnds,
    GovDocIngestResult,
    PdfGovDocIngester,
    _body_paragraphs,
    _build_page,
    _cut_at,
    cut_ends,
    page_break_note,
)
from eval.synthetic import govdocs as syn

FIXED = datetime(2026, 10, 6, 12, 0, tzinfo=UTC)
W, H = syn.PAGE_W, syn.PAGE_H


@dataclass(frozen=True)
class T:
    """One run of text: x, baseline y from the top, text, font size, raised by (superscript)."""

    x: float
    y: float
    text: str
    size: float = 11.0
    rise: float = 0.0


def write(path: Path, pages: list[list[T]], *, footer: bool = True) -> Path:
    c = canvas.Canvas(str(path), pagesize=(W, H), invariant=1)
    c.setTitle("Synthetic layout")
    for n, runs in enumerate(pages, start=1):
        if footer and len(pages) > 1:  # furniture repeats; one page has none to find
            c.setFont("Helvetica", 8)
            c.drawString(W / 2 - 24, H - 760, f"Page {n} of {len(pages)}")
            c.drawString(72, H - 40, "SYNTHETIC LAYOUT TEST - NOT A REAL CASE")
        for r in runs:
            c.setFont("Times-Roman", r.size)
            c.drawString(r.x, H - r.y + r.rise, r.text)
        c.showPage()
    c.save()
    return path


def body(lines: list[str], *, top: float = 90.0, pitch: float = 18.0, x: float = 72.0) -> list[T]:
    return [T(x, top + i * pitch, s) for i, s in enumerate(lines)]


def parse(path: Path) -> GovDocIngestResult:
    return PdfGovDocIngester(clock=lambda: FIXED).parse(path)


def flat(s: str) -> str:
    return " ".join(s.split())


def whole(paragraphs: Iterable[GovDocParagraph]) -> dict[int, str]:
    out: dict[int, list[str]] = {}
    for p in paragraphs:
        out.setdefault(p.para_no, []).append(p.text)
    return {k: flat(" ".join(v)) for k, v in out.items()}


# ---------------------------------------------------------------- short all-caps last line


def test_short_all_caps_last_line_stays_in_its_paragraph(tmp_path):
    """Android 13 affidavit paragraph 3 ended '... display the name "ThisIs' / 'DFIR."'. The last
    line is all capitals, so the reader took it for a heading and cut it off."""
    lines = [
        "2. The Skype account and the Microsoft Teams account on the TARGET PHONE are linked to",
        'the same identifier, and both display the name "ThisIs',
        'DFIR."',
        '3. The Kik Messenger account on the TARGET PHONE uses the display name "ThisIs DFIR."',
    ]
    runs = [T(72, 90, "1. The affidavit opens here and the first paragraph is short.")]
    runs += body(lines, top=120.0)
    r = parse(write(tmp_path / "caps.pdf", [runs]))
    paras = whole(r.paragraphs)
    two = [t for t in paras.values() if t.startswith("2.")]
    assert two == [
        "2. The Skype account and the Microsoft Teams account on the TARGET PHONE are"
        ' linked to the same identifier, and both display the name "ThisIs DFIR."'
    ]
    assert not any(t == 'DFIR."' for t in paras.values())


def test_real_heading_after_a_finished_sentence_still_starts_a_paragraph(tmp_path):
    runs = body(
        [
            "1. The phone was seized on March 3, 2026.",
            "PROBABLE CAUSE",
            "2. The phone was examined on March 4, 2026.",
        ]
    )
    r = parse(write(tmp_path / "heading.pdf", [runs]))
    assert list(whole(r.paragraphs).values()) == [
        "1. The phone was seized on March 3, 2026.",
        "PROBABLE CAUSE",
        "2. The phone was examined on March 4, 2026.",
    ]


def test_all_caps_first_line_after_a_page_break_continues_the_sentence(tmp_path):
    p1 = body(
        [
            "1. The first paragraph ends here.",
            '2. Both accounts on the TARGET PHONE display the name "ThisIs',
        ]
    )
    p2 = body(['DFIR."', "3. The third paragraph."])
    r = parse(write(tmp_path / "caps-break.pdf", [p1, p2]))
    paras = list(whole(r.paragraphs).values())
    assert paras == [
        "1. The first paragraph ends here.",
        '2. Both accounts on the TARGET PHONE display the name "ThisIs DFIR."',
        "3. The third paragraph.",
    ]


# A last line in capitals after an abbreviation: the abbreviation's full stop need not be the end
# of the sentence. After a title it never is. After the others the layout tells: the line belongs
# to the paragraph when its first word would not have fitted on the line above.
def _to_the_margin(text: str, right: float = W - 72) -> str:
    """`text` with words put before it until the line is full, set as `body` sets it."""
    fits = True
    while fits:
        fits = False
        for word in ("afterwards", "that", "a"):
            if stringWidth(f"2. {word} {text}", "Times-Roman", 11) <= right - 72:
                text, fits = f"{word} {text}", True
                break
    return text


FIRST = "1. The phone was seized on March 3, 2026."
THIRD = "3. The third paragraph."
AFTER_TITLE = [
    ("The records show that the message was sent by Mr.", "DIAZ."),
    ("The records show that the message was sent by Mr.", "O'NEIL."),
    ("The case the agents opened was United States vs.", "DIAZ."),
    # initials, not a heading's letter
    ("The records show that the message was sent by Mr.", "J. DIAZ."),
    ("The records show that the message was sent by Mr.", "J. R. DIAZ."),
]
AFTER_ABBREVIATION = [
    ("DIAZ called HERRERA at 3:03 p.m.", "EDT."),
    ("DIAZ called HERRERA at 3:03 p.m.", "(EDT)."),
    ("DIAZ called HERRERA at 3:03 P.M.", "UTC-5."),
    ("DIAZ called HERRERA at 3:03a.m.", "PST."),
    ("DIAZ called HERRERA at 3:03 p. m.", "EDT."),
    ("It was seized by an officer of the U.S.", "DEA."),
    ("The account was registered to Acme Inc.", "LLC."),
    ("The account was registered to John Smith, Jr.", "DIAZ."),
    ("The warrant names the device as Exhibit No.", "A-12."),
    ("The message was sent by Maria L.", "DIAZ."),
    ("The phone was examined by Dr.", "DIAZ."),
    ("The phone was seized that afternoon by Det.", "O'NEIL."),
]
RUNS_ON = AFTER_TITLE + [(_to_the_margin(b), last) for b, last in AFTER_ABBREVIATION]


@pytest.mark.parametrize(("before", "last"), RUNS_ON)
def test_a_last_line_in_capitals_after_an_abbreviation_stays_in_its_paragraph(
    tmp_path, before, last
):
    r = parse(write(tmp_path / "abbr.pdf", [body([FIRST, f"2. {before}", last, THIRD])]))
    assert list(whole(r.paragraphs).values()) == [FIRST, f"2. {before} {last}", THIRD]


@pytest.mark.parametrize(("before", "last"), RUNS_ON)
def test_a_line_in_capitals_after_an_abbreviation_is_read_across_a_page_break(
    tmp_path, conn, before, last
):
    pages = [body([FIRST, f"2. {before}"]), body([last, THIRD])]
    path = write(tmp_path / "abbr-break.pdf", pages)
    r = PdfGovDocIngester(clock=lambda: FIXED).ingest_full(path, conn)
    assert list(whole(r.paragraphs).values()) == [FIRST, f"2. {before} {last}", THIRD]
    # the join is a layout guess, so the printed pages are named for a check
    note = page_break_note(conn, r.paragraphs[1].id)
    assert note is not None and "from page 1 to page 2" in note


@pytest.mark.parametrize(
    ("before", "heading"),
    [
        # no full stop: a heading, whatever comes before
        ("DIAZ called HERRERA at 3:03 p.m.", "THE SEIZED PHONES"),
        (_to_the_margin("DIAZ called HERRERA at 3:03 p.m."), "THE SEIZED PHONES"),
        ("The records show that the message was sent by Mr.", "PROBABLE CAUSE"),
        ("DIAZ answered and then ended the call.", "CONCLUSION"),
        # the line above ends a sentence, full or not
        (_to_the_margin("DIAZ answered and then ended the call."), "CONCLUSION."),
        (_to_the_margin("HERRERA asked for the money and DIAZ said no."), "CONCLUSION."),
        (_to_the_margin("The phone the agents seized was DIAZ's."), "CONCLUSION."),
        (_to_the_margin("The phone the agents seized was an iPhone 5s."), "CONCLUSION."),
        (_to_the_margin("The phone is described in Attachment A."), "BACKGROUND."),
        (_to_the_margin("The phone is referred to here as Phone C."), "BACKGROUND."),
        # the abbreviation's line stopped short, so the break was the writer's
        ("DIAZ called HERRERA from the TARGET PHONE at 3:03 p.m.", "CONCLUSION."),
        ("This affidavit was sworn at Washington, D.C.", "JOHN SMITH, JR."),
        ("The account was registered in March 2025 to Acme Inc.", "BACKGROUND."),
        # 'Dr.' is also Drive, and ends a sentence
        ("The TARGET RESIDENCE is 4417 Willow Creek Dr.", "PROBABLE CAUSE."),
        ("The TARGET RESIDENCE is 4417 Willow Creek Dr.", "II. PROBABLE CAUSE."),
        ("The TARGET RESIDENCE is 4417 Willow Creek Dr.", "B. THE SEARCH."),
        (_to_the_margin("DIAZ lives at 4417 Willow Creek Dr."), "II. PROBABLE CAUSE."),
        (_to_the_margin("DIAZ lives at 4417 Willow Creek Dr."), "B. THE SEARCH."),
        (_to_the_margin("The records name the Adjutant Gen."), "III. THE PHONES."),
        (_to_the_margin("The phone was found in Room B."), "BACKGROUND."),
        (_to_the_margin("The agents searched Building C."), "BACKGROUND."),
        # a rank ends a sentence too
        ("I served in the Robbery Squad, where I hold the rank of Det.", "PROBABLE CAUSE."),
        ("I served in the Robbery Squad, where I hold the rank of Det.", "FACTS."),
        (_to_the_margin("There I hold the rank of Det."), "PROBABLE CAUSE."),
        (_to_the_margin("There I hold the rank of Det."), "FACTS."),
        ("In 2021 I was promoted to the rank of Sgt.", "B. THE SEARCH."),
        ("In 2021 I was promoted to the rank of Sgt.", "I. INTRODUCTION."),
        (_to_the_margin("I was promoted to the rank of Sgt."), "B. THE SEARCH."),
        (_to_the_margin("I was promoted to the rank of Sgt."), "I. INTRODUCTION."),
        # a heading, even where a wrapped word would look the same: a word headings use, or more
        # than one word
        (_to_the_margin("DIAZ called HERRERA at 3:03 p.m."), "BACKGROUND."),
        (_to_the_margin("DIAZ called HERRERA at 3:03 p.m."), "PROBABLE CAUSE."),
        (_to_the_margin("DIAZ lives at 4417 Willow Creek Dr."), "CONCLUSION."),
        (_to_the_margin("DIAZ lives at 4417 Willow Creek Dr."), "THE SEIZED PHONES."),
        (_to_the_margin("The account was registered to Acme Inc."), "ITEMS TO BE SEIZED."),
        # a numbered heading
        ("The records show that the message was sent by Mr.", "II. PROBABLE CAUSE."),
        ("The records show that the message was sent by Mr.", "14. PROBABLE CAUSE."),
        ("The records show that the message was sent by Mr.", "C) THE PHONES."),
        # after a title only a name joins: initials, then one word that headings do not use
        ("The records show that the message was sent by Mr.", "PROBABLE CAUSE."),
        ("The records show that the message was sent by Mr.", "I. INTRODUCTION."),
        ("The records show that the message was sent by Mr.", "HERRERA DIAZ."),
        (_to_the_margin("DIAZ called HERRERA at 3:03 p.m."), "II. PROBABLE CAUSE."),
        (_to_the_margin("DIAZ called HERRERA at 3:03 p.m."), "B. THE PHONES."),
        (_to_the_margin("DIAZ called HERRERA at 3:03 p.m."), "14. THE PHONES."),
    ],
)
@pytest.mark.parametrize("broken_page", [False, True])
def test_a_heading_after_a_finished_sentence_stays_apart(tmp_path, before, heading, broken_page):
    top = [FIRST, f"2. {before}"]
    rest = [heading, "The agents seized three phones that day."]
    pages = [body(top), body(rest)] if broken_page else [body(top + rest)]
    r = parse(write(tmp_path / "apart.pdf", pages))
    assert list(whole(r.paragraphs).values()) == [*top, *rest]


HEADINGS = [
    "PROBABLE CAUSE.",
    "THE SEIZED PHONES.",
    "ITEMS TO BE SEIZED.",
    "FACTS.",
    "BACKGROUND.",
    "CONCLUSION.",
    "ARGUMENT.",
    "RECORDS.",
    "ADDENDUM.",
    "INVENTORY.",
    "AUTHORITIES.",
    "PRAYER.",
    "I. INTRODUCTION.",
    "II. THE PHONES.",
    "V. CONCLUSION.",
    "24. THE PHONES.",
    "B. THE SEARCH.",
    "C) THE PHONES.",
    "I.",
    "V.",
    "II.",
    "B.",
    "II.B.",
    "3A.",
]
SHORT_FORM_ENDS = [
    *(f"{form}." for form in (*_TITLES, *_SHORT_FORMS)),
    *("U.S.", "D.C.", "N.Y.", "J.", "a.m.", "p.m.", "P.M.", "p. m.", "Attachment A.", "Room B."),
]


@pytest.mark.parametrize("broken_page", [False, True])
@pytest.mark.parametrize("full", [False, True])
@pytest.mark.parametrize("end", SHORT_FORM_ENDS)
def test_no_heading_joins_after_any_short_form(tmp_path, end, full, broken_page):
    """Every short form the reader knows (its own list, so one added later is covered) before
    every kind of heading: each heading stays a paragraph of its own."""
    text = f"the records show {end}"
    before = _to_the_margin(text, W - 78) if full else text  # room for a two-digit number
    pairs = [(f"{n}. {before}", heading) for n, heading in enumerate(HEADINGS, start=1)]
    if broken_page:
        ends = [""] + [heading for _, heading in pairs]
        pages = [body([x for x in (h, b) if x]) for h, (b, _) in zip(ends, pairs, strict=False)]
        pages.append(body([ends[-1]]))
    else:
        pages = [body([line for pair in pairs for line in pair])]
    r = parse(write(tmp_path / "cross.pdf", pages))
    assert list(whole(r.paragraphs).values()) == [line for pair in pairs for line in pair]


@pytest.mark.parametrize("title", _TITLES)
def test_after_a_plain_title_a_name_with_initials_joins(tmp_path, title):
    lines = [FIRST, f"2. It was sent by {title}.", "J. DIAZ.", THIRD]
    r = parse(write(tmp_path / "title.pdf", [body(lines)]))
    assert list(whole(r.paragraphs).values()) == [FIRST, f"{lines[1]} J. DIAZ.", THIRD]
    assert _TITLES == ("Mr", "Mrs", "Ms", "Mx", "vs")  # a rank ends a sentence: not one of these


@pytest.mark.parametrize(
    ("before", "last"),
    [
        (_to_the_margin("DIAZ called HERRERA at 3:03 p.m."), "EDT."),
        ("The records show that the message was sent by Mr.", "DIAZ."),
        ('Both accounts display the name "ThisIs', 'DFIR."'),
    ],
)
@pytest.mark.parametrize("broken_page", [False, True])
def test_a_heading_after_the_last_line_in_capitals_stays_apart(tmp_path, before, last, broken_page):
    top, rest = [FIRST, f"2. {before}"], [last, "THE SEIZED PHONES", THIRD]
    pages = [body(top), body(rest)] if broken_page else [body(top + rest)]
    r = parse(write(tmp_path / "heading-after.pdf", pages))
    assert list(whole(r.paragraphs).values()) == [
        FIRST, f"2. {before} {last}", "THE SEIZED PHONES", THIRD
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("before", "last"),
    [
        (_to_the_margin("DIAZ called HERRERA at 3:03 p.m."), "EDT."),
        (_to_the_margin("The phone was examined by Dr."), "DIAZ."),
        ("The records show that the message was sent by Mr.", "J. DIAZ."),
        ("The records show that the message was sent by Mr.", "DIAZ."),
    ],
)
@pytest.mark.parametrize("broken_page", [False, True])
def test_text_after_the_last_line_in_capitals_is_never_joined(tmp_path, before, last, broken_page):
    """The line in capitals ends its sentence and its paragraph, so only it joins."""
    section = ["Agents seized three phones that day.", "They took them to the lab."]
    top, rest = [FIRST, f"2. {before}"], [last, *section, THIRD]
    pages = [body(top), body(rest)] if broken_page else [body(top + rest)]
    r = parse(write(tmp_path / "section.pdf", pages))
    assert list(whole(r.paragraphs).values()) == [
        FIRST, f"2. {before} {last}", " ".join(section), THIRD
    ]  # fmt: skip


def test_lines_that_all_stop_short_of_the_margin_set_the_right_edge(tmp_path):
    """The v5 affidavit wraps after a count of characters, so its lines end about 30 points left
    of the right margin: '... arrived at 3:03 p.m.' / 'EDT.' is still a wrapped line."""
    before = _to_the_margin("DIAZ called HERRERA at 3:03 p.m.", W - 102)
    lines = [FIRST[:-1], _to_the_margin("on that day.", W - 102), f"2. {before}", "EDT.", THIRD]
    r = parse(write(tmp_path / "narrow.pdf", [body(lines)]))
    assert list(whole(r.paragraphs).values())[1:] == [f"2. {before} EDT.", THIRD]


def test_short_lines_alone_do_not_set_the_right_edge(tmp_path):
    lines = [FIRST, "2. DIAZ called HERRERA at 3:03 p.m.", "CONCLUSION.", "The case is open."]
    r = parse(write(tmp_path / "short.pdf", [body(lines)]))
    assert list(whole(r.paragraphs).values()) == lines


def test_blank_space_above_a_line_in_capitals_still_starts_a_paragraph(tmp_path):
    runs = body(
        [
            "1. The phone was seized on March 3, 2026, by agents of the DEA.",
            "2. DIAZ called HERRERA from the TARGET PHONE and they spoke until",
            "HERRERA ended the call at 3:03 p.m.",
        ]
    )
    runs += body(["THE SEIZED PHONES.", "3. The third paragraph."], top=165.0)
    r = parse(write(tmp_path / "gap.pdf", [runs]))
    assert "THE SEIZED PHONES." in whole(r.paragraphs).values()


# ---------------------------------------------------------------- footnotes


def footnoted(tmp_path: Path) -> Path:
    """Page 1: paragraph 1 with a footnote mark mid-line ('7:48 p.m.,' then a raised 2), then
    paragraph 2, cut mid-sentence ('none of') by the page's foot, then footnote 2 in small type.
    Page 2: paragraph 2 runs on ('which lasted ...'), then paragraph 3."""
    first = "1.  On January 8, 2026, at approximately 7:48 p.m.,"
    after = 108 + stringWidth(first, "Times-Roman", 11)
    p1 = [
        T(108, 90, first),
        T(after + 0.5, 90, "2", size=7, rise=4.5),
        T(after + 4.5, 90, " @ironmonger_77 sent WHITLOCK a message."),
        T(72, 108, 'It read: "need u to grab 4." WHITLOCK replied the same evening.'),
        T(108, 134, "2.  The call history shows 9 voice calls with that number in that period,"),
        T(72, 152, "none of"),
        T(82, 650, "2", size=6, rise=3.5),
        T(88, 650, "Times in this affidavit are as displayed in the extraction reports.", size=9),
        T(72, 661, "I have not independently verified the clock settings of any device.", size=9),
    ]
    p2 = [
        T(72, 90, "which lasted longer than five minutes. The most recent call was on 01/21/2026."),
        T(108, 116, '3.  A records return shows the number is subscribed to "C. Arnaud".'),
    ]
    return write(tmp_path / "footnotes.pdf", [p1, p2])


def test_footnote_mark_does_not_split_the_paragraph(tmp_path):
    r = parse(footnoted(tmp_path))
    paras = list(whole(r.paragraphs).values())
    assert paras[0] == (
        "1. On January 8, 2026, at approximately 7:48 p.m., @ironmonger_77 sent WHITLOCK a"
        ' message. It read: "need u to grab 4." WHITLOCK replied the same evening.'
    )


def test_paragraph_runs_on_past_a_footnote_block(tmp_path):
    """x4b paragraph 9: the footnote at the foot of page 2 stopped the page-break join, so
    'none of' and 'which lasted longer than five minutes' became two paragraphs and the model
    read the second as a claim of its own."""
    r = parse(footnoted(tmp_path))
    paras = whole(r.paragraphs)
    two = [t for t in paras.values() if t.startswith("2.")]
    assert two == [
        "2. The call history shows 9 voice calls with that number in that period, none of which"
        " lasted longer than five minutes. The most recent call was on 01/21/2026."
    ]
    assert not any(t.startswith("which lasted") for t in paras.values())


def test_footnote_is_its_own_paragraph_after_the_body(tmp_path):
    r = parse(footnoted(tmp_path))
    paras = whole(r.paragraphs)
    numbers = sorted(paras)
    assert [paras[n][:2] for n in numbers[:3]] == ["1.", "2.", "3."]
    note = paras[numbers[-1]]
    assert note.removeprefix("2 ").startswith("Times in this affidavit")
    assert note.endswith("clock settings of any device.")
    (fn,) = [p for p in r.paragraphs if p.para_no == numbers[-1]]
    assert fn.page == 1 and fn.label is None


def test_footnote_mark_is_listed_as_left_out(tmp_path):
    r = parse(footnoted(tmp_path))
    assert (1, "2") in r.furniture


def test_a_plain_small_last_line_is_not_a_footnote(tmp_path):
    """A short body line in small type with no mark ahead of it stays in its paragraph."""
    runs = body(
        [
            "1. The phone was seized on March 3, 2026, and the extraction report lists",
            "two accounts.",
        ]
    )
    runs.append(T(72, 140, "2. The second paragraph is one line.", size=9))
    r = parse(write(tmp_path / "small.pdf", [runs]))
    assert list(whole(r.paragraphs).values())[:2] == [
        "1. The phone was seized on March 3, 2026, and the extraction report lists two accounts.",
        "2. The second paragraph is one line.",
    ]


# ---------------------------------------------------------------- pleading paper


def pleading(tmp_path: Path) -> Path:
    def numbers() -> list[T]:
        return [T(40, 72 + 24 * k, str(k + 1), size=10) for k in range(28)]

    p1 = numbers() + [
        T(108, 96, "1.  I am a peace officer and have been employed for eleven years."),
        T(108, 144, '2.  Persons who sell fentanyl use words such as "blues" and "tickets" to'),
        T(72, 168, "refer to counterfeit"),
    ]
    p2 = numbers() + [
        T(72, 96, "oxycodone pills containing fentanyl."),
        T(108, 144, "3.  On March 14, 2026, at 9:14 p.m., the phone sent a text message."),
    ]
    return write(tmp_path / "pleading.pdf", [p1, p2])


def test_pleading_line_numbers_are_left_out(tmp_path):
    r = parse(pleading(tmp_path))
    texts = list(whole(r.paragraphs).values())
    assert texts == [
        "1. I am a peace officer and have been employed for eleven years.",
        '2. Persons who sell fentanyl use words such as "blues" and "tickets" to refer to'
        " counterfeit oxycodone pills containing fentanyl.",
        "3. On March 14, 2026, at 9:14 p.m., the phone sent a text message.",
    ]
    assert sum(1 for page, t in r.furniture if t == "17") == 2


def test_numbered_list_at_the_left_edge_is_not_a_line_number_column(tmp_path):
    """Bare numbers in a table column that do not run 1, 2, 3 ... from the top stay text."""
    runs = body(["1. The call log shows these durations in seconds:"])
    runs += [T(72, 120 + 14 * k, str(v)) for k, v in enumerate((12, 40, 7, 95))]
    r = parse(write(tmp_path / "list.pdf", [runs]))
    assert "95" in " ".join(p.text for p in r.paragraphs)


# ---------------------------------------------------------------- reading a paragraph whole


@pytest.fixture
def conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.execute("PRAGMA foreign_keys = ON")
    apply_schema(c)
    return c


def broken(tmp_path: Path) -> Path:
    """iOS 15 affidavit paragraph 59: a quoted message cut by the page break."""
    p1 = body(
        [
            "1. The first paragraph.",
            '2. On April 28, 2023, the LINE user "This Is DFIR Two" wrote to SUBJECT-1: "Here is your',  # noqa: E501
        ]
    )
    p2 = body(['bad message. Please delete it when you get a chance."', "3. The third paragraph."])
    return write(tmp_path / "broken.pdf", [p1, p2])


def test_claim_proposal_reads_a_paragraph_whole_across_a_page_break(tmp_path, conn):
    PdfGovDocIngester(clock=lambda: FIXED).ingest_full(broken(tmp_path), conn)
    paras = load_paragraphs(conn)
    assert [flat(p.text) for p in paras] == [
        "1. The first paragraph.",
        '2. On April 28, 2023, the LINE user "This Is DFIR Two" wrote to SUBJECT-1: "Here is your'
        ' bad message. Please delete it when you get a chance."',
        "3. The third paragraph.",
    ]
    assert paras[1].page == 1  # named by where it starts
    later = conn.execute(
        "SELECT id FROM govdoc_paragraphs WHERE page = 2 AND para_no = ?", (paras[1].para_no,)
    ).fetchone()[0]
    assert [p.id for p in load_paragraphs(conn, [later])] == [paras[1].id]


def test_claim_page_shows_the_whole_paragraph(tmp_path, conn):
    from core.review.status import _where

    PdfGovDocIngester(clock=lambda: FIXED).ingest_full(broken(tmp_path), conn)
    pid = conn.execute("SELECT id FROM govdoc_paragraphs WHERE page = 1 AND para_no = 2").fetchone()
    where, text = _where(conn, pid[0])
    assert where == "pages 1 to 2, paragraph 2"  # every page it is printed on
    assert flat(text).endswith(
        '"Here is your bad message. Please delete it when you get a chance."'
    )  # noqa: E501


def test_timeline_reads_the_sentence_whole_across_a_page_break(tmp_path, conn):
    from core.timeline.stated import read_document

    PdfGovDocIngester(clock=lambda: FIXED).ingest_full(broken(tmp_path), conn)
    (st,) = [s for s in read_document(conn) if "April 28" in s.raw]
    # runs on past the break, and (#299) does not stop at the full stop inside the quote
    assert flat(st.sentence).endswith(
        '"Here is your bad message. Please delete it when you get a chance."'
    )  # noqa: E501
    assert st.page == 1


# ---------------------------------------------------------------- joins that are guesses


def test_never_joins_across_a_numbered_paragraph_and_flags_the_cut(tmp_path, conn):
    """A planted false join: paragraph 2 stops mid-sentence at the foot of page 1 and page 2
    opens with paragraph 3. The reader keeps them apart, and the claim page says paragraph 2
    may be incomplete rather than gluing paragraph 3's words onto it."""
    from core.review.status import _where

    p1 = body(
        ["1. The first paragraph.", "2. The contact list on the TARGET PHONE names SUBJECT-1 and"]
    )
    p2 = body(["3. The call log holds 14 calls from (555) 010-4471.", "4. The last paragraph."])
    PdfGovDocIngester(clock=lambda: FIXED).ingest_full(write(tmp_path / "cut.pdf", [p1, p2]), conn)
    texts = [flat(p.text) for p in load_paragraphs(conn)]
    assert texts[1] == "2. The contact list on the TARGET PHONE names SUBJECT-1 and"
    assert texts[2].startswith("3. The call log")
    pid = conn.execute("SELECT id FROM govdoc_paragraphs WHERE label = '2'").fetchone()[0]
    where, _ = _where(conn, pid)
    assert "may be incomplete" in where
    pid3 = conn.execute("SELECT id FROM govdoc_paragraphs WHERE label = '3'").fetchone()[0]
    assert _where(conn, pid3)[0] == "page 2, paragraph 3"


def test_next_number_on_the_same_page_starts_a_paragraph_after_an_unfinished_line(tmp_path):
    runs = body(
        [
            "1. The first paragraph.",
            "2. The contact list names SUBJECT-1 and",
            "3. The call log holds 14 calls.",
        ]
    )
    r = parse(write(tmp_path / "same-page.pdf", [runs]))
    assert [p.label for p in r.paragraphs] == ["1", "2", "3"]


def test_a_join_by_layout_guess_is_flagged_not_silent(tmp_path, conn):
    """Page 1 ends on a closing quote and page 2 opens in lower case: joined, but the claim page
    says the join is a reading to check."""
    from core.review.status import _where

    p1 = body(
        ["1. The first paragraph.", '2. At 8:15 p.m., in a direct message, the user "DFIR Two"']
    )
    p2 = body(['asked "This Is DFIR," "Can you delete this?"', "3. The last paragraph."])
    PdfGovDocIngester(clock=lambda: FIXED).ingest_full(
        write(tmp_path / "guess.pdf", [p1, p2]), conn
    )
    texts = [flat(p.text) for p in load_paragraphs(conn)]
    assert texts[1].endswith('the user "DFIR Two" asked "This Is DFIR," "Can you delete this?"')
    pid = conn.execute("SELECT id FROM govdoc_paragraphs WHERE label = '2' AND page = 1").fetchone()
    where, _ = _where(conn, pid[0])
    assert "running on from page 1 to page 2" in where


def test_a_sentence_running_on_in_lower_case_is_joined_without_a_flag(tmp_path, conn):
    from core.review.status import _where

    PdfGovDocIngester(clock=lambda: FIXED).ingest_full(broken(tmp_path), conn)
    pid = conn.execute("SELECT id FROM govdoc_paragraphs WHERE page = 1 AND para_no = 2").fetchone()
    assert _where(conn, pid[0])[0] == "pages 1 to 2, paragraph 2"


# ---------------------------------------------------------------- Claude review on #300


def _full_line(words: str, end: str) -> str:
    """A line set to the right margin (as a wrapped line is), ending with `end`."""
    text = end
    filler = words.split()
    k = 0
    while stringWidth(f"{filler[k % len(filler)]} {text}", "Times-Roman", 11) < W - 144 - 4:
        text = f"{filler[k % len(filler)]} {text}"
        k += 1
    return text


def test_next_number_after_a_full_wrapped_line_is_not_a_new_paragraph(tmp_path):
    """'... they met on January' runs to the margin and the next line opens '2. They': the
    sentence wrapped there; the writer did not start paragraph 2."""
    full = _full_line("the two of them were seen together and", "they met on January")
    runs = body(["1. The first paragraph.", f"2. {full}", "3. They then exchanged messages."])
    r = parse(write(tmp_path / "wrap.pdf", [runs]))
    assert [p.label for p in r.paragraphs] == ["1", "2"]
    assert flat(r.paragraphs[1].text).endswith(
        "they met on January 3. They then exchanged messages."
    )


def test_a_number_on_the_baseline_after_text_is_kept(tmp_path):
    """'see page' + '4' set as its own text object at the same size, on the baseline: not a
    footnote mark, so it stays in the text claims and quotes are read from."""
    first = "1. The call log is listed in the report, see page"
    after = 72 + stringWidth(first, "Times-Roman", 11)
    runs = [T(72, 90, first), T(after + 2.5, 90, "4"), T(after + 9, 90, "of the report.")]
    r = parse(write(tmp_path / "page4.pdf", [runs]))
    assert flat(r.paragraphs[0].text) == (
        "1. The call log is listed in the report, see page 4 of the report."
    )


def test_a_lettered_item_after_a_colon_on_the_next_page_is_not_joined(tmp_path, conn):
    p1 = body(["1. The first paragraph.", "2. The phone holds the following:"])
    p2 = body(["a. On March 3, 2026, a call to SUBJECT-1.", "3. The last paragraph."])
    PdfGovDocIngester(clock=lambda: FIXED).ingest_full(
        write(tmp_path / "items.pdf", [p1, p2]), conn
    )
    texts = [flat(p.text) for p in load_paragraphs(conn)]
    assert "2. The phone holds the following:" in texts
    assert "a. On March 3, 2026, a call to SUBJECT-1." in texts


def test_last_body_paragraph_is_not_flagged_because_footnotes_follow(tmp_path, conn):
    from core.ingest.govdoc import page_break_note

    runs = [
        *body(["1. The first paragraph ends here.", "2. The second paragraph ends here."]),
        T(72, 150, "Special Agent, FBI"),
        T(72, 650, "1", size=6, rise=3.5),
        T(78, 650, "Times are as displayed in the extraction reports, unless", size=9),
        T(72, 661, "noted otherwise", size=9),
    ]
    PdfGovDocIngester(clock=lambda: FIXED).ingest_full(write(tmp_path / "signed.pdf", [runs]), conn)
    rows = conn.execute("SELECT id, text FROM govdoc_paragraphs ORDER BY para_no").fetchall()
    sig = [pid for pid, t in rows if t.startswith("Special Agent")]
    note = [pid for pid, t in rows if "extraction reports" in t]
    assert sig and note
    assert page_break_note(conn, sig[0]) is None
    assert page_break_note(conn, note[0]) is None


def test_a_time_printed_after_the_page_break_names_its_own_page(tmp_path, conn):
    from core.timeline.stated import read_document

    p1 = body(["1. The first paragraph.", "2. On April 28, 2023, SUBJECT-1 wrote to the user and,"])
    p2 = body(["on April 29, 2023, at 9:15 p.m., the user replied.", "3. The last paragraph."])
    PdfGovDocIngester(clock=lambda: FIXED).ingest_full(
        write(tmp_path / "pages.pdf", [p1, p2]), conn
    )
    st = read_document(conn)
    assert {s.page for s in st if "April 28" in s.raw} == {1}
    assert {s.page for s in st if "April 29" in s.raw or "9:15" in s.raw} == {2}


# ---------------------------------------------------------------- Grok review of #300, round 1


def _raised_after(text: str, mark: str, rest: str, y: float = 90) -> list[T]:
    """`text`, then `mark` set smaller and raised right after it, then `rest`."""
    after = 72 + stringWidth(text, "Times-Roman", 11)
    tail = after + 0.5 + stringWidth(mark, "Times-Roman", 7) + 1
    return [T(72, y, text), T(after + 0.5, y, mark, size=7, rise=4.5), T(tail, y, rest)]


def test_a_raised_number_with_no_footnote_of_its_own_stays_in_the_text(tmp_path):
    """A superscript cents figure or exponent looks like a footnote mark. With no footnote on
    the page opening with it, it is kept (1.0 of govdoc-pdf/4 dropped '00' and '3')."""
    runs = [
        *_raised_after("1. The subject paid $25", "00", " for the phone on March 3, 2026."),
        *_raised_after("2. The distance was 10", "3", " meters from the door.", y=120),
    ]
    r = parse(write(tmp_path / "values.pdf", [runs]))
    texts = [flat(p.text) for p in r.paragraphs]
    assert texts == [
        "1. The subject paid $25 00 for the phone on March 3, 2026.",
        "2. The distance was 10 3 meters from the door.",
    ]
    assert not [m for m in r.furniture if m[1] in ("00", "3")]


def test_a_raised_mark_is_left_out_only_when_its_footnote_is_on_the_page(tmp_path):
    runs = [
        *_raised_after("1. The call was at 7:48 p.m.,", "1", " and lasted two minutes."),
        *_raised_after("2. The distance was 10", "3", " meters from the door.", y=120),
        T(72, 650, "1", size=6, rise=3.5),
        T(78, 650, "Times are as displayed in the extraction reports.", size=9),
    ]
    r = parse(write(tmp_path / "mixed.pdf", [runs]))
    texts = [flat(p.text) for p in r.paragraphs]
    assert texts[0] == "1. The call was at 7:48 p.m., and lasted two minutes."
    assert texts[1] == "2. The distance was 10 3 meters from the door."
    assert (1, "1") in r.furniture and (1, "3") not in r.furniture


def test_left_out_marks_and_lines_are_shown_at_import(tmp_path):
    """Nothing is dropped silently: the import's summary counts what was left out, and its
    audit-log entry lists it."""
    import hashlib
    import json
    import shutil

    from core.casework import cases
    from core.db import connect

    actor = "expert:Test Expert"
    case = cases.create_case(tmp_path / "home", "Layout", actor, clock=lambda: FIXED)
    pdf = footnoted(tmp_path)
    upload = cases.upload_path(case)
    shutil.copyfile(pdf, upload)
    sha = hashlib.sha256(upload.read_bytes()).hexdigest()
    c = connect(case.db)
    try:
        got = cases.import_upload(case, c, upload, sha, pdf.name, "govdoc", actor)
        (payload,) = c.execute(
            "SELECT payload_json FROM audit_log WHERE action = 'case.import'"
        ).fetchone()
    finally:
        c.close()
    assert "1 footnote mark" in got.summary and "left out" in got.summary
    left = json.loads(payload)["left_out"]
    assert {"page": 1, "text": "2", "why": "footnote mark"} in left
    assert any(x["why"] == "header or footer" for x in left)


def test_the_report_heading_names_the_pages_and_the_page_break_note(tmp_path, conn):
    """The claim heading changed with this reader, so the report's version changed too
    (an honest bundle exported by 0.42.0 must fail verify on the version, not on its bytes)."""
    from core.report.html import REPORT_VERSION, render_report

    p1 = body(
        ["1. The first paragraph.", '2. At 8:15 p.m., in a direct message, the user "DFIR Two"']
    )
    p2 = body(['asked "This Is DFIR," "Can you delete this?"', "3. The last paragraph."])
    PdfGovDocIngester(clock=lambda: FIXED).ingest_full(
        write(tmp_path / "guess.pdf", [p1, p2]), conn
    )
    pid = conn.execute("SELECT id FROM govdoc_paragraphs WHERE label = '2' AND page = 1").fetchone()
    conn.execute(
        "INSERT INTO claims (id, paragraph_id, text, claim_type, status) VALUES (?, ?, ?, ?, ?)",
        ("claim:t:1", pid[0], 'The user "DFIR Two" asked "Can you delete this?"',
         "communication", "accepted"),
    )  # fmt: skip
    html = render_report(conn)
    assert "pages 1 to 2, paragraph 2 (" in html
    assert "running on from page 1 to page 2" in html
    assert REPORT_VERSION == "0.64.0"  # a clash with main or #289 fails here until renumbered


def test_the_filler_reads_the_whole_paragraph_not_its_first_page_part(tmp_path, conn):
    """Grok round 1 on #300: the claim is stored on the first page part, which holds another
    date's year. Read alone it dates "May 7" in 2025; read whole, two years make the day
    ambiguous and the filler refuses it (filler 19)."""
    from core.audit._llm_json import prompt_body
    from core.audit.assumption_filler import LocalAssumptionFiller, stated_part_day
    from core.contracts import Claim, ClaimStatus, ClaimType
    from core.llm.runtime import FakeModel

    p1 = body(
        [
            "1. The first paragraph.",
            "2. On March 3, 2025, Detective Hale reviewed the phone extraction. The report",
            "states that the subject",
        ]
    )
    p2 = body(
        [
            "deleted all contact with REYES. On May 7, 2026, there was no Signal contact",
            "after 10:00 a.m.",
            "3. The last paragraph.",
        ]
    )
    PdfGovDocIngester(clock=lambda: FIXED).ingest_full(
        write(tmp_path / "years.pdf", [p1, p2]), conn
    )
    first, second = conn.execute(
        "SELECT id, text FROM govdoc_paragraphs WHERE label = '2' ORDER BY page"
    ).fetchall()
    text = "On May 7 there was no Signal contact after 10:00 a.m."
    assert stated_part_day(text, first[1]) is not None  # the trap: dated from part 1's year
    draft = prompt_body(
        (Path(__file__).resolve().parents[1] / "docs/prompts/assumptions.md").read_text("utf-8")
    )
    filler = LocalAssumptionFiller(FakeModel(name="f"), conn, template=draft)
    claim = Claim(id="c1", paragraph_id=first[0], text=text, claim_type=ClaimType.ABSENCE,
                  status=ClaimStatus.ACCEPTED)  # fmt: skip
    para = filler.paragraph_text(claim)
    assert first[1] in para and second[1] in para
    assert stated_part_day(text, para) is None


# ---------------------------------------------------------------- govdoc-pdf/6: footnote marks
# written as superscript characters, and the other ways a layout cut a sentence in two

MET = "1. The two men met on August 9, 2026, at the tavern."
CALLS = ("2. The log shows four missed calls from (555) 555-0101,", " all of them after noon.")
CUT = "Notably, none of"
REST = "the 212 messages was sent or received between 11:35 PM and 7:10 AM."
RETURNED = "3. The phone was returned."
NOTE = "The same call log shows that the last call took place on June 28, 2026,"
NOTE_END = "and lasted 3 minutes 12 seconds."
WHOLE = [MET, f"{CALLS[0]}{CALLS[1]} {CUT} {REST}", RETURNED]


def _run(x: float, y: float, *parts: tuple[str, float, float]) -> list[T]:
    """Runs set one after another on a line: (text, size, raised by)."""
    out = []
    for text, size, rise in parts:
        out.append(T(x, y, text, size, rise))
        x += stringWidth(text, "Times-Roman", size) + 0.5
    return out


def _marked(mark: str, raised: bool) -> list[T]:
    if raised:
        return _run(72, 104, (CALLS[0], 11, 0), (mark, 7, 4.5), (CALLS[1], 11, 0))
    return [T(72, 104, f"{CALLS[0]}{mark}{CALLS[1]}")]


def _note(opening: list[tuple[str, float, float]], y: float = 644, size: float = 8.5) -> list[T]:
    return [*_run(72, y, *opening), T(72, y + 10, NOTE_END, size)]


def _cut_at_a_footnote(marked: list[T], note: list[T]) -> list[list[T]]:
    """The layout of a re-test document of 2026-12-24: 'Notably, none of' at the foot of the
    page, its footnote, and 'the 212 messages was sent' on the next page."""
    p1 = [T(72, 90, MET), *marked, T(72, 118, CUT), *note]
    return [p1, body([REST, RETURNED], pitch=14)]


SMALL = 8.5
NOTE_OPENINGS = {
    "\u00b2 Text": [(f"\u00b2 {NOTE}", SMALL, 0.0)],
    "\u00b2Text": [(f"\u00b2{NOTE}", SMALL, 0.0)],
    "raised 2": [("2", 6.0, 3.5), (f" {NOTE}", SMALL, 0.0)],
    "raised 2, no space": [("2", 6.0, 3.5), (NOTE, SMALL, 0.0)],
    "plain 2": [(f"2 {NOTE}", SMALL, 0.0)],
    "2.": [(f"2. {NOTE}", SMALL, 0.0)],
    "(2)": [(f"(2) {NOTE}", SMALL, 0.0)],
}


@pytest.mark.parametrize("opening", NOTE_OPENINGS)
@pytest.mark.parametrize(("mark", "raised"), [("\u00b2", False), ("2", True)])
def test_a_sentence_runs_on_past_a_footnote_however_the_mark_is_written(
    tmp_path, conn, mark, raised, opening
):
    pages = _cut_at_a_footnote(_marked(mark, raised), _note(NOTE_OPENINGS[opening]))
    path = write(tmp_path / "marks.pdf", pages)
    r = PdfGovDocIngester(clock=lambda: FIXED).ingest_full(path, conn)
    *paras, note = whole(r.paragraphs).values()
    assert paras == WHOLE
    assert note.endswith(f"{NOTE} {NOTE_END}")
    assert r.marks == ((1, mark),)  # listed as left out, as printed
    assert cut_ends(conn, r.govdoc.id) == {}


def test_the_reader_version_names_the_changed_parse():
    assert PARSER_VERSION == "govdoc-pdf/6"


def _raw(*lines: tuple[float, str, float]) -> list[list]:
    """Segments as PDFium gives them: x0, y0, x1, y1, text, size."""
    return [[72.0, y, 72.0 + 5 * len(t), y + size, t, size] for y, t, size in lines]


@pytest.mark.parametrize(
    "mark", ["\u2070", "\u00b9", *"\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079"]
)
@pytest.mark.parametrize("space", ["", " "])
def test_every_superscript_digit_is_a_mark(mark, space):
    """One class of characters: Unicode keeps 1 to 3 apart from the rest."""
    page = _build_page(
        1,
        792.0,
        _raw(
            (90, f"1. The log shows four calls,{mark} all after noon.", 11.0),
            (104, "2. None was answered.", 11.0),
            (640, f"{mark}{space}Times are local.", 8.5),
        ),
        ocr=False,
        width=612.0,
    )
    assert page.lines[0].text == "1. The log shows four calls, all after noon."
    assert page.marks == (mark,)


def test_two_marks_and_two_digit_marks(tmp_path):
    p1 = [
        T(72, 90, MET),
        T(
            72,
            104,
            "2. The log shows four calls\u00b9\u00b2 and two texts.\u00b9\u00b3 Notably, none of",
        ),
        T(72, 644, "\u00b9\u00b2 Times are local.", 8.5),
        T(72, 654, "\u00b9\u00b3 Two of", 8.5),
        T(72, 664, "13 calls are listed twice.", 8.5),  # a wrapped line, not note 13 again
    ]
    r = parse(write(tmp_path / "two.pdf", [p1, body([REST, RETURNED], pitch=14)]))
    assert list(whole(r.paragraphs).values()) == [
        MET,
        f"2. The log shows four calls and two texts. Notably, none of {REST}",
        RETURNED,
        "\u00b9\u00b2 Times are local.",
        "\u00b9\u00b3 Two of 13 calls are listed twice.",
    ]


VALUES = "1. The room is 20 m\u00b2, x\u00b2 is 10\u00b2 and the crate is 5 ft\u00b3."


def test_superscripts_that_are_no_marks_stay_in_the_text(tmp_path):
    lines = [VALUES, "2. The log shows four calls,\u00b9 all after noon."]
    r = parse(write(tmp_path / "values.pdf", [body(lines)]))
    assert list(whole(r.paragraphs).values()) == lines  # no footnote on the page
    assert r.marks == ()


def test_values_stay_when_a_footnote_opens_with_the_same_number(tmp_path):
    p = [
        *body([VALUES, "2. The log shows four calls,\u00b2 all after noon."]),
        *_run(72, 126, ("3. The distance was 10", 11, 0), ("2", 7, 4.5), (" meters.", 11, 0)),
        T(72, 644, "\u00b2 Times are local.", 8.5),
    ]
    r = parse(write(tmp_path / "values-note.pdf", [p]))
    assert list(whole(r.paragraphs).values()) == [
        VALUES,
        "2. The log shows four calls, all after noon.",
        "3. The distance was 10 2 meters.",
        "\u00b2 Times are local.",
    ]
    assert r.marks == ((1, "\u00b2"),)


@pytest.mark.parametrize(
    "note",
    [
        pytest.param(
            _note([(f"\u00b2 {NOTE}", 11.0, 0.0)], size=11.0), id="note as large as the text"
        ),
        pytest.param(_note([(f"\u00b2 {NOTE}", SMALL, 0.0)], y=135), id="right under a full page"),
        pytest.param(
            [T(72, 632, "_" * 30), *_note([(f"\u00b2 {NOTE}", SMALL, 0.0)])], id="under a rule"
        ),
        pytest.param(
            [*_note([(f"\u00b2 {NOTE}", SMALL, 0.0)]), T(280, 700, "- 1 -", 9.0)],
            id="above a page number set high",
        ),
    ],
)
def test_a_footnote_set_off_in_another_way_is_still_one(tmp_path, note):
    path = write(tmp_path / "note.pdf", _cut_at_a_footnote(_marked("\u00b2", False), note))
    r = parse(path)
    assert list(whole(r.paragraphs).values()) == [*WHOLE, f"\u00b2 {NOTE} {NOTE_END}"]
    if any(set(t.text) == {"_"} for t in note):
        assert (1, "_" * 30) in r.furniture  # listed, not dropped silently


def test_a_footnote_that_runs_on_to_the_next_page_is_one_paragraph(tmp_path):
    p1, p2 = _cut_at_a_footnote(_marked("\u00b2", False), [T(72, 654, f"\u00b2 {NOTE}", SMALL)])
    r = parse(write(tmp_path / "long-note.pdf", [p1, [*p2, T(72, 654, NOTE_END, SMALL)]]))
    assert list(whole(r.paragraphs).values()) == [*WHOLE, f"\u00b2 {NOTE} {NOTE_END}"]


def test_the_rows_of_a_small_table_are_not_footnotes(tmp_path):
    rows = [f"{i} 03/0{i}/2026 9:14 PM outgoing" for i in range(1, 5)]
    p = [*body(["1. The calls are:"]), *(T(72, 200 + 10 * i, t, 8.5) for i, t in enumerate(rows))]
    r = parse(write(tmp_path / "rows.pdf", [p, body(["2. The phone was returned."])]))
    assert list(whole(r.paragraphs).values()) == [
        "1. The calls are:", " ".join(rows), "2. The phone was returned."
    ]  # fmt: skip


@pytest.mark.parametrize("gap", [0.0, 0.25, 0.8])
def test_a_number_beside_a_raised_mark_is_neither_lost_nor_added(tmp_path, gap):
    """'lasted', a raised 2, then '3' at the end of the line: PDFium gave the '3' the size of a
    space it had put in itself, so the reader took it for the mark of footnote 3 and the call
    lasted 'minutes'. And a mark set tight against the next word was read with it as well: 'He
    called from 4 an iPhone'."""
    pdfmetrics.registerFont(TTFont("Vera", "Vera.ttf"))  # comes with reportlab
    c = canvas.Canvas(str(tmp_path / "beside.pdf"), pagesize=(W, H), invariant=1)

    def draw(y: float, text: str, mark: str, rest: str) -> None:
        x = 72 + stringWidth(text, "Vera", 11) + gap
        for at, up, size, s in ((72, 0, 11, text), (x, 4.5, 7, mark), (x + 4 + gap, 0, 11, rest)):
            c.setFont("Vera", size)
            c.drawString(at, H - y + up, s)

    draw(90, "1. It rang and the call lasted", "2", " 3")
    draw(104, "minutes.", "3", "")
    draw(118, "2. He called from", "4", " an iPhone.")
    for y, text in ((644, "2 Times are local."), (654, "3 Two rang."), (664, "4 One is listed.")):
        c.setFont("Vera", 8.5)
        c.drawString(72, H - y, text)
    c.showPage()
    c.save()
    r = parse(tmp_path / "beside.pdf")
    assert list(whole(r.paragraphs).values())[:2] == [
        "1. It rang and the call lasted 3 minutes.",
        "2. He called from an iPhone.",
    ]
    assert r.marks == ((1, "2"), (1, "3"), (1, "4"))


# ---------------------------------------------------------------- headers, footers, stamps


def _pages_with(header: list[str], at: float, x: float = 72.0) -> list[list[T]]:
    pages = [body([MET, "2. None of"]), body(["the calls was answered.", RETURNED])]
    pages += [body([f"{n}. The phone rang."]) for n in range(4, 2 + len(header))]
    return [[*p, *([T(x, at, h, 8.0)] if h else [])] for p, h in zip(pages, header, strict=True)]


@pytest.mark.parametrize(
    ("header", "at"),
    [
        (["", "Affidavit of J. Doe, Page 2"], 40.0),  # on the second page only
        (["", "Affidavit of J. Doe", "", "Affidavit of J. Doe"], 40.0),  # on every other page
        (["State v. Doe", "State v. Doe"], 66.0),  # lower than the margin
        (["Page 1 of 2", "Page 2 of 2"], 715.0),  # higher than the margin
        (["Affidavit page 1 of 2", "Affidavit page 2 of 2"], 715.0),
        (["1", "2"], 715.0),
        (["GOV-000123", "GOV-000124"], 720.0),  # a Bates stamp
    ],
)
def test_a_header_footer_or_stamp_does_not_cut_a_sentence(tmp_path, header, at):
    r = parse(write(tmp_path / "edge.pdf", _pages_with(header, at), footer=False))
    paras = list(whole(r.paragraphs).values())
    assert paras[:3] == [MET, "2. None of the calls was answered.", RETURNED]
    assert [t for _, t in r.furniture] == [h for h in header if h]


def test_a_sentence_or_a_log_row_in_one_place_on_two_pages_is_kept(tmp_path):
    """The same words at the same height on two pages are a running line only when set off from
    the text, and rows of a call log only share their shape."""
    same = "between 11:35 PM on August 9 and 7:10 AM on August 10, 2026."
    pages = [
        body(["1. None was sent", "or received"], top=655),
        body([same, "2. None was opened", "or received"], top=90),
        body([same, "3. The last paragraph."], top=90),
    ]
    r = parse(write(tmp_path / "same.pdf", pages, footer=False))
    assert r.furniture == ()
    row = "03/0{0}/2026 9:1{0} PM (555) 555-010{0} Outgoing"
    logs = [[T(72, 70, row.format(a), 8.5), *body([f"Log {a} goes on."])] for a in (1, 5, 2)]
    r = parse(write(tmp_path / "log.pdf", logs, footer=False))
    assert r.furniture == ()


# ---------------------------------------------------------------- sentences across a page break


@pytest.mark.parametrize(
    ("before", "after", "noted"),
    [
        ("2. The message was sent by Mr.", "Diaz on March 3.", True),
        ("2. None was sent at 3:03 p.m.", "on March 3.", True),
        ("2. The phone holds no calls;", "it holds two texts.", True),
        ("2. DIAZ wrote:", '"need u to grab 4."', True),
        ("2. DIAZ sent the following:", "two photographs and a video.", True),
        ("2. The phone received a call from (919)", "205-9852 that lasted four minutes.", True),
        ('2. The user "DFIR Two"', "Diaz knew wrote back.", True),
        (_to_the_margin("They were reviewed by Det."), "Ruiz on March 3.", True),
        ("2. None of", "the calls was answered.", False),
    ],
)
def test_a_sentence_is_read_across_a_page_break(tmp_path, conn, before, after, noted):
    before = before if before.startswith("2.") else f"2. {before}"
    pages = [body([MET, before]), body([after, RETURNED])]
    r = PdfGovDocIngester(clock=lambda: FIXED).ingest_full(write(tmp_path / "b.pdf", pages), conn)
    assert list(whole(r.paragraphs).values()) == [MET, f"{before} {after}", RETURNED]
    note = page_break_note(conn, r.paragraphs[1].id)
    assert (note is not None and "running on from page 1 to page 2" in note) == noted


def test_a_page_break_between_two_sentences_is_noted(tmp_path, conn):
    """Nothing printed tells whether page 2 opens a new paragraph or goes on with paragraph 2, so
    the text stays apart and says so. No sentence is cut."""
    pages = [
        body([MET, "2. The phone holds two texts."]),
        body(["Neither names DIAZ.", RETURNED]),
    ]
    r = PdfGovDocIngester(clock=lambda: FIXED).ingest_full(write(tmp_path / "s.pdf", pages), conn)
    by_text = {flat(p.text): page_break_note(conn, p.id) for p in r.paragraphs}
    assert by_text.pop("Neither names DIAZ.") == (
        "has no number of its own at the top of page 2 and may be the rest of paragraph 2;"
        " check the printed pages"
    )
    assert set(by_text.values()) == {None}
    assert cut_ends(conn, r.govdoc.id) == {}


def test_a_double_spaced_sentence_is_not_cut_on_a_page_with_single_spaced_text(tmp_path):
    """Re-test document d6, paragraphs 21 and 22: the signature block set the page's usual pitch,
    so each double-spaced line became a paragraph."""
    words = "Because its targets are not aware of the investigation, I ask the Court"
    first = f"2. {_to_the_margin(words)}"
    block = [f"{w} ______________" for w in ("Name", "Title", "Office", "Date", "Judge", "Seal")]
    p = [
        *body(
            [MET, first, "that this affidavit be sealed until further order.", RETURNED], pitch=26
        ),
        *body(block, top=230, pitch=13),
    ]
    r = parse(write(tmp_path / "double.pdf", [p]))
    assert list(whole(r.paragraphs).values())[:3] == [
        MET, f"{first} that this affidavit be sealed until further order.", RETURNED
    ]  # fmt: skip


def test_a_line_in_capitals_inside_a_sentence_is_no_heading(tmp_path):
    full = f"2. {_to_the_margin('The only words the phone sent that day were the')}"
    caps = '"DONT CALL ME AGAIN OR ELSE" AND "WHO IS THIS I DONT KNOW YOU" AND'
    lines = [MET, full, caps, "nothing else at all.", RETURNED]
    r = parse(write(tmp_path / "caps-mid.pdf", [body(lines)]))
    assert list(whole(r.paragraphs).values()) == [MET, " ".join(lines[1:4]), RETURNED]


# ---------------------------------------------------------------- what the reader cannot join


def _notes(conn, r: GovDocIngestResult) -> dict[str, str | None]:
    return {flat(p.text): page_break_note(conn, p.id) for p in r.paragraphs}


def test_a_stamp_does_not_hide_that_a_paragraph_may_run_on(tmp_path, conn):
    """It is read after the page's first paragraph, here the only one, so it stood between the two
    and nothing said that the second may be the first's rest."""
    first = body(["2. The log shows four calls that night."])
    rest = "The last call took place on June 28, 2026."
    for name, stamp in (("plain", []), ("stamped", [T(400, 60, "FILED 08/14/2026 CLERK")])):
        path = write(
            tmp_path / f"{name}.pdf", [body([MET]), [*first, *stamp], body([rest, RETURNED])]
        )
        r = PdfGovDocIngester(clock=lambda: FIXED).ingest_full(path, conn)
        if stamp:
            assert "FILED 08/14/2026 CLERK" in [flat(p.text) for p in r.paragraphs]
            assert len(r.aside) == 1
        assert "may be the rest of paragraph 2" in (_notes(conn, r)[rest] or ""), name


def test_a_paragraphs_own_last_line_read_as_a_stamp_still_marks_it_cut(tmp_path, conn):
    """Drawn first and at the foot, the line looks like a stamp; the rest must not look whole."""
    tail = "but the call was not answered."
    text = body(["2. Two calls were made.", "3. REYES called DIAZ at 9:05 p.m."], top=679)
    pages = [body([MET]), [T(72, 715, tail), *text], body(["4. The phone was returned."])]
    r = PdfGovDocIngester(clock=lambda: FIXED).ingest_full(write(tmp_path / "t.pdf", pages), conn)
    assert len(r.aside) == 1
    (cut,) = [p for p in r.paragraphs if "REYES" in p.text]
    assert {n for n, c in cut_ends(conn, r.govdoc.id).items() if c.ends} == {cut.para_no}
    assert "ends mid-sentence" in (_notes(conn, r)[flat(cut.text)] or "")


def test_both_halves_of_a_cut_sentence_say_so(tmp_path, conn):
    """A header the reader cannot tell from text stands between the halves."""
    pages = [body([MET, "2. None of"]), [T(72, 40, "Affidavit of J. Doe"), *body(["the calls was"
             " answered.", RETURNED])]]  # fmt: skip
    r = PdfGovDocIngester(clock=lambda: FIXED).ingest_full(
        write(tmp_path / "h.pdf", pages, footer=False), conn
    )
    cut = cut_ends(conn, r.govdoc.id)
    assert {n: (c.opens, c.ends) for n, c in cut.items()} == {2: (False, True), 3: (True, False)}
    # a page asks for one paragraph at a time, and gets the same answer
    paras = _body_paragraphs(conn, r.govdoc.id)
    assert {p.para_no: _cut_at(paras, i) for i, p in enumerate(paras)} == {
        p.para_no: cut.get(p.para_no, CutEnds()) for p in paras
    }
    notes = _notes(conn, r)
    assert "ends mid-sentence on page 2" in (notes["Affidavit of J. Doe"] or "")
    assert (notes["the calls was answered."] or "").startswith("opens mid-sentence on page 2")
    assert notes[MET] is None and notes[RETURNED] is None


@pytest.mark.parametrize(
    "lines",
    [
        ["2. The phone holds two calls; and", "b. two texts."],
        ["2. The phones are:", "a black iPhone;", "a gray Pixel."],
        ["2. The phones are:", "\u2022 a black iPhone", "\u2022 a gray Pixel"],
        ["2. The calls are:", "09:14 outgoing 0:12", "09:20 incoming 1:03"],
        ["2. The phone was returned.", "iMessage was not in use."],
        ["THE PEOPLE,", "v.", "CALEB PRYCE,", "Defendant."],
        ["2. The phone was returned.", "PROBABLE CAUSE", "The phone rang."],
    ],
)
def test_lists_names_and_headings_are_no_cut_sentences(tmp_path, conn, lines):
    runs = [T(72, 90 + 40 * i, t) for i, t in enumerate([MET, *lines])]
    r = PdfGovDocIngester(clock=lambda: FIXED).ingest_full(write(tmp_path / "l.pdf", [runs]), conn)
    assert cut_ends(conn, r.govdoc.id) == {}


# ---------------------------------------------------------------- a footnote on the page beside


SMALL_1, SMALL_2 = "1 Times are local.", "2 Two of them are listed twice."


def _calls(n: int, mark: str, y: float = 104) -> list[T]:
    """A raised mark with a number right after it: '919 calls, of which' 2 '126 were to DIAZ.'"""
    parts = (("919 calls, of which", 11, 0), (mark, 7, 4.5), (" 126 were to DIAZ.", 11, 0))
    return _run(72, y, (f"{n}. The log shows ", 11, 0), *parts)


def _foot(text: str, y: float) -> list[T]:
    mark, words = text.split(" ", 1)
    return _run(72, y, (mark, 6, 3.5), (f" {words}", SMALL, 0))


RANG = _run(72, 90, ("1. It rang four times", 11, 0), ("1", 7, 4.5), (" on March 3.", 11, 0))
READ = "The log shows 919 calls, of which 126 were to DIAZ."


@pytest.mark.parametrize("where", ["after", "before", "before, under another note"])
def test_a_mark_whose_footnote_is_on_the_page_beside_is_left_out(tmp_path, conn, where):
    """Overseer's check of #384: Writer moved note 12 to the next page, and Typst set note 2 on
    the page before, so '919 calls, of which 12 126 were to' put a false number in the claim."""
    if where == "after":
        pages = [
            [*RANG, *_calls(2, "2"), *_foot(SMALL_1, 650)],
            [*body([RETURNED, "4. It was charged."]), *_foot(SMALL_2, 650)],
        ]
    elif where == "before":
        p1 = [*RANG, *_foot(SMALL_1, 650)]
        p2 = [*body(["2. It was charged.", "It was locked."]), *_foot(SMALL_2, 650)]
        pages = [p1, p2, _calls(3, "2", 90)]
    else:
        pages = [[*RANG, *_foot(SMALL_1, 650), *_foot(SMALL_2, 662)], _calls(2, "2", 90)]
    r = PdfGovDocIngester(clock=lambda: FIXED).ingest_full(write(tmp_path / "b.pdf", pages), conn)
    read = list(whole(r.paragraphs).values())
    assert [p[3:] for p in read if "919" in p] == [READ]
    assert read[-2:] == [SMALL_1, SMALL_2]
    page = {"after": 1, "before": 3}.get(where, 2)
    assert r.marks == ((1, "1"), (page, "2"))  # listed as left out
    assert set(_notes(conn, r).values()) == {None}


@pytest.mark.parametrize("why", ["not the next number", "the note has its own mark"])
def test_a_raised_number_that_does_not_fit_the_count_stays_and_is_noted(tmp_path, conn, why):
    from core.report.html import render_report

    if why == "not the next number":  # 1, then 5
        mark = "5"
        p2 = [
            *body([RETURNED, "4. It was charged."]),
            *_foot("5 Two of them are listed twice.", 650),
        ]
    else:  # '2' is due, but note 2 belongs to the mark on its own page
        mark = "2"
        p2 = [
            *_run(72, 90, ("3. It was returned", 11, 0), ("2", 7, 4.5), (" to him.", 11, 0)),
            *_foot(SMALL_2, 650),
        ]
    pages = [[*RANG, *_calls(2, mark), *_foot(SMALL_1, 650)], p2]
    r = PdfGovDocIngester(clock=lambda: FIXED).ingest_full(write(tmp_path / "k.pdf", pages), conn)
    kept = next(p for p in r.paragraphs if p.label == "2")
    assert flat(kept.text) == f"2. The log shows 919 calls, of which {mark} 126 were to DIAZ."
    assert (1, mark) not in r.marks
    note = (
        f"a raised number, {mark}, stands in a sentence on page 1 and may be a footnote's mark;"
        " check the printed page"
    )
    notes = _notes(conn, r)
    assert notes.pop(flat(kept.text)) == note
    assert set(notes.values()) == {None}
    conn.execute(
        "INSERT INTO claims (id, paragraph_id, text, claim_type, status) VALUES (?, ?, ?, ?, ?)",
        ("claim:t:1", kept.id, "The log shows 919 calls", "count", "accepted"),
    )
    assert f"page 1, paragraph 2 ({html.escape(note)})" in render_report(conn)


def test_two_raised_numbers_in_a_paragraph_make_one_note(tmp_path, conn):
    """No footnote opens with either. The 2 of an area is no mark and gets no note."""
    p = [
        *_calls(1, "4", 90),
        *_run(72, 104, ("They went to DIAZ", 11, 0), ("5", 7, 4.5), (" and to no other.", 11, 0)),
        *_run(72, 118, ("2. The room measures 40 m", 11, 0), ("2", 7, 4.5), (" in all.", 11, 0)),
    ]
    PdfGovDocIngester(clock=lambda: FIXED).ingest_full(write(tmp_path / "t.pdf", [p]), conn)
    ids = conn.execute("SELECT id FROM govdoc_paragraphs ORDER BY para_no").fetchall()
    assert [page_break_note(conn, i) for (i,) in ids] == [
        "raised numbers, 4 and 5, stand in sentences on page 1 and may be footnotes' marks;"
        " check the printed page",
        None,
    ]


KEPT = "{}, stands in a sentence on page 1 and may be a footnote's mark; check the printed page"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("2. He was arrested on March 10", " and the phone was off."),
        ("2. The log shows 10", " calls that day."),
        ("2. He was arrested on March 9", " and the phone was off."),
        ("2. The tower stands 9 km", " from the store."),
    ],
)
@pytest.mark.parametrize("elsewhere", [False, True])
def test_a_mark_after_a_number_is_never_a_second_number_unseen(
    tmp_path, conn, before, after, elsewhere
):
    """'on March 10' and a raised 5 was stored as 'March 10 5', a number of the sentence, with no
    note. It is left out when nothing else on the page can be footnote 5's mark; when something
    can, it stays and the examiner is told."""
    page = [
        *body(["1. It rang four times."]),
        *_run(72, 104, (before, 11, 0), ("5", 7, 4.5), (after, 11, 0)),
        *_foot("5 Times are local.", 650),
    ]
    if elsewhere:
        page += _run(72, 118, ("3. He left,", 11, 0), ("5", 7, 4.5), (" and slept.", 11, 0))
    r = PdfGovDocIngester(clock=lambda: FIXED).ingest_full(write(tmp_path / "t.pdf", [page]), conn)
    para = next(p for p in r.paragraphs if p.label == "2")
    note = page_break_note(conn, para.id)
    if elsewhere:
        assert flat(para.text) == f"{before} 5{after}"
        assert note == "a raised number, " + KEPT.format(5)
    else:
        assert flat(para.text) == f"{before}{after}"
        assert note is None


@pytest.mark.parametrize("text", ["2. He was arrested on March 10", "2. The room measures 40 m"])
@pytest.mark.parametrize("written", ["raised", "\u00b2"])
def test_a_number_that_may_be_a_mark_is_kept_and_noted(tmp_path, conn, text, written):
    """The page's footnote 2 has no mark but the 2 after 'm' (or the character after '10', which
    always stays): it may be a power or the mark."""
    raised = written == "raised"
    line = [(text, 11, 0), ("2", 7, 4.5), (" and so on.", 11, 0)]
    p = [
        *body(["1. It rang four times."]),
        *(_run(72, 104, *line) if raised else [T(72, 104, f"{text}{written} and so on.")]),
        *_foot("2 Times are local.", 650),
    ]
    r = PdfGovDocIngester(clock=lambda: FIXED).ingest_full(write(tmp_path / "t.pdf", [p]), conn)
    para = next(p for p in r.paragraphs if p.label == "2")
    if raised and "March" in text:
        assert flat(para.text) == f"{text} and so on."  # it can only be the mark
        return
    assert flat(para.text) == f"{text}{' 2' if raised else written} and so on."
    assert page_break_note(conn, para.id) == "a raised number, " + KEPT.format(
        "2" if raised else written
    )


def test_two_raised_numbers_after_values_both_stay(tmp_path, conn):
    """'March 9' and '10', each with a raised 9: one of them is footnote 9's mark, and leaving
    both out would turn 10 to the 9th into 10."""
    p = [
        *_run(72, 90, ("1. It rang on March 9", 11, 0), ("9", 7, 4.5), (" at noon.", 11, 0)),
        *_run(72, 104, ("2. The drive holds 10", 11, 0), ("9", 7, 4.5), (" bytes.", 11, 0)),
        *_foot("9 Times are local.", 650),
    ]
    r = PdfGovDocIngester(clock=lambda: FIXED).ingest_full(write(tmp_path / "t.pdf", [p]), conn)
    assert [flat(p.text) for p in r.paragraphs if p.label] == [
        "1. It rang on March 9 9 at noon.",
        "2. The drive holds 10 9 bytes.",
    ]
    assert all(
        "a raised number, 9," in (n or "") for t, n in _notes(conn, r).items() if t[1] == "."
    )


def test_a_raised_number_at_a_paragraphs_end_does_not_hide_the_next_number(tmp_path):
    """The raised 3 stays, for no footnote opens with it, and it hid the full stop: paragraph 3
    was read as the end of paragraph 2."""
    full = "2. The log shows that nobody answered the calls."
    while stringWidth(f"{full} It rang.", "Times-Roman", 11) < W - 150:
        full = full.replace("nobody", "nobody there", 1)
    lines = ["1. The phone was seized.", f"{full} It rang."]
    p = body([lines[0]], pitch=14) + _run(72, 104, (lines[1], 11, 0), ("3", 7, 4.5))
    p += body(["3. He left."], top=118)
    r = parse(write(tmp_path / "t.pdf", [p]))
    assert [x.label for x in r.paragraphs] == ["1", "2", "3"]


@pytest.mark.parametrize("apart", [True, False])
def test_a_table_right_under_its_paragraph_is_no_cut_sentence(tmp_path, conn, apart):
    """Its rows have no full stop. Taken for half a sentence, the whole table was never sent."""
    rows = [("REYES", "DIAZ", "Mar 5", f"9:0{i} PM") for i in range(1, 7)]
    head = body(["2. Table 1 lists the calls that the examiner found on Item 1."])
    if apart:
        table = [
            T(72 + 90 * j, 104 + 14 * i, c) for i, r in enumerate(rows) for j, c in enumerate(r)
        ]
    else:
        table = [T(72, 104 + 14 * i, " ".join(row)) for i, row in enumerate(rows)]
    r = PdfGovDocIngester(clock=lambda: FIXED).ingest_full(
        write(tmp_path / "t.pdf", [body([MET]), [*head, *table], body([RETURNED])]), conn
    )
    assert any("Table 1" in p.text and "9:06 PM" in p.text for p in r.paragraphs)
    assert cut_ends(conn, r.govdoc.id) == {}
