import random
from pathlib import Path

import pytest

from core.audit._llm_json import prompt_body
from core.claims.extract import (
    CLAIMS_SCHEMA,
    LocalClaimExtractor,
    names_not_in,
    quotes_in,
    settle_quote_ends,
)
from core.contracts import ClaimExtractor, ClaimStatus, ClaimType, GovDocParagraph
from tests.fake_model import FakeModel

DRAFT = prompt_body((Path(__file__).parents[1] / "docs/prompts/claims.md").read_text("utf-8"))

PARA = GovDocParagraph(
    id="para:gd1:5",
    govdoc_id="gd1",
    page=1,
    para_no=5,
    label="5",
    char_start=0,
    char_end=120,
    text="On March 5, 2026, the user of Item 1 sent 14 messages to Marc Garage. "
    "None of them mention money.",
)


def extractor(*replies, **kw):
    model = FakeModel(*replies, **kw)
    return LocalClaimExtractor(model, template=DRAFT), model


def test_conforms_to_contract_protocol():
    ex, _ = extractor({"claims": []})
    _: ClaimExtractor = ex


def test_verbatim_spans_kept_others_dropped():
    reply = {
        "claims": [
            {
                "text": "The user of Item 1 sent 14 messages to Marc Garage on March 5, 2026.",
                "claim_type": "count",
                "span": "the user of Item 1 sent 14 messages to Marc Garage",
            },
            {
                "text": "None of the messages mention money.",
                "claim_type": "absence",
                "span": "None of them mention cash.",  # not verbatim
            },
            {"text": "Extra", "claim_type": "guilt", "span": "None of them"},  # bad type
            {"text": "No span", "claim_type": "event"},  # missing field
        ]
    }
    ex, model = extractor(reply)
    claims = ex.extract([PARA])
    assert [c.claim_type for c in claims] == [ClaimType.COUNT]
    c = claims[0]
    assert c.id == "claim:para:gd1:5:1"
    assert c.paragraph_id == PARA.id
    assert c.status is ClaimStatus.PROPOSED
    assert c.model_run_id == "run:fake:1"
    assert [d.index for d in ex.drops] == [1, 2, 3]
    assert model.schemas[0] is CLAIMS_SCHEMA
    assert PARA.text in model.prompts[0]


def test_whole_output_dropped_is_recorded():
    ex, _ = extractor("not json")
    assert ex.extract([PARA]) == []
    assert ex.drops[0].index is None
    (call,) = ex.recorder.calls
    assert call.raw_output == "not json" and ex.drops[0].model_call_id == call.id


def test_duplicates_dropped_and_empty_paragraph_skipped():
    item = {"text": "None of them mention money.", "claim_type": "event", "span": "None of them"}
    ex, model = extractor({"claims": [item, item]})
    empty = PARA.model_copy(update={"id": "para:gd1:6", "text": "  "})
    assert len(ex.extract([PARA, empty])) == 1
    assert len(model.prompts) == 1
    assert ex.drops[0].reason == "duplicate claim"


def test_claim_with_invented_number_is_dropped():
    reply = {
        "claims": [
            {
                "text": "The user of Item 1 sent 15 messages to Marc Garage.",
                "claim_type": "count",
                "span": "the user of Item 1 sent 14 messages to Marc Garage",
            },
            {"text": "Blank span.", "claim_type": "event", "span": "   "},
        ]
    }
    ex, _ = extractor(reply)
    assert ex.extract([PARA]) == []
    assert "numbers not in paragraph" in ex.drops[0].reason
    assert ex.drops[1].reason == "span not verbatim in paragraph"


def test_span_across_a_pdf_line_break_is_kept():
    from core.claims.extract import span_in

    para = '6. PETROV wrote to @northstar: "need 2 more by friday". The package in\nthe message'
    assert span_in("The package in the message", para)  # the model wrote a space for the break
    assert span_in("The package in\nthe message", para)
    assert not span_in("The package is in the message", para)  # words still exact
    assert not span_in("the package in the message", para)  # case still exact
    assert not span_in("   ", para)


def test_a_word_the_page_parts_at_a_line_end_is_still_the_documents_word():
    """Affidavit pages break words: "counter-" / "feit". A model writes "counterfeit", and the
    claim was thrown away. A hyphen the word has anyway ("well-" / "known") may be kept too."""
    from core.claims.extract import quotes_in, settle_quote_ends, span_in

    para = (
        '9. The tickets are counter-\nfeit tablets. REYES wrote, "bring the well-\nknown counter-\n'
        'feits to 555-\n0142." He is self-\nemployed.'
    )
    assert span_in("The tickets are counterfeit tablets.", para)
    assert span_in("The tickets are counter-feit tablets.", para)
    assert span_in("The tickets are counter-\nfeit tablets.", para)
    assert span_in("He is self-employed.", para)
    assert not span_in("The tickets are counter feit tablets.", para)
    assert not span_in("The tickets are encounterfeit tablets.", para)
    assert quotes_in('REYES wrote "bring the well-known counterfeits to 555-0142."', para)
    assert quotes_in('REYES wrote "counterfeits".', para)
    assert not quotes_in('REYES wrote "feits to".', para)  # never part of a word
    assert not quotes_in('REYES wrote "bring the known counterfeits".', para)
    assert not quotes_in('REYES wrote "to 5550142".', para)  # digits are never run together
    whole = "bring the well-known counterfeits to 555-0142"
    assert settle_quote_ends(f'REYES wrote "{whole}," then called.', para) == (
        f'REYES wrote "{whole}", then called.'
    )
    cut = 'REYES wrote "the well-known counterfeits."'  # the message goes on
    assert settle_quote_ends(cut, para) == cut
    # reader versions up to govdoc-pdf/5 stored that hyphen as a control character
    assert span_in("refers to counterfeit", "refers to counter\x02\nfeit oxycodone")
    # a hyphen inside a line, and a dash that closes a line, part nothing
    assert not span_in("a reentry", "a re-entry")
    assert not span_in("he leftthen", "he left -\nthen")


def test_claim_quoting_words_the_paragraph_did_not_write_is_dropped():
    """Claude review on #305: v1.1 keeps a message's quoted words in its claim, so the quote is
    checked like the span: a tidied quote is dropped, never stored."""
    para = GovDocParagraph(
        id="para:gd1:6",
        govdoc_id="gd1",
        page=1,
        para_no=6,
        label="6",
        char_start=0,
        char_end=80,
        text='6. On March 5, 2026, PETROV wrote to REYES: "u got the\nstuff?" REYES didn’t answer.',
    )
    span = "PETROV wrote to REYES"
    reply = {
        "claims": [
            {
                "text": 'On March 5, 2026, PETROV wrote to REYES "u got the stuff?".',
                "claim_type": "communication",
                "span": span,
            },
            {
                "text": 'On March 5, 2026, PETROV wrote to REYES "you got the stuff?".',
                "claim_type": "communication",
                "span": span,
            },
            {"text": "REYES didn't answer PETROV.", "claim_type": "absence", "span": "REYES"},
        ]
    }
    ex, _ = extractor(reply)
    reply["claims"].append(
        {
            "text": '"U got the stuff?" was written by PETROV.',
            "claim_type": "communication",
            "span": span,
        }
    )  # a claim opening on the quote capitalizes it: kept
    kept = [c.text for c in ex.extract([para])]
    assert kept == [
        'On March 5, 2026, PETROV wrote to REYES "u got the stuff?".',
        "REYES didn't answer PETROV.",
        '"U got the stuff?" was written by PETROV.',
    ]
    assert [d.reason for d in ex.drops] == ["quote not verbatim in paragraph"]


def test_a_claim_with_a_long_quote_is_kept():
    words = "word " * 150  # about 750 characters, over v1.0's 600 limit
    text = f'6. PETROV wrote to REYES: "{words.strip()}".'
    para = GovDocParagraph(
        id="para:gd1:7",
        govdoc_id="gd1",
        page=1,
        para_no=7,
        label="6",
        char_start=0,
        char_end=len(text),
        text=text,
    )
    claim = f'PETROV wrote to REYES "{words.strip()}".'
    ex, _ = extractor(
        {
            "claims": [
                {"text": claim, "claim_type": "communication", "span": "PETROV wrote to REYES"}
            ]
        }
    )
    assert [c.text for c in ex.extract([para])] == [claim]


# ---------------------------------------------------------------- Grok review of #305, round 1

NAMED = GovDocParagraph(
    id="para:gd1:7",
    govdoc_id="gd1",
    page=1,
    para_no=7,
    label="7",
    char_start=0,
    char_end=120,
    text="7. On March 5, 2026, PETROV sent REYES a message from the Item 1 phone. At 9:05 p.m. "
    'the subject wrote "ok" to the other phone.',
)


def _claims(*texts: str, span: str = "PETROV sent REYES a message") -> dict:
    return {"claims": [{"text": t, "claim_type": "communication", "span": span} for t in texts]}


def test_a_claim_naming_a_handle_or_file_the_paragraph_never_wrote_is_dropped():
    """An invented handle or file passed extraction and Accept all (Grok round 1 on #305); each
    is dropped as "name not in paragraph". A faithful claim is kept."""
    faithful = "On March 5, 2026, PETROV sent REYES a message from the Item 1 phone."
    ex, _ = extractor(
        _claims(
            "On March 5, 2026, PETROV sent REYES a message from Item 1 on Signal from"
            " @northstar_ops.",
            "On March 5, 2026, PETROV sent REYES a message with the file dropbox_map.jpg.",
            faithful,
        )
    )
    assert [c.text for c in ex.extract([NAMED])] == [faithful]
    assert [d.reason for d in ex.drops] == [
        "name not in paragraph: ['@northstar_ops']",
        "name not in paragraph: ['dropbox_map.jpg']",
    ]


def test_an_invented_sender_with_a_real_quote_and_time_is_kept_and_flagged():
    """The paragraph says only "the subject": a claim that names a sender is not the
    affidavit's claim, even with the quote and time it really printed. A word in capitals is a
    weak sign of a name, and the re-test (2026-12-24) lost 15 true claims a pass to it, so the
    claim is kept, marked with the word, and left out of Accept all."""
    para = NAMED.model_copy(
        update={
            "id": "para:gd1:8",
            "text": '8. At 9:05 p.m. the subject wrote "ok" to the other phone.',
        }
    )
    kept = 'At 9:05 p.m. the subject wrote "ok" to the other phone.'
    invented = 'REYES sent "ok" at 9:05 p.m.'
    ex, _ = extractor(_claims(invented, kept, span="the subject wrote"))
    assert [c.text for c in ex.extract([para])] == [invented, kept]
    assert ex.drops == []
    assert names_not_in(invented, para.text) == ["REYES"]
    assert names_not_in(kept, para.text) == []


def test_an_unclosed_or_single_quoted_invented_quote_is_dropped():
    ex, _ = extractor(
        _claims(
            'PETROV sent REYES a message "meet me at the garage',
            "PETROV sent REYES a message reading 'meet me at the garage'.",
            "PETROV's message to REYES came from the Item 1 phone.",
        )
    )
    kept = [c.text for c in ex.extract([NAMED])]
    assert kept == ["PETROV's message to REYES came from the Item 1 phone."]
    assert [d.reason for d in ex.drops] == ["quote not verbatim in paragraph"] * 2


# ---------------------------------------------------------------- Grok review of #305, round 2


def test_an_underscore_account_the_paragraph_never_wrote_is_dropped():
    """Without an "@", an invented account ("northstar_ops", "dave_92") passed the name check
    while the Accept all guard counted it as the claim's own anchor (Grok round 2 on #305)."""
    from core.claims import guard

    invented = "PETROV sent REYES a message from Item 1 on March 5 using northstar_ops."
    assert guard.names_no_record(invented, ClaimType.COMMUNICATION) is False  # an anchor
    ex, _ = extractor(_claims(invented, "PETROV sent REYES a message using the account dave_92."))
    assert ex.extract([NAMED]) == []
    assert [d.reason for d in ex.drops] == [
        "name not in paragraph: ['northstar_ops']",
        "name not in paragraph: ['dave_92']",
    ]


def test_an_underscore_account_the_paragraph_wrote_is_kept():
    para = NAMED.model_copy(
        update={
            "id": "para:gd1:9",
            "text": "9. On March 5, 2026, PETROV sent REYES a message as northstar_ops.",
        }
    )
    kept = "PETROV sent REYES a message as northstar_ops."
    ex, _ = extractor(_claims(kept))
    assert [c.text for c in ex.extract([para])] == [kept]
    assert ex.drops == []


def test_names_in_any_script_and_inner_capitals_are_checked():
    """A name that does not open with an ASCII capital ("Émile", "Иван") or has an inner
    capital ("iMessage") was never checked (Grok round 2 on #305)."""
    for text, name in (
        ("Émile sent REYES a message from Item 1.", "Émile"),
        ("Иван sent REYES a message from Item 1.", "Иван"),
        ("PETROV sent REYES a message from Item 1 on iMessage.", "iMessage"),
        ("Émile sent REYES a message at 9:05 p.m.", "Émile"),
    ):
        assert names_not_in(text, NAMED.text) == [name]


def test_names_written_in_the_paragraph_in_the_same_script_are_kept():
    para = NAMED.model_copy(
        update={
            "id": "para:gd1:10",
            "text": "10. On March 5, 2026, Émile sent Иван a message on iMessage"
            " from ＰＥＴＲＯＶ's phone.",
        }
    )
    kept = [
        "Émile sent Иван a message on iMessage.",
        "ÉMILE sent ИВАН a message from PETROV's phone.",  # case-folded; NFKC on both sides
    ]
    ex, _ = extractor(_claims(*kept, span="sent"))
    assert [c.text for c in ex.extract([para])] == kept
    assert ex.drops == []


# ---------------------------------------------------------------- Claude duet review of #305


def test_a_quote_that_is_only_part_of_a_word_is_dropped():
    """A quote matched inside a longer word: "no" from "not now" reverses the meaning, and
    "ok" from "okay" (Claude duet review on 05de8a4). Whole words of a longer quote are kept."""
    para = NAMED.model_copy(
        update={
            "id": "para:gd1:11",
            "text": '11. PETROV wrote "not now" and "okay" to REYES, then "u got the stuff?"',
        }
    )
    kept = 'PETROV wrote "u got the" to REYES.'
    ex, _ = extractor(
        _claims(
            'PETROV wrote "no" to REYES.',
            'PETROV wrote "ok" to REYES.',
            'PETROV wrote "kay" to REYES.',
            kept,
            span="PETROV wrote",
        )
    )
    assert [c.text for c in ex.extract([para])] == [kept]
    assert [d.reason for d in ex.drops] == ["quote not verbatim in paragraph"] * 3


def test_a_quote_cut_from_a_contraction_is_dropped_and_contractions_are_checked():
    """Claude duet review on 2fcb36a: "I can" from "I can’t" passed the whole-word check (an
    apostrophe counted as a word edge), and a single-quoted span holding a contraction was
    never checked. Both are dropped; faithful quotes with contractions are kept."""
    para = NAMED.model_copy(
        update={
            "id": "para:gd1:12",
            "text": "12. PETROV wrote \"I can’t get it tonight\" and 'I don’t have it now'"
            " to REYES.",
        }
    )
    kept = [
        'PETROV wrote "I can’t get it" to REYES.',
        "PETROV wrote 'I don’t have it now' to REYES.",
        "PETROV wrote 'I don't have it' to REYES.",  # apostrophe style aside
    ]
    ex, _ = extractor(
        _claims(
            'PETROV wrote "I can" to REYES.',
            'PETROV wrote "t get it" to REYES.',
            "PETROV wrote 'I don’t get it' to REYES.",
            *kept,
            span="PETROV wrote",
        )
    )
    assert [c.text for c in ex.extract([para])] == kept
    assert [d.reason for d in ex.drops] == ["quote not verbatim in paragraph"] * 3


# ---------------------------------------------------------------- Claude duet review of 1c36772

EDGES = NAMED.model_copy(
    update={
        "id": "para:gd1:13",
        "text": '13. At 9:14 p.m. PETROV sent REYES a message from Phone B reading "the price is '
        "non-negotiable, no-show means no deal, I can’t, well—known, 2023–24, and/or v2.1, "
        'my_bad ok...yes, meet at the dock at 5:30, bring 1,000 and the 2.5 grams".',
    }
)


@pytest.mark.parametrize(
    "quote",
    [
        "negotiable",  # hyphen
        "the price is non",
        "show means no deal",
        "I can",  # apostrophe
        "t",
        "known",  # em dash
        "well",
        "24",  # en dash
        "or",  # slash
        "or v2.1",
        "v2",  # period between alphanumerics
        "1",
        "my",  # underscore
        "bad",
        "ok",  # an ellipsis with no space: one token
        "yes",
        "meet at the dock at 5",  # clock time, number, decimal (duet review on 18971f5)
        "bring 1",
        "the 2.",
        "30, bring",
    ],
)
def test_a_quote_joined_to_a_longer_word_on_either_side_is_dropped(quote):
    """Token boundaries, not an edge list (Claude duet reviews on 1c36772 and 18971f5): the
    paragraph is cut into tokens at white space only, and a quote must start and end at a
    token's edges, so it is never cut from a word, time, number or contraction."""
    ex, _ = extractor(_claims(f'PETROV sent REYES a message reading "{quote}" at 9:14 p.m.'))
    assert ex.extract([EDGES]) == []
    assert [d.reason for d in ex.drops] == ["quote not verbatim in paragraph"]


@pytest.mark.parametrize(
    "quote",
    [
        "non-negotiable",
        "no-show means no deal",
        "I can’t",
        "well—known",
        "2023–24",
        "and/or v2.1",
        "my_bad",
        "ok...yes",
        "the price is non-negotiable",
        "meet at the dock at 5:30",
        "bring 1,000",
        "meet at the dock at 5:30, bring 1,000",
        "the 2.5 grams",
    ],
)
def test_a_quote_of_whole_words_is_kept(quote):
    claim = f'PETROV sent REYES a message reading "{quote}" at 9:14 p.m.'
    ex, _ = extractor(_claims(claim))
    assert [c.text for c in ex.extract([EDGES])] == [claim]
    assert ex.drops == []


def test_a_wrong_phone_letter_or_item_number_is_dropped():
    """A one-letter label was never checked ("Phone C" against "Phone B"), and a label's
    number is checked with its label (Claude duet review on 1c36772)."""
    para = NAMED.model_copy(
        update={
            "id": "para:gd1:14",
            "text": "14. At 9:14 p.m. PETROV sent REYES a message from Phone B and Item 1.",
        }
    )
    kept = [
        "PETROV sent REYES a message from Phone B at 9:14 p.m.",
        "PETROV sent REYES a message from Item 1 at 9:14 p.m.",
    ]
    ex, _ = extractor(
        _claims(
            "PETROV sent REYES a message from Phone C at 9:14 p.m.",
            "PETROV sent REYES a message from Item 2 at 9:14 p.m.",
            *kept,
        )
    )
    assert [c.text for c in ex.extract([para])] == kept
    assert [d.reason for d in ex.drops] == [
        "name not in paragraph: ['Phone C']",
        "name not in paragraph: ['Item 2']",
    ]


# ---------------------------------------------------------------- the re-test of 2026-12-24


@pytest.mark.parametrize(
    "text",
    [
        "According to the report, PETROV sent REYES a message.",
        "Among the messages, PETROV sent REYES one from the Item 1 phone.",
        "Despite that, PETROV sent REYES a message.",
        "Throughout March, PETROV sent REYES a message.",
    ],
)
def test_a_common_word_opening_a_claim_is_not_a_name(text):
    """The re-test dropped "According to ..." and "Among the ..." as invented names."""
    assert names_not_in(text, NAMED.text) == []


def test_record_words_match_in_singular_and_plural_but_names_never_do():
    one = "PETROV sent REYES an iMessage and an SMS."
    many = "PETROV sent REYES two iMessages and several SMSes."
    assert names_not_in("PETROV sent REYES iMessages.", one) == []
    assert names_not_in("PETROV sent REYES an iMessage and an SMS.", many) == []
    assert names_not_in("PETROV sent REYES Texts.", "PETROV sent REYES a text.") == []
    assert names_not_in("PETROV called William.", "PETROV called Williams.") == ["William"]
    assert names_not_in("PETROV called Williams.", "PETROV called William.") == ["Williams"]
    assert names_not_in("PETROV sent REYES an iMessage.", "PETROV sent REYES a text.") == [
        "iMessage"
    ]


def test_a_footnote_mark_after_a_name_does_not_hide_the_name():
    """NFKC turns "REYES²" into "REYES2", so REYES looked unwritten and @north_star was
    dropped as an invented account."""
    para = NAMED.model_copy(update={"text": "7. PETROV sent REYES² a message from @north_star¹."})
    kept = "PETROV sent REYES a message from @north_star."
    ex, _ = extractor(_claims(kept, span="PETROV sent"))
    assert [c.text for c in ex.extract([para])] == [kept]
    assert names_not_in(kept, para.text) == []


QUOTED = NAMED.model_copy(
    update={
        "text": '7. PETROV wrote as "lena.ost," then "not home rn" and "are you home?" and "ok..."'
        " and \"it's 1,000. bring it\" to REYES. He wrote 'pay me by friday,' too."
    }
)


@pytest.mark.parametrize(
    ("said", "stored"),
    [
        ('PETROV used "lena.ost."', 'PETROV used "lena.ost".'),
        ('PETROV wrote "not home rn," to REYES.', 'PETROV wrote "not home rn", to REYES.'),
        ('PETROV wrote "not home rn." to REYES.', 'PETROV wrote "not home rn" to REYES.'),
        ('PETROV wrote "not home rn.".', 'PETROV wrote "not home rn".'),
        ("PETROV wrote “not home rn.”", "PETROV wrote “not home rn”."),
        ("PETROV wrote 'pay me by friday.'", "PETROV wrote 'pay me by friday'."),
    ],
)
def test_a_closing_stop_or_comma_moves_outside_the_quote(said, stored):
    """The re-test dropped seven true claims a pass whose quote ended in the claim's own full
    stop where the paragraph has a comma, or none. The stored quote is the document's words."""
    ex, _ = extractor(_claims(said, span="PETROV wrote as"))
    assert [c.text for c in ex.extract([QUOTED])] == [stored]
    assert quotes_in(stored, QUOTED.text)


@pytest.mark.parametrize(
    "said",
    [
        'PETROV wrote "are you home."',  # the document asked
        'PETROV wrote "not home rn?"',  # and here it did not
        'PETROV wrote "not home rn!"',
        'PETROV wrote "ok,"',  # the document trails off
        'PETROV wrote "not home, rn."',  # a mark inside the quote
        'PETROV wrote "not at home."',
        'PETROV wrote "it\'s 1."',  # cut from 1,000
        'PETROV wrote "not home rn.."',
        'PETROV wrote "not home."',  # the document's quote goes on
        'PETROV wrote "are you."',
        'PETROV wrote "not."',
        "PETROV wrote 'pay me by.'",
        'PETROV wrote "it\'s 1,000,"',  # and past a mark of its own
    ],
)
def test_any_other_mismatch_in_a_quote_still_drops_the_claim(said):
    ex, _ = extractor(_claims(said, span="PETROV wrote as"))
    assert ex.extract([QUOTED]) == []
    assert [d.reason for d in ex.drops] == ["quote not verbatim in paragraph"]
    assert settle_quote_ends(said, QUOTED.text) == said


@pytest.mark.parametrize(
    ("wrote", "cut"),
    [
        ('"I did not take it"', "I did."),
        ('"I did, not that it matters"', "I did."),
        # an inner quote's closing mark is not the outer quote's end
        ("\"she said 'I took it' but that was a lie\"", "she said 'I took it."),
        ('"she said ‘I took it’ but that was a lie"', "she said ‘I took it."),
        ("“she said ‘I took it,’ but that was a lie”", "she said ‘I took it."),
        ("\"I said 'yes' never\"", "I said 'yes."),
        ('“she said "I took it," but that was a lie”', 'she said "I took it.'),
        # an apostrophe that could be a closing mark
        ("'the boys' car is gone'", "the boys."),
        ("'bout doin' it never", "bout doin."),
        # the end of a quotation, not the whole of it
        ('"never said I took it"', "I took it."),
        # marks that do not pair up
        ('"I took "it," never" he said', "I took."),
        # the affidavit's own words, no quotation
        ("that I did, not me", "I did."),
    ],
)
def test_a_quote_cut_short_never_loses_the_documents_not(wrote, cut):
    para = NAMED.model_copy(update={"text": f"7. PETROV wrote {wrote} to REYES."})
    said = f'PETROV wrote "{cut}"'
    assert settle_quote_ends(said, para.text) == said
    ex, _ = extractor(_claims(said, span="PETROV wrote"))
    assert ex.extract([para]) == []
    assert [d.reason for d in ex.drops] == ["quote not verbatim in paragraph"]


MARKS = "\"“”'‘’«».,;"


def _bare(words: str) -> str:
    return "".join(ch for ch in words if ch not in MARKS)


def test_no_part_of_a_quotation_is_ever_settled():
    """Whatever marks a message holds, only the whole of a quotation has its closing full stop
    moved: cuts of 4,000 made messages with nested, unbalanced and apostrophe marks."""
    rng = random.Random(379)  # noqa: S311
    words = (
        "I did not take it never said yes boys' doin' don't 'em 'bout ok, no. well; Ivan".split()
    )
    pairs = [('"', '"'), ("“", "”"), ("'", "'"), ("‘", "’"), ("«", "»")]
    settled = 0
    for _ in range(4_000):
        said = [rng.choice(words) for _ in range(rng.randint(3, 8))]
        quoted, spans = [], []
        for _ in range(rng.randint(0, 2)):  # an inner quotation, some of them left open
            opened, closed = rng.choice(pairs)
            i = rng.randrange(len(said))
            j = rng.randrange(i, len(said))
            if any(i <= y and x <= j and not (i < x and y < j) for x, y in spans):
                continue  # two that cross read as two others
            spans.append((i, j))
            said[i] = opened + said[i]
            said[j] += rng.choice(["", ","]) + rng.choice([closed, closed, ""])
            quoted.append(" ".join(said[i : j + 1]))
        if not spans and rng.random() < 0.3:
            said[rng.randrange(len(said))] = '5"'  # inches
        opened, closed = rng.choice(pairs[:2])
        end = rng.choice(["", ",", "."])
        para = f"7. PETROV wrote {opened}{' '.join(said)}{end}{closed} to REYES."
        quoted = {_bare(q) for q in [*quoted, " ".join(said)]}
        for _ in range(10):
            i = rng.randrange(len(said))
            j = rng.randrange(i, len(said))
            cut = " ".join(said[i : j + 1]).strip(MARKS)
            if set(cut) & set('"“”'):
                continue  # the claim would hold two quotations, each judged on its own
            claim = f'PETROV wrote "{cut}."'
            if settle_quote_ends(claim, para) != claim:
                settled += 1
                assert _bare(cut) in quoted, (para, claim)
    assert settled > 300  # whole messages still are


def test_a_raised_footnote_mark_after_a_quotation_does_not_hide_its_end():
    said = 'PETROV wrote "not home rn."'
    para = '7. PETROV wrote, "not home rn,"³ and then "ok"¹².'
    assert settle_quote_ends(said, para) == 'PETROV wrote "not home rn".'


def test_a_quote_the_document_ends_the_same_way_is_left_alone():
    said = 'PETROV wrote as "lena.ost," to REYES.'
    assert settle_quote_ends(said, QUOTED.text) == said
