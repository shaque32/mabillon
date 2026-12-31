"""Gaps in the records (/gaps): the stretches of time for which a phone's file holds no messages
in one app, in one conversation, or at all.

The gaps are the ones the report prints as quiet stretches (core/timeline/gaps.py find_gaps):
derived by code from the stored times, with the case's own shortest length
(core/timeline/settings.py). The page lists the ones on dates the government's document names
first, each as a row that opens (ui/gaps_rows.py). A gap never shows that nothing was sent, so
that limit and what each file covers are in view; the chart (ui/gaps_chart.py), the gaps inside
single conversations, the one setting and the rules are folds at the end.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

from core.ingest import tested
from core.report.fmt import e, q
from core.report.timeline import NOT_FOUND
from core.timeline.check import fmt_delta
from core.timeline.gaps import MIN_EXPECTED, Gap, Strip, find_gaps, pace_per_day
from core.timeline.records import CaseRecords, Phone, zone
from core.timeline.settings import GAP_RANGE, Settings, _int_in
from core.timeline.stated import StatedTime, read_document
from ui import gaps_chart
from ui import parts as k
from ui import standing as S
from ui.gaps_rows import (
    WEEK,
    View,
    covers,
    dates,
    days,
    file_words,
    held,
    local,
    on_named_date,
    others,
    read,
    row,
)
from ui.pages import Page

# the gaps in view before the rest of their group folds: in one app or phone, in one conversation
SHOWN, TALKS_SHOWN = 20, 6
# what the document reader notes on a time of day that stands without a date (core/timeline/
# stated.py): there is no date to match, so it is not counted as one that could not be read
NO_DATE = "a time of day with no date beside it"


def gaps_page(conn: sqlite3.Connection, page: Page, s: Settings, typed: str | None = None) -> str:
    """typed: the length a refused form sent, shown once more in its field."""
    data = CaseRecords(conn)
    if not data.phones:
        return _wrap(
            page,
            k.plain(
                "There is no phone file to look for gaps in yet.",
                "Add the phone files and the gaps show at once. No audit is needed first.",
            )
            + f"<p class='gap-go'>{k.button(S.HREF[S.FILES], 'Add the files', True)}</p>",
        )
    stated = read_document(conn)
    v = read(conn, data, find_gaps(data, stated, s))
    strips, apps = gaps_chart.by_day(data, v.times), _apps(v)
    return _wrap(
        page,
        k.plain(_finding(v, s), e(NOT_FOUND))
        + _lists(v)
        + "".join(f"<p class='pl-note'>{words}</p>" for words in _limits(v, stated))
        + k.closing(
            _chart(v, strips, apps),
            _conversations(v),
            _setting(page, s, typed),
            k.ending("For the record", _rules(conn, v, s, strips, apps)),
        ),
    )


def saved(old: Settings, new: Settings) -> str:
    """The answer to this page's form (ui/app.py)."""
    listed = f"gaps of {_long(new.gap_hours)} or more are"
    if new == old:
        return f"No change: {listed} already listed."
    return f"Saved: {listed} listed. The report uses the same number. No verdict changes."


def _wrap(page: Page, body: str) -> str:
    title = "Gaps in the records"
    return page.wrap(title, f"<div class='pl pg-gaps'><h1>{title}</h1>{body}</div>")


def _long(hours: int) -> str:
    """ "3 days" for 72, "100 hours" for 100."""
    return k.count(hours // 24, "day") if hours % 24 == 0 else k.count(hours, "hour")


def _apps(v: View) -> list[str]:
    """The apps in the order their records begin in the case, the call log last: one order for
    every phone."""
    first: dict[str, datetime] = {}
    for of_phone in v.times.values():
        for app, times in of_phone.items():
            first[app] = min(times[0], first.get(app, times[0]))
    return sorted(first, key=lambda app: (app == "Calls", first[app], app))


# ---------------------------------------------------------------- the finding and the list


def _finding(v: View, s: Settings) -> str:
    """How many gaps there are, and how many are on dates the document names."""
    if not v.data.timed:
        why = "in the phone files has a usable time" if v.data.records else "is in the phone files"
        return f"No gap can be worked out: no message or call {why}."
    listed = v.listed
    n = len(listed)
    if not n:
        return f"No gap of {_long(s.gap_hours)} or more is listed."
    calls = sum(g.series.app == "Calls" for g in listed)
    phones = sum(g.series.scope == "phone" for g in listed)
    apps = n - calls - phones
    said = f"{k.count(n, 'stretch', 'stretches')} of {_long(s.gap_hours)} or more "
    said += "has" if n == 1 else "have"
    if apps == n:
        said += " no messages in one app."
    elif calls == n:
        said += " no calls."
    elif phones == n:
        said += " no messages or calls at all."
    else:
        kinds = ((apps, "in one app"), (calls, "in a call log"), (phones, "on a whole phone"))
        said += f" no records: {k.listed(f'{m:,} {where}' for m, where in kinds if m)}."
    return f"{said} {_on_dates(v)}" if v.documents else said


def _on_dates(v: View) -> str:
    """How many of the listed gaps are on dates the document names. A phone with no time zone has
    no day to match, so its gaps are said to be unmatched, never to be on other dates."""
    kinds = [_kind(g, v) for g in v.listed]
    n, on, lost = len(kinds), kinds.count("named"), kinds.count("unmatched")
    named = _document_names(v)
    if lost == n:
        return f"{'It' if n == 1 else 'They'} could not be matched to dates {named}."
    if lost and not on:
        rest = "the other is on none" if n - lost == 1 else "the others are on none"
        return f"{lost:,} could not be matched to dates {named}, and {rest} of them."
    if n == 1:
        return f"It is {'' if on else 'not '}on a date {named}."
    if on in (0, n):
        return f"{'All are on dates' if on else 'None is on a date'} {named}."
    said = f"{on:,} {'is on a date' if on == 1 else 'are on dates'} {named}."
    return f"{said} {lost:,} could not be matched." if lost else said


def _document_names(v: View) -> str:
    return "the documents name" if v.documents > 1 else "the document names"


def _kind(g: Gap, v: View) -> str:
    if on_named_date(g, v):
        return "named"
    return "other" if zone(v.phone(g).placing) is not None else "unmatched"


def _lists(v: View) -> str:
    """The gaps as plain rows, longest first: on dates the document names, on other dates, and
    those of a phone with no time zone. One kind on its own is not named: the sentence above has
    said what it is."""
    groups: dict[str, list[Gap]] = {"named": [], "other": [], "unmatched": []}
    for g in v.listed:
        groups[_kind(g, v)].append(g)
    titles = {
        "named": f"On dates {_document_names(v)}",
        "other": "On other dates",
        "unmatched": f"Not matched to dates {_document_names(v)}",
    }
    several = v.documents and sum(bool(gaps) for gaps in groups.values()) > 1
    out = [
        (f"<h2>{titles[kind]}</h2>" if several else "") + _rows(gaps, v, SHOWN)
        for kind, gaps in groups.items()
        if gaps
    ]
    years = " gap-years" if v.years else ""
    return f"<section class='gap-list{years}'>{''.join(out)}</section>" if out else ""


# ---------------------------------------------------------------- the limits in view


def _limits(v: View, stated: list[StatedTime]) -> list[str]:
    """What the finding cannot show, in view under the list."""
    out = []
    if v.data.timed and not v.listed:
        out.append(f"That does not mean the files are complete.{_longest(v)}")
    out.append(_coverage(list(v.data.phones.values())))
    if not v.documents:
        out.append(
            "Once the government's document is added on "
            f"<a href='{e(S.HREF[S.FILES])}'>Set up and run</a>, the gaps on dates it names come "
            "first."
        )
    out += _no_time(v)
    out += _no_zone(v)
    unread = [st for st in stated if not st.compared and st.note != NO_DATE and not st.days]
    if unread:
        one = len(unread) == 1
        out.append(
            f"{k.count(len(unread), 'date')} in the document could not be read to one day, so "
            f"{'it is' if one else 'they are'} matched to no gap: "
            f"<a href='/timeline#{e(unread[0].id)}'>see {'it' if one else 'them'} on the "
            "Timeline</a>."
        )
    return out


def _coverage(phones: list[Phone]) -> str:
    """What the files cover, so what a gap in them may be, and where to ask for the rest."""
    kinds: dict[str, list[Phone]] = {"curated_report": [], "unknown": [], "full_extraction": []}
    for p in phones:
        kinds.get(p.fidelity, kinds["unknown"]).append(p)
    mixed = sum(bool(each) for each in kinds.values()) > 1
    said = [_covered(kind, each, mixed) for kind, each in kinds.items() if each]
    asked = len(phones) - len(kinds["full_extraction"])
    if asked:
        said.append(
            f"The full extraction{'' if asked == 1 else 's'} would show it: "
            "<a href='/request-letter'>open the request letter</a>."
        )
    return " ".join(said)


def _covered(kind: str, files: list[Phone], named: bool) -> str:
    """What the files of one kind are, and what that makes of a gap in them. named: the case has
    files of another kind too, so these are given by name."""
    n, here = len(files), ""
    if named:
        who, here = k.listed(q(p.file_name) for p in files), " in it" if n == 1 else " in them"
    elif kind == "unknown" and n > 1:
        who = "Neither phone file" if n == 2 else f"None of the {n:,} phone files"
        return (
            f"{who} says whether it holds the full extraction, so a gap may only be what a file "
            "leaves out."
        )
    else:
        who = {1: "The phone file", 2: "Both phone files"}.get(n, f"All {n:,} phone files")
    one, many = {
        "curated_report": (
            f"is a curated report, so a gap{here} may only be what its maker left out",
            f"are curated reports, so a gap{here} may only be what their makers left out",
        ),
        "unknown": (
            f"does not say whether it holds the full extraction, so a gap{here} may only be what "
            "it leaves out",
            f"do not say whether they hold the full extraction, so a gap{here} may only be what "
            "they leave out",
        ),
        "full_extraction": (
            "is a full extraction: it holds what the tool could read from the phone, which may "
            "not be all the phone ever held",
            "are full extractions: they hold what the tool could read from the phones, which may "
            "not be all the phones ever held",
        ),
    }[kind]
    return f"{who} {one if n == 1 else many}."


def _longest(v: View) -> str:
    """With no gap at the case's length: the longest one a shorter length would list in one app."""
    best = None
    for sid, of_phone in v.times.items():
        for app, times in of_phone.items():
            pace = pace_per_day(times) or 0
            for a, b in zip(times, times[1:], strict=False):
                long = b - a
                longest = best is None or long > best[0]
                if longest and pace * (long / timedelta(days=1)) >= MIN_EXPECTED:
                    best = (long, sid, app, a, b)
    if best is None:
        return ""
    long, sid, app, a, b = best
    z = zone(v.data.phone(sid).tz) or UTC
    what = "calls" if app == "Calls" else q(app)
    return (
        f" The longest is {fmt_delta(long.total_seconds())}: {what} on {q(v.names[sid])}, "
        f"{days(a.astimezone(z), b.astimezone(z), v.years)}."
    )


def _no_time(v: View) -> list[str]:
    """The records that could fall in a listed gap because their time cannot be read."""
    out = []
    for sid, phone in v.data.phones.items():
        quiet = {g.series.app for g in v.listed if g.series.source_id == sid}
        found = [
            (app, n)
            for (of, app), n in v.untimed.items()
            if of == sid and (app in quiet or None in quiet)  # None: the whole phone is quiet
        ]
        if found:
            one = sum(n for _, n in found) == 1
            each = k.listed(held(app, n) for app, n in sorted(found, key=lambda x: (-x[1], x[0])))
            out.append(
                f"{each} in {q(phone.file_name)} {'has' if one else 'have'} no usable time and "
                "could fall in a gap."
            )
    return out


def _no_zone(v: View) -> list[str]:
    """The phones whose times are in UTC, because no one time zone is known for them, and those
    whose zone the examiner said was another."""
    lost: dict[str, list[Phone]] = {}
    for p in v.data.phones.values():
        if zone(p.placing) is None:
            why = "changed" if p.changed_zone else f"unread {p.tz}" if p.tz else "unsaid"
            why = "denied" if p.zone_state == "denied" else why
            lost.setdefault(why, []).append(p)
    out = []
    for why, phones in lost.items():
        one = len(phones) == 1
        if why == "changed":
            said = "recorded more than one time zone or a change of zone"
        elif why == "denied":  # the examiner's answer to the question about it
            said = f"{'was' if one else 'were'} in another time zone than stated, by your answer"
        elif why == "unsaid":
            said = f"{'does' if one else 'do'} not state the phone's time zone"
        else:
            said = (
                f"{'gives' if one else 'give'} a time zone Mabillon cannot read ({q(phones[0].tz)})"
            )
        its = "its" if one else "their"
        effects = [] if why == "denied" else [f"{its} times are in UTC"]
        if v.documents:
            effects.append(f"{its} gaps are not matched to dates in the document")
        if not effects:
            continue
        said += f", so {' and '.join(effects)}"
        out.append(f"{k.listed(q(p.file_name) for p in phones)} {said}.")
        if why == "unsaid" or why.startswith("unread"):  # then the examiner can give one
            out[-1] += (
                f" You can give the time zone{'' if one else 's'} on "
                f"<a href='{e(S.HREF[S.PHONES])}'>Set up and run</a>."
            )
    return out


# ---------------------------------------------------------------- the folds at the end


def _chart(v: View, strips: list[Strip], apps: list[str]) -> str:
    if not strips:
        return ""
    shaded = [(g, f"{dates(g, v)}, {fmt_delta(g.seconds)}") for g in v.listed]
    drawn = gaps_chart.chart(strips, shaded, v.names, apps)
    return k.ending(gaps_chart.title(strips), f"<p>{gaps_chart.caption(strips)}</p>{drawn}")


def _conversations(v: View) -> str:
    """The gaps inside one conversation: the longest in view once the fold is open, the rest
    one step further."""
    gaps = v.in_conversations
    n = len(gaps)
    if not n:
        return ""
    # an app's own pace can be too slow for its gap to be listed, and then the app may hold
    # nothing in these days either
    alone = sum(g.series.app not in others(g, v) for g in gaps)
    say = "The app has other messages in these days, but this conversation has none."
    if alone:
        rest = f"the app has others, except in {alone:,} of these gaps"
        rest = "nor has the rest of its app" if alone == n else rest
        say = f"This conversation has no messages in these days; {rest}."
    if _folded(n, TALKS_SHOWN):
        say += " The six longest:"
    years = " gap-years" if v.years else ""
    body = f"<div class='gap-talks{years}'>{_rows(gaps, v, TALKS_SHOWN)}</div>"
    inside = "a single conversation" if n == 1 else "single conversations"
    return k.ending(f"{k.count(n, 'gap')} inside {inside}", f"<p>{say}</p>{body}")


def _folded(n: int, shown: int) -> int:
    """How many of n rows fold when `shown` stay in view: a single one more is shown too."""
    return n - shown if n > shown + 1 else 0


def _rows(gaps: list[Gap], v: View, shown: int) -> str:
    """The gaps as rows, the first in view and the rest one step further."""
    rest = _folded(len(gaps), shown)
    each = [row(g, v) for g in gaps]
    if not rest:
        return "".join(each)
    return (
        f"{''.join(each[:shown])}<details class='gap-more'><summary>Show the other {rest:,}"
        f"<span class='vh'> gaps</span></summary><div class='in'>{''.join(each[shown:])}</div>"
        "</details>"
    )


def _setting(page: Page, s: Settings, typed: str | None) -> str:
    """The shortest gap to list. It is the case's own number, which the report uses too, so a
    change goes to the audit log with the examiner's name (core/timeline/settings.py)."""
    lo, hi = GAP_RANGE
    wrong = typed is not None and _int_in(typed, lo, hi) is None
    if page.expert:
        value = e(s.gap_hours if typed is None else typed)
        about = "'gap-unit gap-wrong' aria-invalid='true'" if wrong else "'gap-unit'"
        form = page.form(
            "/timeline/settings",
            "<label for='gap-hours'>List gaps of at least</label> <input type='text' "
            "id='gap-hours' name='gap_hours' inputmode='numeric' autocomplete='off' required "
            f"value='{value}' aria-describedby={about}> <span id='gap-unit'>hours</span> "
            "<button type='submit'>Save</button>",
            cls="gap-set",
            back="/gaps",
        )
        if wrong:
            words = f"Use a whole number of hours from {lo} to {hi:,} ({_long(hi)})."
            form += f"<div id='gap-wrong'>{k.refused(words)}</div>"
    else:
        form = (
            f"<p>Gaps of at least {k.count(s.gap_hours, 'hour')} are listed. To change it, "
            "<a href='/'>enter your name</a> first.</p>"
        )
    return (
        f"<details id='shortest'{'' if typed is None else ' open'}><summary>Shortest gap to list: "
        f"{_long(s.gap_hours)}</summary><div class='in'>{form}<p>The report uses the same number. "
        "Saving is written to the audit log with your name. It changes no verdict.</p></div>"
        "</details>"
    )


def _rules(
    conn: sqlite3.Connection, v: View, s: Settings, strips: list[Strip], apps: list[str]
) -> str:
    """How the gaps are found, what was searched and what is left to the reader."""
    known = (
        "Each gap is worked out by code from the stored times of the records (derived). "
        f"{_clocks(v)}"
    )
    if v.data.timed and not v.years:
        known += f" Every date is in {local(v.data.timed[0]).year}."
    if v.sources.excel(v.data.phones):
        known += " A row number is the spreadsheet's own, not the report's # column."
    if untimed := sum(v.untimed.values()):
        have = "has no usable time and is" if untimed == 1 else "have no usable time and are"
        known += f" {k.count(untimed, 'record')} {have} in no gap, pace or chart."
    listed = (
        f"A gap is listed when it is at least {k.count(s.gap_hours, 'hour')} long and at least "
        f"{MIN_EXPECTED} records would fall in it at the usual pace of that app, conversation or "
        "phone. The pace is an average between the first and the last record, not a count of "
        "missing ones."
    )
    for sp in strips:
        pace = {app: p for (app, _), p in zip(sp.rows, sp.pace, strict=True) if p is not None}
        each = [f"{'calls' if a == 'Calls' else q(a)} {pace[a]:.1f}" for a in apps if a in pace]
        if each:
            listed += f" {q(v.names[sp.source_id])}, a day: {', '.join(each)}."
    named = (
        f"A gap is on a date {_document_names(v)} when a document or a claim gives a date, a time "
        f"or a period of up to {WEEK.days} days that touches it. A longer period is only given in "
        "the gap's values."
    )
    left = (
        "Time before an app's first record or after its last is not counted as a gap. A gap that "
        "a whole app or a whole phone shares is listed once, for the app or the phone. The report "
        "prints the gaps above as quiet stretches, and gives only the number of those inside "
        "single conversations. No gap changes a verdict."
    )
    said = (known, listed, *((named,) if v.documents else ()), _searched(conn, v), left)
    return "".join(f"<p>{words}</p>" for words in said)


def _clocks(v: View) -> str:
    """The time zones the page's times are in."""
    zones = {sid: p.tz if zone(p.tz) is not None else None for sid, p in v.data.phones.items()}
    if len(set(zones.values())) > 1:
        each = k.listed(f"{e(z or 'UTC')} for {q(v.names[sid])}" for sid, z in zones.items())
        return f"Times are each phone's local time: {each}."
    only = next(iter(zones.values()))
    whose = "phone's" if len(zones) == 1 else "phones'"
    return f"Times are the {whose} local time, {e(only)}." if only else "Times are in UTC."


def _searched(conn: sqlite3.Connection, v: View) -> str:
    """Every file searched, what it covers and whether its format was tested."""
    untested = {x.source_id for x in tested.all_sources(conn) if not x.tested}
    alike: dict[tuple[str, bool], list[Phone]] = {}
    for sid, p in v.data.phones.items():
        alike.setdefault((p.fidelity, sid in untested), []).append(p)
    each = "; ".join(
        f"{k.listed(file_words(p) for p in some)}, {covers(fidelity, len(some), new)}"
        for (fidelity, new), some in alike.items()
    )
    check = " Check results against the source tool." if untested else ""
    return f"Searched: {each}.{check}"
