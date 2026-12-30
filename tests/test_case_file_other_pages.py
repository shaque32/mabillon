"""The "Case file" look on every page but Claims, one claim and Set up (2026-12-20): cards,
status pills with a drawing, quiet metadata, and nothing a page said or did changed. Pages of
the open case run on the scripted demo; the pages the demo cannot reach (Settings with a
sign-in, the error pages, a case list with locked cases) are drawn from their functions with
made-up names."""

from __future__ import annotations

import re
from pathlib import Path

from account import license as lic
from core.db import connect
from tests.test_read_more import app, get, visible  # noqa: F401
from ui import account_page, cases_page, error_pages, pages, timeline_rows
from ui.css import PAGE_CSS, claims, setup
from ui.icons import icon
from ui.theme import THEME_CSS


def _page(**kw) -> pages.Page:  # noqa: ANN003
    return pages.Page("tok", kw.pop("expert", "Dana Whitfield"), **kw)


def _rule(css: str, selector: str) -> str:
    return css.split(selector + " {", 1)[1].split("}", 1)[0]


def test_the_icon_pill_and_the_chips_are_shared_and_only_an_earned_verdict_is_green():
    # the Claims list's pill with a drawing is the theme's now, for every page that shows one
    assert ".verdict:has(> svg.i)::before { content: none; }" in THEME_CSS
    assert "var(--support)" in _rule(THEME_CSS, ".verdict:has(> svg.i).v-earned")
    # no other icon-pill rule names the support green: a pill without v-earned stays ink
    green = re.findall(r"\.verdict:has\(> svg\.i\)[^{,]*\{[^}]*--support[^}]*\}", THEME_CSS)
    assert len(green) == 1 and ".v-earned" in green[0]
    # the copies the Claims list and Set up carried are gone: one rule, in the theme. A tag is
    # plain words, so the rule sets no fill and no edge, and a tag that only notes something
    # has no rule of its own.
    for own in (claims.CSS, setup.CSS):
        assert ".chip.todo {" not in own and ".chip.plain {" not in own
    assert THEME_CSS.count(".chip.todo {") == 1 and ".chip.plain {" not in THEME_CSS
    tags = _rule(THEME_CSS, ".badge, .chip, .tag")
    assert "background" not in tags and "border" not in tags
    assert _rule(THEME_CSS, ".chip.todo") == " color: var(--ink); "


def test_the_audits_progress_shows_each_finding_as_its_drawing_and_its_words(app):  # noqa: F811
    page = get(app, "/run").split("<div class='pg-run'>", 1)[1]
    assert "<h1>Audit progress</h1>" in page
    pill = r"<span class='verdict ([^']*)'>(<svg.*?</svg>)<span class='w'>([^<]*)</span>"
    statuses, claims_table = page.split("<table class='rn-table'>", 1)
    # every claim's finding in the list of all claims, and each finding once above it
    pills = re.findall(pill, claims_table)
    assert len(pills) == 23
    above = re.findall(pill, statuses)
    assert sorted(w for _, _, w in above) == sorted({w for _, _, w in pills})
    for cls, drawing, _ in pills + above:
        # the tick in a ring is only an expert-confirmed Supported that earned the green
        ticked = drawing == icon("check-ring")
        assert ticked == (cls.split() == ["v-sup", "v-earned"]), cls
    # the label is whole, not the Claims list's short form
    for part in (statuses, claims_table):
        assert "<span class='w'>Supported (expert-confirmed)</span>" in part


def test_a_timeline_status_keeps_the_reports_chip_and_gains_a_drawing(app):  # noqa: F811
    page = get(app, "/timeline")
    chips = re.findall(r"<span class='chip ([a-z]*)'>([^<]+)(<svg.*?</svg>)</span>", page)
    assert len(chips) == 19
    for cls, _words, drawing in chips:
        want = {"flag": "x-ring", "ok": "code"}.get(cls, "ring")
        assert drawing == icon(want)
    # the tick stays for an expert's confirmation: a match by code is drawn as code
    assert icon("check-ring") not in page.split("<div class='pg-timeline'>", 1)[1]
    assert timeline_rows._chip.__doc__


def test_timeline_and_gaps_keep_every_limit_in_view(app):  # noqa: F811
    timeline = visible(get(app, "/timeline").split("<div class='pg-timeline'>", 1)[1])
    assert "Tier: what the document states and each phone record are observed" in timeline
    assert "America/New_York" in timeline and "An Excel row is the spreadsheet's own" in timeline
    gaps = get(app, "/gaps").split("<div class='pl pg-gaps'>", 1)[1]
    shown = visible(gaps)
    assert "Not found does not mean it did not happen." in shown
    # what the files cover, and so what a gap in them may be, is said once for every gap
    assert "curated reports, so a gap may only be what their makers left out." in shown
    # and again with each gap once it is open, beside what was searched in its file
    rows = gaps.split("<details class='gap-row'>")[1:]
    assert len(rows) == 41
    for row in rows:
        searched = row.split("<dt>Searched</dt><dd>", 1)[1].split("</dd>", 1)[0]
        assert "a curated report, which holds only the records its maker chose" in searched
        assert "That is a rate, not a count of missing records." in row


def test_the_log_says_the_chain_is_verified_in_one_line_and_never_in_green(app):  # noqa: F811
    page = get(app, "/log")
    assert page.count("The log is intact") == 1
    assert f"<span class='lg-ok'>{icon('check-ring')}The log is intact</span>" in page
    # how many entries were checked beside it, and the newest hash in the fold under it
    assert re.search(r"no changed, missing or moved entry found among its \d+ entries\.", page)
    assert re.search(r"Newest entry: \d+, hash <span class='mono'>[0-9a-f]{64}</span>", page)
    assert "--support" not in "".join(re.findall(r"\.pg-log[^{]*\{[^}]*\}", PAGE_CSS))


def test_forms_on_cards_post_what_they_posted(app, monkeypatch):  # noqa: F811
    from urllib.parse import unquote

    opened = unquote(re.search(r"/claim/new\?paragraph=([^'&]+)", get(app, "/claim/new"))[1])
    new_claim = get(app, "/claim/new", paragraph=opened)
    form = new_claim.split('<form method="post" action="/claim/add" class="nc-form">', 1)[1]
    for field in ("name='paragraph'", "name='text'", "name='id'", "name='type'"):
        assert field in form.split("</form>", 1)[0]
    exhibits = get(app, "/exhibits")
    card = exhibits.split("<section class='k-card exb-form", 1)[1]
    assert '<form method="post" action="/exhibit/add"' in card
    for field in ("name='label'", "name='paragraph'", "name='text'", "name='split'"):
        assert field in exhibits
    # linking an account by hand opens its question first, and the form that answers it posts
    # what the old one posted, with the answer
    monkeypatch.setattr(app, "expert", "Test Examiner")
    pair = {"account": "acct:item1:Telegram:5551234", "person": "person:dev:item2:owner"}
    ids = get(app, "/identities", **pair)
    form = ids.split('<form method="post" action="/identity/link" class="k-ask">', 1)[1]
    for field in ("name='account'", "name='person'", "name='note'", "name='use'"):
        assert field in form.split("</form>", 1)[0]


def test_a_page_one_level_down_links_back_above_its_title(app):  # noqa: F811
    from urllib.parse import unquote

    ex_id = unquote(re.search(r"/exhibit\?id=([^'\"]+)", get(app, "/exhibits"))[1])
    page = get(app, "/exhibit", id=ex_id)
    assert "<p class='pl-back'><a href='/exhibits'>Exhibits</a></p><h1>" in page


def test_the_case_list_draws_an_open_padlock_while_any_of_a_case_is_readable():
    home = Path("/synthetic/cases")
    drawn = {
        "plain": ("unlock", "Not encrypted"),
        "locked": ("lock", "Encrypted, locked"),
        "open": ("lock", "Encrypted"),
        "partial": ("unlock", "Partly encrypted"),
        "partial-locked": ("unlock", "Partly encrypted, locked"),
    }
    rows = [cases_page.Row(lock, f"Synthetic case {lock}", lock=lock) for lock in drawn]
    page = cases_page.cases_page(_page(many_cases=True, path="/cases"), home, rows)
    for drawing, words in drawn.values():
        assert f"<span>{icon(drawing)}{words}</span>" in page
    # each locked case asks for its passphrase in its own row, and no other does
    assert page.count("name='passphrase'") == page.count(">Unlock and open</button>") == 2
    assert page.count(">Open this case</button>") == 3
    # the new case form is one card that posts as before
    new = cases_page.new_case_page(_page(many_cases=True, path="/cases"), home, first=False)
    assert '<form method="post" action="/case/new" class="k-card cs-form">' in new
    assert "name='passphrase2'" in new and "name='encrypt' value='1' checked" in new


def test_settings_draws_the_sign_in_as_one_sheet_with_its_state_and_actions():
    """While sign-in is on, how the license stands is the page's first line, with what to do
    about it beside it; the sheet under it holds each subject once."""

    def draw(state: str, message: str, note: str | None = None) -> str:
        page = _page(account=True, path="/account", many_cases=True)
        signin = account_page.SignIn(lic.Status(state=state, message=message), note=note)
        return account_page.settings_page(
            page, "/synthetic/cases", account_page.Key(None), signin=signin
        )

    out = draw("signed_out", "Not signed in.")
    assert "<div class='pg-settings'><header class='k-head'>" in out
    assert "<h1>Settings</h1>" in out
    subjects = re.findall(r"<section id='([a-z]+)'", out)
    assert subjects == ["signin", "name", "where", "key"]
    assert "<p class=k-you>You are not signed in, so a new audit cannot start.</p>" in out
    assert 'action="/signin/start"' in out and ">Sign in</button>" in out
    assert 'action="/signout"' not in out
    assert "<a href='/account' class='help on'>Account</a>" in out  # its tab is marked
    expired = draw("expired", "The license expired.", "Renewal was last tried today.")
    assert "<p class=k-you>The license expired.</p>" in expired
    assert ">Sign in again</button>" in expired and ">Sign out</button>" in expired
    assert "<small>Renewal was last tried today.</small>" in expired
    for page in (out, expired):
        assert " style=" not in page and "<script" not in page and "<img" not in page
    # one sheet: a hairline and the one corner, with no shadow under it
    sheet = _rule(PAGE_CSS, ".pg-settings .st-sheet")
    assert "border: 1px solid var(--line)" in sheet and "border-radius: var(--radius)" in sheet
    assert "shadow" not in sheet


def test_the_error_pages_say_what_happened_and_have_one_solid_way_back():
    lost = error_pages.not_found(_page(case_name="Synthetic case"), "/x", "no such page")
    assert "<div class='pg-errors'><header class='k-head'>" in lost
    assert "<h1>Page not found</h1>" in lost and "404" not in lost
    assert "<a class='button primary' href='/'>Go to Case overview</a>" in lost
    none_open = error_pages.not_found(_page(many_cases=True), "/x", "no such page")
    assert "<a class='button primary' href='/cases'>Go to Cases</a>" in none_open
    stored = error_pages.stored_verdict_page(
        _page(case_name="Synthetic case"), "a verdict", "/claims"
    )
    assert 'action="/redecide"' in stored and ">Re-run the verdicts</button>" in stored
    for drawn in (lost, none_open, stored):
        assert len(re.findall(r"<(?:a|button)\b[^>]*class='(?:button )?primary'", drawn)) == 1
    card = " ".join(_rule(PAGE_CSS, ".pg-errors .er-rows, .pg-errors .er-steps").split())
    assert "border: 1px solid var(--line); border-radius: var(--radius)" in card
    assert "shadow" not in card


def test_no_page_scrolls_sideways_because_of_the_settings_or_the_day_strip():
    from ui.css import gaps, timeline

    # a row of the chart takes the phone's width, and its drawing shrinks with it
    phone = gaps.CSS.split("@media (max-width: 600px)", 1)[1]
    assert "grid-template-columns: minmax(0, 1fr);" in _rule(phone, ".pg-gaps .gap-r")
    assert "width: 100%" in _rule(gaps.CSS, ".pg-gaps .gap-r svg")
    assert "min(220px, 100%)" in _rule(timeline.CSS, ".tl-folds form.settings .fields")


def test_a_long_name_breaks_on_every_page_but_the_three_that_keep_their_look(app):  # noqa: F811
    """An account can be 66 letters and digits with no space, and a link longer still. Cut off at
    the edge of the window, no one can read whose it is. One rule reaches a page by the name of its
    wrapper, so every page of the case has one."""
    from ui.css import parts

    kept = ".pg-claims, .pg-claim, .pg-timeline"
    rule = _rule(parts.CSS, f'main [class*="pg-"]:not({kept})')
    assert rule == " overflow-wrap: anywhere; "
    conn = connect(app.case.db)
    one = {
        "/claim": "SELECT id FROM claims",
        "/evidence": "SELECT id FROM evidence_items",
        "/exhibit": "SELECT id FROM exhibits",
        "/exhibit/match": "SELECT excerpt_id FROM exhibit_matches",
        "/selection/context": "SELECT id FROM messages",
    }
    ids = {path: conn.execute(f"{sql} LIMIT 1").fetchone()[0] for path, sql in one.items()}
    conn.close()
    drawn = {
        path: get(app, path, **({"id": ids[path]} if path in ids else {}))
        for path in error_pages.PAGES
        if path != "/report/read"  # the report is a document of its own
    }
    assert len(drawn) > 18
    for path, page in drawn.items():
        body = page.split("<main", 1)[1]
        assert re.search(r"<(div|section) class='(pl )?pg-[a-z]+[ ']", body), path


def test_plain_word_tags_keep_their_meaning_without_their_boxes():
    """Tags lost their boxes, so what the box did must still be done (review of #373)."""
    from ui.css import claim, timeline

    # a Timeline row that Matches keeps the support green on its word and drawing: the page's
    # ink rule for a status stops short of it, so the theme's green rule is the one that shows
    assert "var(--support)" in _rule(THEME_CSS, ".tl .chip.ok")
    assert "color" not in _rule(timeline.CSS, ".tl .st .chip")
    assert _rule(timeline.CSS, ".tl .st .chip:not(.ok)") == " color: var(--ink); "
    # the claim's verdict block has no box, so on a phone it is not inset from the claim's words
    assert "padding" not in _rule(claim.CSS, ".pg-claim .vcard")
    phone = claim.CSS.split("@media (max-width: 600px)", 1)[1]
    assert ".pg-claim .vcard {" not in phone
