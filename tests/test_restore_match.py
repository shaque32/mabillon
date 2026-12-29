"""Context Restore matching: folding, cores, search and verification. All text is invented."""

from __future__ import annotations

import random
import string
import unicodedata

import pytest

from core.contracts import MatchMethod, SourceRef
from core.restore.fold import differences, fold, folded_text, has_cyrillic
from core.restore.match import (
    MAX_MATCHES,
    Body,
    Found,
    Index,
    _cuts_number,
    _find_in_order,
    cores,
    find,
    omitted,
    segments,
    verify,
)


def _index(*texts: str) -> Index:
    return Index(Body(f"msg:s:{i}", "s", f"Chats!{i}", t) for i, t in enumerate(texts, start=1))


def _found(excerpt: str, *texts: str) -> list[tuple[str, MatchMethod, list[str]]]:
    idx = _index(*texts)
    out = find(excerpt, idx)
    return [
        (f.record_id, f.method, [idx.body_text(f.record_id)[a:b] for a, b in f.spans])
        for f in out.found
    ]


# ---------------------------------------------------------------- folding


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("The Package", "the package"),
        ("the   package\nwill be", "the package will be"),
        ("it’s “done”", 'it\'s "done"'),
        ("a — b", "a - b"),
        ("wait…", "wait..."),
        ("zero​width", "zerowidth"),
        ("ещё", "еще"),
        ("ёж", "ёж"),  # combining diaeresis folds with its base letter
        ("ﬁne", "fine"),  # NFKC ligature
    ],
)
def test_tolerant_fold_equates(a: str, b: str) -> None:
    assert fold(a).text == fold(b).text


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("its done", "it's done"),  # punctuation still has to agree
        ("need 2 more", "need two more"),
        ("move it tonight", "move it tomorrow"),
        ("й", "и"),  # a breve is a different letter, not a mark to drop
    ],
)
def test_tolerant_fold_keeps_differences(a: str, b: str) -> None:
    assert fold(a).text != fold(b).text


@pytest.mark.parametrize(
    ("cyr", "lat"),
    [
        ("Привет, Саша", "privet, sasha"),
        ("Мария", "Maria"),
        ("Мария", "Mariya"),
        ("Фёдор", "Fyodor"),
        ("Дмитрий", "Dmitry"),
        ("Катя", "Katya"),
        ("Михаил", "Mikhail"),
        ("Михаил", "Mihail"),
    ],
)
def test_transliteration_fold_equates(cyr: str, lat: str) -> None:
    assert fold(cyr, "transliteration").text == fold(lat, "transliteration").text


def test_fold_maps_back_to_original_spans() -> None:
    text = "  Hello,\n\n  “World”  "
    f = fold(text)
    assert f.text == 'hello, "world"'
    a, b = f.span(0, len(f.text))
    assert text[a:b] == "Hello,\n\n  “World”"
    i = f.text.index("world")
    a, b = f.span(i, i + 5)
    assert text[a:b] == "World"


def test_transliteration_spans_map_back() -> None:
    text = "ну, Михаил приедет"
    f = fold(text, "transliteration")
    i = f.text.index("mihail")
    a, b = f.span(i, i + len("mihail"))
    assert text[a:b] == "Михаил"


def test_differences_names_what_was_set_aside() -> None:
    assert differences("The  Package", "the package", "tolerant") == [
        "spacing or line breaks",
        "letter case",
    ]
    assert differences("it’s", "it's", "tolerant") == ["quote, apostrophe or dash style"]
    assert differences("same", "same", "tolerant") == []
    assert "Cyrillic and Latin spelling" in differences("privet", "привет", "transliteration")


# ---------------------------------------------------------------- cores


def test_cores_set_labels_quotes_and_closing_marks_aside() -> None:
    ex = '3/12/2026 4:15 PM PETROV: "need 2 more by friday."'
    got = [ex[a:b] for a, b in cores(ex)]
    assert got[0] == ex
    assert "need 2 more by friday." in got
    assert got[-1] == "need 2 more by friday"


def test_label_stripped_core_needs_two_words() -> None:
    ex = "[3/12/26 16:15] PETROV: ok"
    assert "ok" not in [ex[a:b] for a, b in cores(ex)]
    assert _found(ex, "ok", "ok sure") == []


# ---------------------------------------------------------------- search


def test_exact_match() -> None:
    got = _found("need 2 more by friday", "hello", "need 2 more by friday")
    assert got == [("msg:s:2", MatchMethod.EXACT, ["need 2 more by friday"])]


def test_exact_partial_quote_is_word_aligned() -> None:
    assert _found("package", "the packages are here") == []
    got = _found("its done", "bits done", "ok its done now")
    assert got == [("msg:s:2", MatchMethod.EXACT, ["its done"])]


def test_tolerant_match_maps_to_original_text() -> None:
    body = "The package   will be\nat Marc’s"
    got = _found("the package will be at marc's", body)
    assert got == [("msg:s:1", MatchMethod.TOLERANT, [body])]


def test_label_and_quotes_in_exhibit() -> None:
    got = _found('3/12/2026 8:11 PM @northstar: "The package will be at Marcs."',
                 "the package will be at marcs")  # fmt: skip
    assert got == [("msg:s:1", MatchMethod.TOLERANT, ["the package will be at marcs"])]


def test_transliteration_needs_cyrillic_on_one_side() -> None:
    got = _found("mama peredaet privet", "мама передаёт привет")
    assert got == [("msg:s:1", MatchMethod.TRANSLITERATION, ["мама передаёт привет"])]
    # Both sides Latin: the variant folds ("ia" as "ya") never make a match on their own.
    assert _found("Maria called", "Marya called") == []


def test_exact_beats_tolerant_and_stops_the_search() -> None:
    got = _found("its done", "its done", "Its Done")
    assert got == [("msg:s:1", MatchMethod.EXACT, ["its done"])]


def test_ellipsis_marks_omitted_words() -> None:
    body = "got the money from him, come get it"
    idx = _index(body)
    out = find("got the money … come get it", idx)
    (f,) = out.found
    assert [body[a:b] for a, b in f.spans] == ["got the money", "come get it"]
    assert omitted(body, f.spans) == [" from him, "]


def test_ellipsis_pieces_must_be_in_order_in_one_message() -> None:
    assert _found("come get it ... got the money", "got the money, come get it") == []
    assert _found("got the money ... come get it", "got the money", "come get it") == []


def test_not_found() -> None:
    idx = _index("hello there", "see you at 8")
    out = find("we never talked about this", idx)
    assert out.found == [] and out.total == 0 and out.core is None


def test_every_match_is_listed_up_to_the_cap() -> None:
    texts = ["ok"] * (MAX_MATCHES + 5)
    idx = _index(*texts)
    out = find("ok", idx)
    assert out.total == MAX_MATCHES + 5
    assert len(out.found) == MAX_MATCHES


# ---------------------------------------------------------------- verification


def _f(method: MatchMethod, spans, excerpt_spans) -> Found:  # noqa: ANN001
    return Found("msg:s:1", SourceRef(source_id="s", locator="x"), method, spans, excerpt_spans)


def test_verify_rejects_tampered_matches() -> None:
    body = "the package will be at marcs"
    ex = "package will be"
    good = _f(MatchMethod.EXACT, ((4, 19),), ((0, 15),))
    assert verify(ex, body, good)
    assert not verify(ex, body, _f(MatchMethod.EXACT, ((5, 20),), ((0, 15),)))  # shifted
    assert not verify(ex, body, _f(MatchMethod.EXACT, ((5, 19),), ((1, 15),)))  # mid-word
    assert not verify(ex, body, _f(MatchMethod.EXACT, ((4, 19), (0, 3)), ((0, 7), (8, 15))))
    assert not verify(ex, body, _f(MatchMethod.EXACT, ((4, 99),), ((0, 15),)))  # out of range
    assert not verify("PACKAGE WILL BE", body, _f(MatchMethod.EXACT, ((4, 19),), ((0, 15),)))
    assert verify("PACKAGE WILL BE", body, _f(MatchMethod.TOLERANT, ((4, 19),), ((0, 15),)))
    # transliteration with no Cyrillic on either side is not a transliteration
    assert not verify("Maria", "Marya", _f(MatchMethod.TRANSLITERATION, ((0, 5),), ((0, 5),)))


def test_random_excerpts_of_real_bodies_are_found_and_verified() -> None:
    rng = random.Random(7)  # noqa: S311 - a seeded test sample
    bodies = [
        "Привет! Как дела? Завтра в 8 у гаража",
        "dont text me about it, use telegram",
        "the package will be at marcs",
        "ok see you  at 8\nbring the stuff",
        "мама передаёт привет",
    ]
    idx = _index(*bodies)
    for _ in range(200):
        n = rng.randrange(len(bodies))
        words = bodies[n].split()
        i = rng.randrange(len(words))
        j = rng.randrange(i + 1, len(words) + 1)
        excerpt = " ".join(words[i:j])
        if rng.random() < 0.5:
            excerpt = excerpt.upper()
        out = find(excerpt, idx)
        assert out.found, excerpt
        for f in out.found:
            assert verify(excerpt, bodies[int(f.record_id.rsplit(":", 1)[1]) - 1], f)
        assert f"msg:s:{n + 1}" in {f.record_id for f in out.found} or not any(
            ch.isalnum() for ch in excerpt
        )


def test_has_cyrillic() -> None:
    assert has_cyrillic("ок") and not has_cyrillic("ok")


# ---------------------------------------------------------------- the fast fold

# Everything the fold treats specially: Cyrillic, Greek with its two sigmas, combining marks (also
# after a zero-width character), full-width letters, "ß" and other letters that casefold to two,
# ligatures, emoji with skin tones and joiners, zero-width characters, quotes and dashes, odd
# spaces, a compatibility character that holds a space, Hangul jamo, and the spelling variants.
_PIECES = [
    *"abkhjouixy'. ,!?-3",
    *"АБёЁщьъїюя",
    *"ΣσςΆάΐ",
    *"\u0301\u0308\u0306\u20e3\u0345",
    *"ＡｂＺ１　",
    *"ßẞŉǰﬁﬆİı",
    *"😀👍🏽\u200d\ufe0f❤",
    *"\u200b\u200c\u2060\ufeff\u00ad",
    *"‘’“”«»–—−`´¨…",
    *" \t\n\r\u00a0\u2028\u2003\x1c\x85",
    *"\u1100\u1161\u11a8가½™㎏\ufdfa\ud800",
    *["kh", "KH", "iy", "ия", "yo", "ja", "x'", "  ", "gym", "привет", "Move it "],
]


def _random_text(rng: random.Random, most: int = 14) -> str:
    return "".join(rng.choice(_PIECES) for _ in range(rng.randint(0, most)))


@pytest.mark.parametrize("level", ["tolerant", "transliteration"])
def test_the_fast_fold_gives_the_folds_text(level) -> None:
    rng = random.Random(20261224)  # noqa: S311
    texts = [_random_text(rng) for _ in range(20_000)]
    ascii_ = [*string.printable, *"kkhhjjiiyyoouaxx''  "]  # the index has a shortcut for ASCII
    texts += ["".join(rng.choices(ascii_, k=rng.randint(0, 14))) for _ in range(10_000)]
    for text, in_index in zip(texts, _index(*texts).folded(level), strict=True):
        assert folded_text(text, level) == in_index == fold(text, level).text, ascii(text)


@pytest.mark.parametrize("level", ["tolerant", "transliteration"])
def test_the_fast_fold_agrees_on_every_character(level) -> None:
    """Every character of the basic plane, and the emoji block, between two letters."""
    codes = [*range(0x10000), *range(0x1F000, 0x20000)]
    for i in range(0, len(codes), 64):
        text = "k".join(chr(c) for c in codes[i : i + 64] if not unicodedata.combining(chr(c)))
        assert folded_text(text, level) == fold(text, level).text, hex(codes[i])


def _slow_search(index: Index, excerpt: str, method: MatchMethod, segs) -> list[Found]:
    """The search as it was before the fast fold: every body folded with its map."""
    level = "tolerant" if method is MatchMethod.TOLERANT else "transliteration"
    cyrillic = any(has_cyrillic(excerpt[a:b]) for a, b in segs)
    needles = [fold(excerpt[a:b], level).text for a, b in segs]
    out = []
    for body in index.bodies if all(needles) else ():
        f = fold(body.text, level)
        if level == "transliteration" and not (cyrillic or has_cyrillic(body.text)):
            continue
        if spans := _find_in_order(
            needles, f.text, False, lambda i, j, f=f, b=body: _cuts_number(b.text, *f.span(i, j))
        ):
            mapped = tuple(f.span(i, j) for i, j in spans)
            out.append(Found(body.record_id, body.ref, method, mapped, tuple(segs)))
    return out


def test_the_index_finds_what_folding_every_message_finds() -> None:
    """Same matches, same spans, on random messages and on excerpts cut from them and retyped."""
    rng = random.Random(7)  # noqa: S311
    found = 0
    for _ in range(150):
        bodies = [_random_text(rng, 30) for _ in range(12)]
        index = _index(*bodies)
        for _ in range(8):
            body = rng.choice(bodies)
            a = rng.randint(0, len(body))
            cut = body[a : a + rng.randint(1, 12)]
            excerpt = rng.choice(
                [cut, cut.upper(), cut.swapcase(), " ".join(cut.split()), fold(cut).text]
            )
            segs = segments(excerpt, 0, len(excerpt))
            if not segs:
                continue
            for method in (MatchMethod.TOLERANT, MatchMethod.TRANSLITERATION):
                got = index.search(excerpt, method, segs)
                assert got == _slow_search(index, excerpt, method, segs), ascii((excerpt, bodies))
                found += len(got)
    assert found > 500  # the comparison is not one of empty lists
