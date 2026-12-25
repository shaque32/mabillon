"""The ease-of-use pass (2026-12-09) on the Audit log, Activity, Help and the on-screen report:
what each page is for comes first, controls show only when they do something, and the way on
is in reach. Every test runs on the scripted demo case."""

from __future__ import annotations

import html
import re

from tests.test_read_more import app, get, visible  # noqa: F401
from ui import log_page


def test_the_log_comes_first_and_its_flags_address_leads_to_the_tool_on_help(app):  # noqa: F811
    page = get(app, "/log")
    # what someone came for, the entries, comes before the way to the flags tool
    assert page.index("class='lg-card'") < page.index("id='flags'")
    # One claim and saved links point at /log#flags: one line there says where the tool now is
    assert page.count("id='flags'") == 1
    line = page.split("<p id='flags'>", 1)[1].split("</p>", 1)[0]
    assert "To share your flags as counts" in line and "<a href='/help#flags'>Help</a>" in line


def test_the_way_to_every_step_shows_only_when_some_are_left_out(app, monkeypatch):  # noqa: F811
    # the demo log is printed whole, so there is nothing to choose
    page = get(app, "/log")
    assert "on one page" not in page and "Older steps" not in page
    assert "aria-label='What to list'" in page  # with the pages opened or without, still there
    # a longer log says how much of it this page holds, and offers the older steps and all of them
    monkeypatch.setattr(log_page, "NEWEST", 40)
    longer = visible(get(app, "/log"))
    under = longer.split("<div class='lg-older'>", 1)[1].split("</div>", 1)[0]
    assert ">Older steps</a>" in under and "steps are on this page" in under
    assert "<a href='/log?all=1'>Show all " in under


def test_nothing_long_in_the_activity_widens_the_page_on_a_phone(app):  # noqa: F811
    # at 390 px an evidence id such as ev:asm:C05:sender:...|msg:item1:Chats!948|... widened the
    # whole Activity page by about 90 px. The page prints no such id any more (the Audit log and
    # the CSV do), and what can still be long wraps: a claim's name, and a record's path
    from eval import demo
    from ui.css import activity as css

    decided = {"claim": "C07", "who": demo.SCRIPTED_EXPERT}  # a line for each record decided
    for query in ({}, {"claim": "C05"}, decided):
        page = get(app, "/activity", **query)
        assert "ev:asm:" not in page and "|msg:" not in page, query
    assert "Excel row 1013" in page
    for cell in (".act-claims td:first-child", "td.act-place"):
        rule = css.CSS.split(f".pg-activity {cell} {{", 1)[1].split("}", 1)[0]
        assert "overflow-wrap: anywhere" in rule, cell


def test_help_opens_with_a_link_to_each_of_its_sections(app):  # noqa: F811
    page = get(app, "/help")
    nav = page.split("<nav class='hlp-on' aria-label='On this page'>", 1)[1].split("</nav>", 1)[0]
    targets = [part.split("'", 1)[0] for part in nav.split("href='/help#")[1:]]
    # Support and the bug report are one part since 2026-12: how to reach us is its last step
    assert targets == ["words", "bug-report", "about"]
    for target in (*targets, "support"):  # each link lands on its section, a saved one too
        assert page.count(f"id='{target}'") == 1
    problem = page.split("id='bug-report'>", 1)[1].split("</section>", 1)[0]
    assert "id='support'" in problem and "Email" not in problem.split("id='support'")[0]
    # the row stands beside the title, before anything to read
    assert page.index("<h1>Help</h1>") < page.index("class='hlp-on'") < page.index("id='q-ai'")


def test_the_glossary_names_each_verdict_as_the_screen_shows_it_grouped_by_family(app):  # noqa: F811
    from core.review import status

    page = get(app, "/help")
    verdicts = page.split("<details id='g-verdicts' open>", 1)[1].split("</details>", 1)[0]
    terms = [re.sub(r"<[^>]+>", "", t) for t in re.findall(r"<dt[^>]*>(.*?)</dt>", verdicts, re.S)]
    assert terms == [
        status.SUPPORTED_EXPERT,  # was "Supported"; the queue and report say expert-confirmed
        status.SUPPORTED_CHECKED,
        status.SUPPORTED_COUNSEL,
        "Contradicted",
        "Unproven",
        "Unproven, not tested",
        "Support found: do you agree?",
        "Contradiction found, confirm to finalize",
        "Not current",  # on a claim page and in the report
        "Not audited",
        "Labeling incomplete",
        "(expert override)",  # beside a verdict on the screen and in the report
        "Verdict confirmed by ...",
    ]
    words = html.unescape(verdicts)
    # what to do about a contradiction that was found, and about a verdict that is not current
    assert "against the claim. It counts once you confirm it." in words
    assert "{n}" not in words and "re-run the verdicts, or run the full audit" in words


def test_the_bug_reports_text_sits_right_under_the_step_that_says_read_it(app):  # noqa: F811
    page = get(app, "/help")
    section = page.split("id='bug-report'>", 1)[1].split("</section>", 1)[0]
    after = section.split("<p>Read it. It is the text below.</p>", 1)[1]
    assert after.startswith("<details><summary>Exactly what the file holds</summary><pre")
    # inside that step, before the next one
    assert "</pre></details></div></li><li id='support'>" in after
    assert section.index("</pre></details>") < section.index("<h3>Left out on purpose</h3>")


def test_the_on_screen_report_offers_save_and_back_at_both_ends_and_never_prints_them(app):  # noqa: F811
    page = get(app, "/report/read")
    links = (
        "<p class='screen-only screen-back'><a href='/'>Back to the case</a> · "
        "<a href='/report?download=1'>Save this report (HTML)</a></p>"
    )
    assert page.count(links) == 2
    assert page.index(links) < page.index("<h1>Mabillon claims report</h1>")
    assert page.rindex(links) > page.index("<h2>Versions</h2>")  # after the report's last part
    assert links + "</body>" in page  # the last thing on the page
    assert "@media print{.screen-back{display:none}}" in page  # a printout has no screen links
    saved = get(app, "/report", download="1")
    assert "screen-back" not in saved and "Save this report" not in saved
