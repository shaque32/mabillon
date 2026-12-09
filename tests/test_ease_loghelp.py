"""The ease-of-use pass (2026-12-09) on the Audit log, Activity, Help and the on-screen report:
what each page is for comes first, controls show only when they do something, and the way on
is in reach. Every test runs on the scripted demo case."""

from __future__ import annotations

from tests.test_read_more import app, get, visible  # noqa: F401


def test_the_log_comes_before_the_flags_tool_and_its_count_links_down_to_it(app):  # noqa: F811
    page = get(app, "/log")
    # what someone came for, the entries, comes before the flags tool
    assert page.index("<h2>Entries</h2>") < page.index("<h2 id='flags'>Flags</h2>")
    assert page.index("<table class='logtable'>") < page.index("class='flagform'")
    # the count under the chain status links down to the tool, so it is one click away
    meta = page.split("<p class='chainmeta'>", 1)[1].split("</p>", 1)[0]
    assert "<a href='#flags'>0 flags</a>" in meta and "entries" in meta and "last hash" in meta
    # the tool itself is whole: what a flag is, the download and its privacy note
    tool = page.split("<section class='logflags'>", 1)[1].split("</section>", 1)[0]
    assert "Download the redacted summary" in tool
    assert "Counts, labels and versions only: no case text, names or ids." in visible(tool)
