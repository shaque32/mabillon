"""The app's design system ("Case file") holds: every rule in ui/theme.py and ui/css/ draws from
the tokens.

One spacing scale, one type scale, one radius scale, one shadow and nineteen colors, and no
gradients (TOKENS_CSS in ui/theme.py). This test reads the stylesheet the app puts on every page
and fails on any value from outside those tokens, so a new off-scale margin, a nineteenth color,
a hand-written shadow or an odd corner cannot land quietly. It also holds the colors to their
jobs: every text color passes WCAG AA on every fill text can sit on (the canvas, the white
surface, the quiet fills, the washes and the highlighter), a fill is only ever one of those or a
solid that carries white text, and the support green reaches only the marks it was signed off
for, never a model's label or the AI reviewer's acceptance. It checks the CSS text and the icon
set only: no case, no model, no server.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from ui.css import PAGE_CSS
from ui.icons import ICONS, icon
from ui.theme import FONT_CSS, MARK, THEME_CSS, TOKENS_CSS

ROOT = Path(__file__).resolve().parents[1]

COLORS = {
    "--ink": "#1B1916",
    "--muted": "#55514A",
    "--paper": "#FAF9F7",
    "--surface": "#FFFFFF",
    "--well": "#F3F1ED",
    "--sunk": "#EEEBE6",
    "--neutral": "#B4AEA3",
    "--line": "#E8E4DD",
    "--line-strong": "#D6D1C8",
    "--accent": "#3336A6",
    "--accent-press": "#282B8C",
    "--accent-wash": "#EEEFFB",
    "--accent-line": "#BFC3EE",
    "--support": "#1C7249",
    "--support-wash": "#E4F2E9",
    "--signal": "#B43C28",
    "--signal-wash": "#FBE9E4",
    "--signal-line": "#F0C4BA",
    "--quote": "#f3e3a6",
}
# Colors that carry text, and the fills text sits on. Every pair must pass WCAG AA for body text.
TEXT_COLORS = ("--ink", "--muted", "--accent", "--support", "--signal")
FILLS = (
    "--paper",
    "--surface",
    "--well",
    "--sunk",
    "--accent-wash",
    "--support-wash",
    "--signal-wash",
    "--quote",
)
# The solid fills: a main button, the phone's own message, the toast, a status mark. Text on one
# is the white surface color, and that pair passes AA too.
SOLIDS = ("--ink", "--muted", "--accent", "--accent-press", "--support", "--signal")
LIGHT_TEXT = "--surface"
# A mark's fill: the warm mid grey of a mark that means "neither way" (an Unproven claim's
# segment in a verdict bar). It is not a fill text may sit on and it is never text: it fails AA
# against every text color but the ink, so it is held to the marks named here, where the rule
# sets no text color and the element holds no words. The mark's own edge may match its fill.
MARK_FILLS = ("--neutral",)
NEUTRAL_MARKS = re.compile(r"\.pg-claims \.vbar \.s-unp$")
# The other colors are edges (--line, --line-strong, --accent-line, --signal-line): a border or
# an underline, never a fill and never text.
EDGES = ("--line", "--line-strong", "--accent-line", "--signal-line")
AA = 4.5
# The only elements the support green may color, matched at the END of a selector (its
# ::before or ::after set aside), so the hook is the element the rule colors: a condition on an
# ancestor or inside :has() can narrow a rule but never make another element green.
# - a Supported verdict that has earned it (v-earned, which only _vcls in ui/pages.py writes: an
#   expert, counsel or the code checks stand behind the verdict and nothing changed after the run)
# - the Supported group's count tile (t-sup, its name mark and its number) and heading mark (#sup)
# - "Records found" on an assumption the records cover, at a named tier, that nothing stands
#   against (li.ok.unopposed .said)
# - the Timeline's code-compared matches, inside the Timeline list (.tl) only, so a chip another
#   page writes takes no green: the Matches chip (chip.ok) and, only inside a row with that
#   chip, a record inside the stated time or within the examiner's own tolerance of it (d-ok;
#   core/report/timeline.py writes d-ok on the records around a moment no record is tied to as
#   well, and those stay ink)
# A new use is a decision about what may look supported: add it here on purpose.
SUPPORT_HOOKS = re.compile(
    r"(?:\.v-earned"
    r"|\.t-sup(?: \.name| \.n| \.m)?"
    r"|#sup \.ghead h2"
    r"|li\.ok\.unopposed\[data-tier=[a-z_]+\] (?:> )?\.said"
    r"|\.tl \.chip\.ok"
    r"|\.tl > li:has\(\.chip\.ok\) \.d-ok)$"
)
PSEUDO_ELEMENT = re.compile(r"::(before|after)$")
# Marks that must never take it: support resting on the AI reviewer, support that still waits on
# the expert, unproven, not tested, and a model's own stance label or AI-reviewed tier.
NEVER_SUPPORT = re.compile(r"v-supai|v-await|v-unp|v-nt|b-ai|b-open|ai_reviewed|inferred")
# The green is opt-in everywhere it stands for a verdict. A verdict class alone (v-sup,
# v-supchk, v-supcou) never carries it: the rule must hang on v-earned.
VERDICT = re.compile(r"\.v-sup(chk|cou)?(?![a-z])")
# The Supported count and heading stand for a whole group, which can hold a claim whose support
# rests on the AI reviewer or is not current. Their green rules must hang on a class that
# ui/pages.py (_support_mark) sets only when every supported claim earned it, so a page that
# sets none stays ink.
AGGREGATE = re.compile(r"\.t-sup(?![a-z])|#sup(?![a-z])")
EARNED = (".sup-earned", ".sup-confirmed")
# The classes the green rules hang on. Each is written in one place, a single string in
# ui/pages.py (_vcls, _support_mark, _must_be_true), so no other page or report fragment can
# hand an element the green.
OPT_IN = ("v-earned", "sup-earned", "sup-confirmed", "unopposed")
# "Records found" is green only at these tiers: the records, counsel's review, an expert.
GREEN_TIERS = {"observed", "derived", "counsel_reviewed", "confirmed"}
SPACING = {f"--s{i + 1}": f"{px}px" for i, px in enumerate((4, 8, 12, 16, 24, 32, 48, 64))}
# size and line height, in pairs: 1 is the smallest text (13px), 2 the body (15px), 5 a page's
# title
TYPE = {
    "--t1": "13px",
    "--l1": "18px",
    "--t2": "15px",
    "--l2": "22px",
    "--t3": "17px",
    "--l3": "24px",
    "--t4": "22px",
    "--l4": "28px",
    "--t5": "32px",
    "--l5": "38px",
}
STEPS = "1-5"  # the type scale's steps, as a character class
RADII = {
    "--radius-s": "4px",
    "--radius": "8px",
    "--radius-bubble": "18px",
    "--radius-pill": "999px",
}
SHADOWS = ("--shadow",)
LAYOUT = {"--control": "36px", "--dot": "8px", "--top": "52px", "--measure": "68ch"}
OTHER = ("--sans", "--mono", "--serif", "--ease")

_SPACE_PROP = re.compile(
    r"^(margin|padding)(-(top|right|bottom|left|inline|block)(-(start|end))?)?$"
    r"|^(gap|row-gap|column-gap|inset|top|right|bottom|left)$"
)
# 0, auto, a percentage, a step of the scale (or its negative), or the top bar's height plus a
# step, which is the one layout offset (what sticks under the bar starts below it).
_SPACE_VALUE = re.compile(
    r"^(0|auto|inherit|-?\d+(\.\d+)?%|var\(--s[1-8]\)|calc\(-1 \* var\(--s[1-8]\)\)"
    r"|calc\(var\(--top\) \+ var\(--s[1-8]\)\))$"
)
# three weights; the serif has one cut, so serif text is always 400
_FONT = re.compile(
    rf"^(inherit|(400|500|600) var\(--t[{STEPS}]\)/var\(--l[{STEPS}]\) var\(--(sans|mono)\)"
    rf"|400 var\(--t[{STEPS}]\)/var\(--l[{STEPS}]\) var\(--serif\))$"
)
_SHADOW_VALUE = re.compile(r"^var\(--shadow\)$")
_RADIUS_VALUE = re.compile(r"^(0|50%|var\(--radius(-s|-bubble|-pill)?\))$")
_COLOR_LITERAL = re.compile(
    r"#[0-9a-fA-F]{3,8}\b|\b(rgba?|hsla?|hwb|lab|lch|oklab|oklch|color-mix|color)\("
)
_COLOR_PROP = re.compile(r"color|background|border|outline|fill|stroke")
_NAMED = re.compile(
    r"\b(white|black|red|green|blue|gray|grey|silver|yellow|orange|purple|brown|pink|maroon"
    r"|navy|teal|olive|lime|aqua|fuchsia)\b"
)


def _rules(css: str) -> list[tuple[str, list[tuple[str, str]]]]:
    """Each rule as (selector, its `property: value` pairs), comments removed. A rule inside an
    @media block is listed like any other; the block itself has no declarations of its own."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out: list[tuple[str, list[tuple[str, str]]]] = []
    for selector, body in re.findall(r"([^{}]*)\{([^{}]*)\}", css):
        block: list[tuple[str, str]] = []
        for decl in body.split(";"):
            if ":" in decl:
                prop, value = decl.split(":", 1)
                block.append((prop.strip(), " ".join(value.split())))
        out.append((" ".join(selector.split()), block))
    return out


def _strings(path: Path) -> list[str]:
    """Every string a module holds outside its docstrings, the pieces of an f-string included.
    Comments are not strings."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docstrings.add(id(first.value))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]


def _blocks(css: str) -> list[list[tuple[str, str]]]:
    """Each rule's `property: value` pairs, one list per rule, comments removed."""
    return [block for _, block in _rules(css)]


def _declarations(css: str) -> list[tuple[str, str]]:
    """Every `property: value` pair in the stylesheet."""
    return [decl for block in _blocks(css) for decl in block]


def _parts(value: str) -> list[str]:
    """A value's space-separated parts, keeping each function call whole."""
    out: list[str] = []
    depth = 0
    cur = ""
    for ch in value:
        depth += ch == "("
        depth -= ch == ")"
        if ch == " " and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    return [*out, cur] if cur else out


def _tokens() -> dict[str, str]:
    css = re.sub(r"/\*.*?\*/", "", TOKENS_CSS, flags=re.S)
    return dict(re.findall(r"(--[a-z0-9-]+):\s*([^;]+);", css))


def _luminance(color: str) -> float:
    """WCAG relative luminance of a #rrggbb color."""
    channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    """WCAG contrast ratio of two token names."""
    hi, lo = sorted((_luminance(COLORS[a]), _luminance(COLORS[b])), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _token(value: str) -> str | None:
    """The color token a value is, when it is exactly one."""
    m = re.fullmatch(r"var\((--[a-z-]+)\)", value)
    return m.group(1) if m and m.group(1) in COLORS else None


def _app_css() -> str:
    assert TOKENS_CSS in THEME_CSS
    return (THEME_CSS + PAGE_CSS).replace(TOKENS_CSS, "")


def _app_blocks() -> list[list[tuple[str, str]]]:
    return _blocks(_app_css())


def _app_declarations() -> list[tuple[str, str]]:
    return _declarations(_app_css())


def test_the_token_block_is_the_agreed_scales_and_colors() -> None:
    tokens = _tokens()
    for name, value in {**COLORS, **SPACING, **TYPE, **RADII, **LAYOUT}.items():
        assert tokens.get(name) == value, name
    # the block holds these tokens and no other
    agreed = {*COLORS, *SPACING, *TYPE, *RADII, *LAYOUT, *SHADOWS, *OTHER}
    assert set(tokens) == agreed
    literals = set(re.findall(r"#[0-9a-fA-F]{3,8}\b", TOKENS_CSS))
    assert literals == set(COLORS.values())
    # a shadow is the one place a color is written out: the ink, thinned. Nothing else is.
    for name in SHADOWS:
        assert set(re.findall(r"rgba\(([^)]*)\)", tokens[name])) <= {
            f"27, 25, 22, {alpha}" for alpha in (".04", ".18")
        }, name
    plain = {name: value for name, value in tokens.items() if name not in SHADOWS}
    assert not any(_COLOR_LITERAL.search(v) for n, v in plain.items() if n not in COLORS)
    # the serif is the wordmark's alone, so no face stands in for its digits
    assert tokens["--serif"].startswith('"Instrument Serif"')
    assert "Serif Figures" not in FONT_CSS + TOKENS_CSS


def test_only_the_wordmark_is_set_in_the_serif() -> None:
    """A title holds dates and counts, and the serif's 1 reads as an l: titles, claim sentences
    and numbers are the sans, and the serif is left to the wordmark."""
    serif = [
        selector
        for selector, block in _rules(_app_css())
        if any("var(--serif)" in value for _prop, value in block)
    ]
    assert serif == [".brand span"]


def test_a_token_is_defined_once_in_the_token_block() -> None:
    """No rule outside the token block sets a custom property, so no page can quietly change
    what a token means. The one exception is the top bar's height on a narrow window, where
    the bar is two rows."""
    css = re.sub(r"/\*.*?\*/", "", _app_css(), flags=re.S)
    assert re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;}]+)", css) == [("--top", "80px")]
    assert "@media (max-width: 820px) {\n  :root { --top: 80px; }" in _app_css()


def test_no_color_outside_the_tokens() -> None:
    bad = [
        (prop, value)
        for prop, value in _app_declarations()
        if _COLOR_LITERAL.search(value) or (_COLOR_PROP.search(prop) and _NAMED.search(value))
    ]
    assert bad == []
    # the inline mark takes its two colors from CSS classes, not from fills of its own
    assert not _COLOR_LITERAL.search(MARK)


def test_text_passes_aa_on_every_fill_it_sits_on() -> None:
    """Every text color on every fill text can sit on: the canvas, the white surface, the two
    quiet fills, each wash and the highlighter. A page puts one rule's text on another rule's
    fill (a red count on a white card, a green match on a targeted Timeline row), so every pair
    is held, not only the ones a single rule sets. White text is held on every solid fill.
    Then every rule that sets a text color and a fill together."""
    pairs = {(text, fill) for text in TEXT_COLORS for fill in FILLS}
    pairs |= {(LIGHT_TEXT, fill) for fill in SOLIDS}
    for _, block in _rules(_app_css()):
        rule = dict(block)
        text = _token(rule.get("color", ""))
        fill = _token(rule.get("background", "")) or _token(rule.get("background-color", ""))
        if text and fill:
            pairs.add((text, fill))
    bad = {pair: round(_contrast(*pair), 2) for pair in sorted(pairs) if _contrast(*pair) < AA}
    assert bad == {}


def test_a_fill_is_a_checked_fill_and_text_is_a_text_color() -> None:
    """The contrast test above holds only the colors it lists, so nothing else may be used as
    one: a background is a fill or a solid, text is a text color (or the white on a solid),
    and the edge colors stay edges."""
    bad: list[tuple[str, str, str]] = []
    for selector, block in _rules(_app_css()):
        for prop, value in block:
            name = _token(value)
            if name is None:
                continue
            if prop in ("background", "background-color") and name not in (
                *FILLS,
                *SOLIDS,
                *MARK_FILLS,
            ):
                bad.append((selector, prop, value))
            if prop == "color" and name not in (*TEXT_COLORS, LIGHT_TEXT):
                bad.append((selector, prop, value))
    assert bad == []
    # white text only where the same rule, or the rule it is scoped under, sets a solid fill
    for selector, block in _rules(_app_css()):
        rule = dict(block)
        if _token(rule.get("color", "")) != LIGHT_TEXT:
            continue
        fill = _token(rule.get("background", "")) or _token(rule.get("background-color", ""))
        assert fill in SOLIDS or selector in LIGHT_ON_A_SOLID_ABOVE, selector


def test_the_neutral_mark_fill_is_only_ever_a_marks_fill() -> None:
    """--neutral colors nothing but the marks agreed for it: a fill (and that mark's own edge),
    in a rule that sets no text color, on an element that is never text. Anywhere else it
    would put text on a fill no contrast check covers, or become a second grey for text."""
    used: list[str] = []
    for selector, block in _rules(_app_css()):
        if not any("var(--neutral)" in value for _, value in block):
            continue
        rule = dict(block)
        for part in (p.strip() for p in selector.split(",")):
            assert NEUTRAL_MARKS.search(part), part
            used.append(part)
        for prop, value in block:
            if "var(--neutral)" in value:
                assert prop in ("background", "background-color", "border-color"), (selector, prop)
                assert value == "var(--neutral)", (selector, value)
        assert _token(rule.get("background", "")) == "--neutral", selector
        assert "color" not in rule and "content" not in rule, selector
    assert len(used) == 1  # the Claims list's verdict bar
    # it is kept out of every list a text check draws from
    assert not {*MARK_FILLS} & {*TEXT_COLORS, *FILLS, *SOLIDS, *EDGES, LIGHT_TEXT}
    # and it is a mid grey: plainly darker than the canvas, the surface and the quiet fills it
    # sits on, plainly lighter than any text
    for fill in ("--paper", "--surface", "--well", "--sunk"):
        assert _contrast("--neutral", fill) >= 1.7, fill
    assert _contrast("--muted", "--neutral") >= 3


# Rules that set white text without a fill of their own, each inside an element another rule
# fills solid: the "(no text)" note sits in the phone's own ink bubble.
LIGHT_ON_A_SOLID_ABOVE = {
    ".bub.out .body .muted": "--ink",
}


def test_support_green_reaches_only_what_earned_it() -> None:
    """Green says "for the claim as stated, and someone or the code checks stand behind it". A
    model's stance label, the AI reviewer's acceptance, support that waits on the expert,
    unproven and not tested never take it, so an unconfirmed item cannot look confirmed. Where
    green stands for a verdict it is opt-in: the rule hangs on a class the page writes only
    when the verdict earned it, so markup that says nothing stays ink."""
    rules = _rules(_app_css())
    bad: list[str] = []
    for selector, block in rules:
        if not any("--support" in value for _, value in block):
            continue
        for part in selector.split(","):
            subject = PSEUDO_ELEMENT.sub("", part.strip())
            if not SUPPORT_HOOKS.search(subject) or NEVER_SUPPORT.search(part):
                bad.append(part.strip())
            elif ":not(" in part:  # the checks below read class names, so none may be negated
                bad.append(f"negation in a green rule: {part.strip()}")
            elif AGGREGATE.search(part) and not any(cls in part for cls in EARNED):
                bad.append(f"aggregate without an earned class: {part.strip()}")
            elif VERDICT.search(part) and ".v-earned" not in part:
                bad.append(f"verdict green without v-earned: {part.strip()}")
            elif (
                "li.ok" in part and not set(re.findall(r"data-tier=([a-z_]+)", part)) <= GREEN_TIERS
            ):
                bad.append(f"records-found green at another tier: {part.strip()}")
    assert bad == []
    # the solid green marks, the expert-confirmed marks: a verdict's only on v-sup with v-earned,
    # a group's only on sup-confirmed
    for selector, block in rules:
        rule = dict(block)
        if "var(--support)" not in rule.get("background", "") + rule.get("background-color", ""):
            continue
        for part in selector.split(","):
            if AGGREGATE.search(part):
                assert ".sup-confirmed" in part and ".sup-earned" not in part, part
            else:
                assert ".v-sup.v-earned" in part, part
    # the AI-reviewed Supported mark keeps the base ring: no rule gives v-supai a color at all
    assert not any("v-supai" in s for s, _ in rules)
    # one string in ui/pages.py writes each class a green rule hangs on, whatever quotes the
    # markup around it uses; the stylesheets (ui/css, ui/theme.py) only read them
    written: dict[str, list[str]] = {name: [] for name in OPT_IN}
    for folder in ("ui", "core", "cli"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            if path.parent.name == "css" or path.name == "theme.py":
                continue
            for text in _strings(path):
                for name in OPT_IN:
                    if name in text:
                        written[name].append(path.relative_to(ROOT).as_posix())
    assert written == {name: ["ui/pages.py"] for name in OPT_IN}


def test_no_gradient_or_opacity_shade_and_shadows_are_tokens() -> None:
    """No gradient, no half-transparent layer, and the one shadow is the token, under what
    floats over the page (the menu, the toast): a card, a button and a tab have none."""
    bad = [
        (prop, value)
        for prop, value in _app_declarations()
        if "gradient" in value
        or (prop == "box-shadow" and not _SHADOW_VALUE.match(value))
        or (prop != "box-shadow" and ("shadow" in prop or "shadow" in value))
        or prop in ("filter", "backdrop-filter")
        or (prop == "opacity" and value not in ("0", "1"))
    ]
    assert bad == []
    used = {value for prop, value in _app_declarations() if prop == "box-shadow"}
    assert {f"var({name})" for name in SHADOWS} <= used  # no token is dead weight


REDUCED = "@media (prefers-reduced-motion: reduce)"
# Motion that explains a change, and nothing else: the toast leaving, and an item lighting up as
# you arrive at it (ui/theme.py). Folds, the menu's chevron and buttons move by transition, and
# the test below holds those too. A new animation is a design decision, not a styling detail.
KEYFRAMES = {"toast-out", "arrive"}


def _split_reduced(css: str) -> tuple[str, str]:
    """The stylesheet without its reduced-motion blocks, and those blocks' insides."""
    rest, inside = "", ""
    while REDUCED in css:
        head, css = css.split(REDUCED, 1)
        rest += head
        start = css.index("{") + 1
        depth, i = 1, start
        while depth:
            depth += {"{": 1, "}": -1}.get(css[i], 0)
            i += 1
        inside += css[start : i - 1]
        css = css[i:]
    return rest + css, inside


def test_every_motion_stops_under_reduced_motion() -> None:
    css = re.sub(r"/\*.*?\*/", "", _app_css(), flags=re.S)
    assert set(re.findall(r"@keyframes ([a-z-]+)", css)) == KEYFRAMES
    rest, reduced = _split_reduced(css)
    rest = re.sub(r"@keyframes [a-z-]+ \{.*?\}\s*\}", "", rest, flags=re.S)

    def parts(selector: str) -> set[str]:
        return {" ".join(p.split()) for p in selector.split(",")}

    still = {
        (part, prop)
        for selector, block in _rules(reduced)
        for prop, value in block
        if prop in ("animation", "transition") and value == "none"
        for part in parts(selector)
    }
    moving = {
        (part, prop)
        for selector, block in _rules(rest)
        for prop, value in block
        if prop in ("animation", "transition") and value != "none"
        for part in parts(selector)
    }
    assert moving and moving <= still, sorted(moving - still)


def test_spacing_comes_from_the_scale() -> None:
    bad = [
        (prop, value)
        for prop, value in _app_declarations()
        if _SPACE_PROP.match(prop) and not all(_SPACE_VALUE.match(p) for p in _parts(value))
    ]
    assert bad == []


def test_type_comes_from_the_scale() -> None:
    bad: list[tuple[str, str]] = []
    for prop, value in _app_declarations():
        if (
            (prop == "font-size" and not re.fullmatch(rf"var\(--t[{STEPS}]\)|inherit", value))
            or (prop == "line-height" and not re.fullmatch(rf"var\(--l[{STEPS}]\)|inherit", value))
            or (prop == "font-weight" and value not in ("400", "500", "600", "inherit"))
            or (prop == "font" and not _FONT.match(value))
            or (prop == "font-family")
        ):
            bad.append((prop, value))
    assert bad == []


def test_a_size_keeps_its_own_line_height() -> None:
    """The scale is five size and line-height pairs: a rule that sets both takes one step."""
    bad: list[tuple[str, str]] = []
    for block in _app_blocks():
        rule = dict(block)
        size = re.fullmatch(rf"var\(--t([{STEPS}])\)", rule.get("font-size", ""))
        line = re.fullmatch(rf"var\(--l([{STEPS}])\)", rule.get("line-height", ""))
        if size and line and size.group(1) != line.group(1):
            bad.append((rule["font-size"], rule["line-height"]))
        if bool(size) != bool(line) and "inherit" not in (
            rule.get("font-size"),
            rule.get("line-height"),
        ):
            bad.append((rule.get("font-size", ""), rule.get("line-height", "")))
        short = re.search(rf"var\(--t([{STEPS}])\)/var\(--l([{STEPS}])\)", rule.get("font", ""))
        if short and short.group(1) != short.group(2):
            bad.append(("font", rule["font"]))
    assert bad == []


def test_radii_come_from_the_scale() -> None:
    """A corner is a step of the radius scale (a mark, a control or a card, a bubble, a pill),
    square, or a circle."""
    bad = [
        (prop, value)
        for prop, value in _app_declarations()
        if prop.endswith("radius") and not all(_RADIUS_VALUE.match(p) for p in _parts(value))
    ]
    assert bad == []
    used = {
        p for prop, value in _app_declarations() if prop.endswith("radius") for p in _parts(value)
    }
    assert {f"var({name})" for name in RADII} <= used  # no step is dead weight


def test_icons_are_inline_drawings_that_take_the_text_color() -> None:
    """The page allows no image request, so an icon is an inline <svg> of strokes: no color of
    its own, no link out, nothing to fetch. It is decoration beside words, hidden from screen
    readers."""
    assert ICONS
    for name, drawing in ICONS.items():
        svg = icon(name)
        assert svg.startswith("<svg class='i' viewBox='0 0 24 24' aria-hidden='true'>"), name
        assert svg.endswith("</svg>") and drawing in svg, name
        assert re.fullmatch(r"(<(path|circle|rect) [^<>]*/>)+", drawing), name
        assert not re.search(r"href|url\(|style=|fill=|stroke=|<image|<use|<script", svg), name
        assert not _COLOR_LITERAL.search(svg), name
    icons_rule = dict(next(block for selector, block in _rules(_app_css()) if selector == "svg.i"))
    assert icons_rule["stroke"] == "currentColor" and icons_rule["fill"] == "none"


def test_page_markup_carries_no_inline_styles() -> None:
    """A style attribute would step around the tokens, so nothing under ui/ writes one.

    Two things stay outside this check, and both are outside the app's stylesheet too:
    ui/server.py's bare "unexpected error" page, which is served without any stylesheet, and
    the report's own fragments under core/report/ (the Gaps bars carry each bar's height as a
    style attribute, a value from the data and not a design choice)."""
    for path in sorted((ROOT / "ui").rglob("*.py")):
        if path.name == "server.py":
            continue
        text = path.read_text(encoding="utf-8")
        assert "style=" not in text, path.relative_to(ROOT).as_posix()


# each box that scrolls on its own, outside One claim, whose panels are links and fields: how the
# keyboard gets into it
SCROLLS = {
    ".navmore > .navmenu": "links",
    "table": "a window as narrow as a phone's only",
    ".k-tabs": "links",
    ".pg-exhibits .exb-form.stay": "fields",
    ".pg-help .hlp-file": "<pre class='hlp-file' tabindex='0'",
    ".pg-log .lg-long": "<div class='mono lg-long' tabindex='0'",
    ".pg-evidence .rc-who ul": "<ul class='rc-names' tabindex='0'",
    ".pl-recs": "<div class='pl-recs' tabindex='0'",
}


def test_a_box_that_scrolls_can_be_scrolled_with_the_keyboard() -> None:
    """Safari gives no focus to a box that only scrolls, so one with no link or field in it asks
    for it. A page draws such a box in one way only."""
    found = {
        selector
        for selector, block in _rules(_app_css())
        if any(p.startswith("overflow") and re.search("auto|scroll", v) for p, v in block)
        and not selector.startswith(".pg-claim ")
    }
    assert found == set(SCROLLS)
    ui = "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "ui").glob("*.py")))
    for selector, asks in SCROLLS.items():
        if asks.startswith("<"):
            name = re.search(r"class='([^']+)'", asks)
            assert name and ui.count(f"class='{name[1]}'") == ui.count(asks) > 0, selector
