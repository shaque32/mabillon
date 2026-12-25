"""Fixes from the first-time-user review of the demo pages (2026-11-04): counts that add up,
no pick list starting on a person, the records a failed check cites shown as that claim's
evidence, the same record shown twice said so, an untested claim's plain reason first, a
timeline note that names the phone without a zone, and the demo exhibit."""

from __future__ import annotations

import re

import pytest

from core.casework import cases
from core.db import connect
from core.review.status import claim_states
from core.selection.audit import selection_audit
from eval import demo
from ui import pages
from ui.app import App, Request

PORT = 8766
HOST = {"host": f"127.0.0.1:{PORT}"}


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> App:
    root = tmp_path_factory.mktemp("demo")
    demo.reset(root)
    (case,) = cases.list_cases(demo.cases_dir(root))
    a = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    a.open_case(case)
    a.case_db = case.db  # type: ignore[attr-defined]
    return a


def _get(app: App, path: str, **query: str) -> str:
    return app.handle(Request("GET", path, query, dict(HOST))).body.decode()


def _tiles(body: str) -> dict[str, int]:
    """The Claims page's counts: each verdict's, from the legend under the verdict bar, and
    "Needs you", from its section's heading."""
    counts = {
        name: int(n)
        for n, name in re.findall(
            r"<span class='n'>(\d+)</span><span class='name'><svg [^>]*>.*?</svg>"
            r"<span>([^<]+)</span>",
            body,
        )
    }
    you = re.search(r"<h2><span>Needs you</span></h2><span class='count you'>(\d+)</span>", body)
    counts["Needs you"] = int(you.group(1)) if you else 0
    return counts


def test_verdict_counts_add_up_to_every_claim_and_needs_you_counts_across_them(app):
    body = _get(app, "/claims")
    tiles = _tiles(body)
    conn = connect(app.case_db)  # type: ignore[attr-defined]
    states = claim_states(conn)
    total = len(states)
    verdicts = sum(n for name, n in tiles.items() if name != "Needs you")
    assert verdicts == total, tiles
    assert 0 < tiles["Needs you"] < total
    # the verdict bar has one segment per claim, and outlines the ones that wait on the expert
    bar = body.split("<div class='vbar'", 1)[1].split("</div>", 1)[0]
    assert bar.count("<span class='s ") == total
    assert len(re.findall(r"<span class='s [^']* you'", bar)) == tiles["Needs you"]
    assert f"aria-label='{total} claims by verdict: " in bar
    # every claim is listed once: as a card when it waits on the expert, else as a row under
    # its verdict, whose heading counts both and says which are above
    for st in states:
        assert body.count(f"href='/claim?id={st.claim.id}'>{st.name}</a>") == (
            0 if pages.needs_you(st) else 1
        ), st.claim.id
        assert body.count(f"<li class='ncard' id='need-{st.claim.id}'>") == (
            1 if pages.needs_you(st) else 0
        ), st.claim.id
    assert re.search(r"<span class='tail'>[^<]* (is|are) above</span>", body)
    # contradicted claims stay open; only supported folds while claims wait
    con = body.split("<section class='group' id='con'>", 1)[1].split("</section>", 1)[0]
    assert "<details" not in con
    sup = body.split("<section class='group' id='sup'>", 1)[1].split("</section>", 1)[0]
    assert "<details class='grp'><summary class='ghead'>" in sup
    # the folded group's heading keeps its count and how the count splits in view
    head = sup.split("</summary>", 1)[0]
    assert f"<span class='count'>{tiles['Supported']}</span>" in head
    assert f"<span class='basis'><span>{tiles['Supported']} expert-confirmed</span></span>" in head


def test_case_page_counts_match_the_claims_tiles(app):
    body = _get(app, "/")
    found = dict(re.findall(r"<span class='name t-[a-z]+'>([^<]+)</span> <b>(\d+)</b>", body))
    tiles = _tiles(_get(app, "/claims"))
    for name, n in found.items():
        assert tiles[name] == int(n), name


def test_identity_pick_lists_start_on_choose_not_a_person(app):
    body = _get(app, "/identities")
    for sel in re.findall(r"<select name='(?:id|account|person)'[^>]*>.*?</select>", body, re.S):
        first = re.search(r"<option[^>]*>", sel).group(0)
        assert "value=''" in first and "selected" in first, sel[:200]
        assert " required" in sel.split(">", 1)[0]


def test_a_contradicted_claim_shows_the_records_its_failed_check_cites(app):
    body = _get(app, "/claim", id="C14")
    assert "Records the failed check cites" in body
    assert "No relevant evidence items." not in body


def test_an_untested_claim_leads_with_the_plain_reason_and_points_to_its_paragraph(app):
    body = _get(app, "/claim", id="D03")
    plain = body.index("Not tested: Mabillon could not set up what to check")
    assert body.index("Why code could not set it up") > plain
    assert "Other claims from the same paragraph:" in body and ">C09</a>" in body


def test_an_absence_gap_shows_what_was_searched_in_the_verdict_box(app):
    body = _get(app, "/claim", id="D01")
    verdict = body.split("<section class='vcard' id='verdict' aria-label='Verdict'>", 1)[1]
    verdict = verdict.split("</section>", 1)[0]  # in view in the verdict card, in no fold
    assert "<details class='fold'" not in verdict
    assert "<b>Searched</b>" in verdict
    assert "cannot show that something is absent" in verdict
    # the bold label is the check's own first word, said once: not "Found Found none."
    assert "<b>Found</b> none." in verdict and "Found</b> Found" not in verdict


def test_timeline_names_no_phone_as_zoneless_when_every_phone_states_one(app):
    # both demo phones state America/New_York; the old note counted distinct zones (1) against
    # phones (2) and told every row that a phone states none
    body = _get(app, "/timeline")
    assert "not state its time zone" not in body and "not state their time zone" not in body


def test_the_demo_has_one_exhibit_and_its_messages_are_found(app):
    body = _get(app, "/exhibits")
    assert demo.DEMO_EXHIBIT_LABEL in body and "2 of 2" in body


def test_help_defines_the_screens_words(app):
    body = _get(app, "/help")
    for word in ("observed", "derived", "inferred", "ai_reviewed", "confirmed"):
        assert f"<dt>{word}</dt>" in body
    # a verdict stands with the mark it has on Claims
    assert re.search(r"<dt class=k-plain><span class='verdict v-unp[^>]*>.*?>Unproven<", body)
    assert "It does not mean the claim is false." in body


def test_the_request_letter_has_its_own_tab(app):
    body = _get(app, "/request-letter")
    assert "<a href='/request-letter' class=on aria-current=page>Request letter</a>" in body


def test_the_folded_stand_in_banner_is_built_from_the_run(app):
    conn = connect(app.case_db)  # type: ignore[attr-defined]
    note = pages.stand_in_note(conn)
    assert note.startswith("<div class='banner'><details>") and "not made by a person" in note


def test_selection_lists_each_quote_tied_to_no_message_with_the_reason(app):
    conn = connect(app.case_db)  # type: ignore[attr-defined]
    rest = [
        (unit.label.removeprefix("¶"), lookup)
        for unit in selection_audit(conn).of("document")
        for lookup in unit.lookups
        if not lookup.places
    ]
    conn.close()
    assert len(rest) == 5  # demo: four paragraphs place no quote, and one more is in ¶15
    fold = _get(app, "/selection").split(
        "<details id='sel-skipped'><summary>5 quotes not looked up</summary>", 1
    )[1]
    rows = fold.split("</table>", 1)[0].split("<tbody>", 1)[1].split("<tr>")[1:]
    for (number, lookup), row in zip(rest, rows, strict=True):
        assert f">Paragraph {number}<" in row and f">{lookup.text}<" in row
        assert "A name in the case." in row


def test_the_gaps_page_gives_each_app_one_pace(app):
    """The line for each phone in the page's record, and each gap's own Usual pace."""
    body = _get(app, "/gaps")
    paces = {}
    for phone, line in re.findall(r"<span class=\"q\">([^<]+)</span>, a day: (.*?)\. ", body):
        for name, pace in re.findall(r"<span class=\"q\">([^<]+)</span> ([\d.]+)", line):
            paces[phone, name] = pace
    checked = 0
    # each gap of a whole app: "WhatsApp, Apple iPhone 13", then its own pace once it is open
    named = (
        r"<span class='gap-a'><span class=\"q\">([^<]+)</span>, <span class=\"q\">([^<]+)</span>"
    )
    for row in body.split("<details class='gap-row'>")[1:]:
        if m := re.match(rf"<summary>{named}", row):
            pace = re.search(r"<dt>Usual pace</dt><dd>([\d.]+) a day", row)[1]
            assert paces[m[2], m[1]] == pace, m[0]
            checked += 1
    assert checked == 8


def test_the_report_reads_plainly_and_keeps_every_id_in_its_appendix(app):
    body = _get(app, "/report/read")
    limits = body.split("<h2>Limitations</h2>", 1)[1].split("<h2>", 1)[0]
    for tier in ("observed", "derived", "inferred", "ai_reviewed", "confirmed"):
        assert f"<strong>{tier}</strong>:" in limits
    # no claim here is Supported (AI-reviewed), so that label is not defined; the rule stays
    assert "would mean a local AI reviewer" not in limits
    assert "no claim reaches supported on AI review alone" in limits
    claims = body.split("<h2>Claims</h2>", 1)[1].split("<h2>Searches and coverage</h2>", 1)[0]
    assert "Rule 3:" not in claims and "How this verdict was reached" not in claims
    assert "<a href='#ids-C01'>Appendix, C01</a>" in claims
    appendix = body.split("<h2 id='appendix'>", 1)[1]
    assert "Rule 3:" in appendix and "How this verdict was reached" in appendix
    assert "<div class='claim-ids' id='ids-C01'>" in appendix


def test_a_zoneless_phone_label_prints_as_cited_text(app):
    # a phone label is source text: one holding a word the tool never says (Codex on #216)
    # must print cited, so the report's word check passes
    import dataclasses

    from core.audit.invariants import check_report_text
    from core.report import timeline as timeline_html

    conn = connect(app.case_db)  # type: ignore[attr-defined]
    views = timeline_html.compute(conn, timeline_html.Settings())
    row = dataclasses.replace(views.rows[0], zoneless=("Deleted records",))
    out = timeline_html.timeline_rows([row], views.data)
    assert "does not state its time zone" in out
    check_report_text(out)


def test_a_phone_that_changed_zone_is_not_said_to_state_none(app):
    # Fidelity thread on #336: a phone that recorded two zones has none to read its times in,
    # but it does state zones; the timeline says it changed zone, never that it states none.
    # On the page and in the report alike, its label cited.
    import dataclasses

    from core.audit.invariants import check_report_text
    from core.report import timeline as timeline_html
    from core.timeline.check import timeline
    from core.timeline.stated import read_document
    from ui import records as screen_records
    from ui.timeline_rows import timeline_rows as screen_rows

    conn = connect(app.case_db)  # type: ignore[attr-defined]
    views = timeline_html.compute(conn, timeline_html.Settings())
    data = views.data
    sid, phone = next(iter(data.phones.items()))
    data.phones[sid] = dataclasses.replace(phone, tz=None, changed_zone=True)
    rows = timeline(data, read_document(conn), timeline_html.Settings())
    unzoned = [r for r in rows if r.stated.zone is None and r.status != "not_compared"]
    assert unzoned and all(r.zone_changed == (phone.label,) for r in unzoned)
    assert all(phone.label not in r.zoneless for r in rows)
    report = timeline_html.timeline_rows(unzoned[:1], data)
    said = (
        "recorded more than one time zone or a change of zone, so its times are not placed in one"
        " zone"
    )
    assert said in report and "not state its time zone" not in report
    check_report_text(report)
    assert said in screen_rows(unzoned[:1], data, screen_records.Sources(conn))
