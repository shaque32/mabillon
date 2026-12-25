"""Layouts the paragraph reader used to cut (claim extraction and fidelity checks, 2026-12-15):
a short all-caps last line, superscript footnote marks, a footnote block at the foot of a page
that a paragraph runs past, and pleading paper's line-number column. Every document here is
drawn in the test; none comes from a real case."""

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from core.claims.propose import load_paragraphs
from core.contracts import GovDocParagraph
from core.db import apply_schema
from core.ingest.govdoc import (
    _SHORT_FORMS,
    _TITLES,
    GovDocIngestResult,
    PdfGovDocIngester,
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
    assert REPORT_VERSION == "0.47.0"  # a clash with main or #289 fails here until renumbered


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
