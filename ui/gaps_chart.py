"""The chart on Gaps in the records (/gaps): each app's messages a day on each phone, with the
listed gaps shaded.

The places and heights come from the data, so they are attributes of an inline drawing in its own
units (one day, or one week, is UNIT across), never a style attribute; the colors are the
stylesheet's (ui/css/gaps.py). A gap is shaded from the minute it starts to the minute it ends,
so it shows on a chart by weeks as it does on one by days.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise

from core.report.fmt import e, q
from core.timeline.gaps import MAX_DAYS_SHOWN, Gap, Strip, local_day, pace_per_day
from core.timeline.records import CaseRecords, zone

UNIT = 12  # how wide one day, or one week, is drawn
BAR = 8  # how wide its bar is
HEIGHT = 36
TALLEST = 34  # the highest bar of the chart; every other is in proportion
SHORTEST = 2  # so that one message still shows
THINNEST = 400  # a bar takes at least one part in this many of the chart, however long it runs
SHORT = 75  # up to this many days, the axis names days; a longer one names months
LONGEST = 9  # the characters of the longest month, "September"; its year takes five more
CHARACTER = 2.2  # how much of a phone's chart one character of a date takes, in percent
APART = 1.5  # the room between two dates, in percent
MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip


def day(d: date, year: bool = False) -> str:
    """ "March 19", or with its year "March 19, 2026"."""
    return f"{MONTHS[d.month - 1]} {d.day}" + (f", {d.year}" if year else "")


def by_day(data: CaseRecords, times: Mapping[str, Mapping[str, list[datetime]]]) -> list[Strip]:
    """Each phone's records a day in each app, or a week when they run long: the counts of
    core/timeline/gaps.py strips. That one finds the local day of every record, which on a large
    case takes longer than all this page adds; these are counted between the midnights, in the
    times the page has already put in order (times: by source id, then by app)."""
    out = []
    for sid, by_app in times.items():
        if not by_app:
            continue
        tz = data.phones[sid].tz
        first = min(local_day(t[0], tz) for t in by_app.values())
        last = max(local_day(t[-1], tz) for t in by_app.values())
        whole = (last - first).days + 1
        unit, step = ("day", 1) if whole <= MAX_DAYS_SHOWN else ("week", 7)
        labels = tuple(first + timedelta(days=i) for i in range(0, whole, step))
        starts = [
            datetime(d.year, d.month, d.day, tzinfo=zone(tz) or UTC).astimezone(UTC)
            for d in labels[1:]
        ]
        rows = []
        for app, at in sorted(by_app.items()):
            edges = (0, *(bisect_left(at, start) for start in starts), len(at))
            rows.append((app, tuple(b - a for a, b in pairwise(edges))))
        pace = tuple(pace_per_day(by_app[app]) for app, _ in rows)
        out.append(Strip(sid, unit, labels, tuple(rows), tz, pace))
    return out


def chart(
    strips: Sequence[Strip],
    gaps: Iterable[tuple[Gap, str]],
    names: Mapping[str, str],
    apps: Sequence[str],
) -> str:
    """The chart as HTML; "" when no phone has a record with a time. gaps: the listed gaps, each
    with its dates in words. names: each phone's name by source id. apps: the order of the rows,
    the same on every phone. Phones whose records cover the same days share one line of dates."""
    if not strips:
        return ""
    listed = list(gaps)
    units = {sp.unit for sp in strips}
    # one scale for every phone, so two bars can be compared; a week and a day cannot
    peaks = {
        u: max(n for sp in strips if sp.unit == u for _, c in sp.rows for n in c) for u in units
    }
    out = []
    for i, sp in enumerate(strips):
        mine = [(g, words) for g, words in listed if g.series.source_id == sp.source_id]
        by = " by week" if len(units) > 1 and sp.unit == "week" else ""
        out.append(f"<p class='gap-ph' id='chart-{i}'>{q(names[sp.source_id])}{by}</p>")
        for j, (app, counts) in enumerate(sorted(sp.rows, key=lambda row: apps.index(row[0]))):
            # the drawing is named by the words beside it: a name in an attribute of its own
            # would stand there as Mabillon's word (core/report/record_names.py)
            out.append(
                f"<div class='gap-r'><span id='chart-{i}-{j}'>{q(app)}</span><svg class='gap-days' "
                f"viewBox='0 0 {UNIT * len(counts)} {HEIGHT}' preserveAspectRatio='none' "
                f"role='img' aria-labelledby='chart-{i}-{j} chart-{i}'>"
                f"{_bars(sp, app, counts, peaks[sp.unit], mine)}</svg></div>"
            )
        if i + 1 == len(strips) or strips[i + 1].labels != sp.labels:
            out.append(f"<div class='gap-r'><span></span>{_axis(sp)}</div>")
    return f"<div class='gap-chart'>{''.join(out)}</div>"


def title(strips: Sequence[Strip]) -> str:
    return f"Every {' or '.join(_units(strips))} on a chart"


def caption(strips: Sequence[Strip]) -> str:
    """What a bar and a shade stand for."""
    each = " or a ".join(_units(strips))
    return f"Messages and calls a {each}. A shaded stretch is a gap from the list."


def _units(strips: Sequence[Strip]) -> list[str]:
    """What a bar counts: a day on a phone of up to some months, a week on one of more."""
    return sorted({sp.unit for sp in strips})


def _bars(
    sp: Strip, app: str, counts: Sequence[int], peak: int, gaps: list[tuple[Gap, str]]
) -> str:
    """One app on one phone: its gaps as shaded stretches, a bar for each day with a record, and
    the day's number under the pointer."""
    bar = max(BAR, UNIT * len(counts) / THINNEST)
    years = sp.labels[0].year != sp.labels[-1].year
    shades, bars, numbers = [], [], []
    for g, words in gaps:
        if g.series.scope == "phone" or g.series.app == app:
            a, b = _place(g.before.local() or g.start, sp), _place(g.after.local() or g.end, sp)
            shades.append(
                f"<rect class='gap-shade' x='{a:.1f}' width='{b - a:.1f}' height='{HEIGHT}'>"
                f"<title>{e(words)}</title></rect>"
            )
    for i, n in enumerate(counts):
        if not n:
            continue
        high = max(SHORTEST, round(n * TALLEST / peak))
        bars.append(f"M{i * UNIT + (UNIT - bar) / 2:g} {HEIGHT}v-{high}h{bar:g}v{high}z")
        first = day(sp.labels[i], years)
        numbers.append(
            f"<rect x='{i * UNIT}' width='{UNIT}' height='{HEIGHT}'>"
            f"<title>{first if sp.unit == 'day' else f'Week of {first}'}: {n:,}</title></rect>"
        )
    return f"{''.join(shades)}<path d='{''.join(bars)}'/>{''.join(numbers)}"


def _place(t: datetime, sp: Strip) -> float:
    """Where a time falls on the phone's chart, in the drawing's units."""
    days = (t.date() - sp.labels[0]).days + (t.hour * 60 + t.minute) / (24 * 60)
    return UNIT * days / (1 if sp.unit == "day" else 7)


def _axis(sp: Strip) -> str:
    """The dates under the bars, as many as a phone has room for, each at its day."""
    unit = 1 if sp.unit == "day" else 7
    first, last = sp.labels[0], sp.labels[-1] + timedelta(days=unit - 1)
    whole = (last - first).days + 1
    out, end = [], 0.0
    for d, words in _dates(first, last):
        wide = CHARACTER * len(words)
        at = 100 * (d - first).days / whole
        middle = at + 50 * unit / whole
        if at + wide <= 100:
            left, x, anchor = at, at, "start"
        elif middle + wide / 2 <= 101:  # the last date, over its own day
            left, x, anchor = middle - wide / 2, middle, "middle"
        else:
            left, x, anchor = 100 - wide, 100, "end"
        if out and left < end + APART:
            continue
        out.append(f"<text x='{x:.1f}%' y='16' text-anchor='{anchor}'>{words}</text>")
        end = left + wide
    return f"<svg class='gap-axis' aria-hidden='true'>{''.join(out)}</svg>"


def _dates(first: date, last: date) -> list[tuple[date, str]]:
    """The days the axis may name, with their words: the first, then the 1st and the 15th of each
    month; on a longer chart every month, or every second, third or later one, as far apart as
    the names need; on one of years, the years. A year is given only when there are several."""
    several = first.year != last.year
    months, y, m = [], first.year, first.month
    while (y, m) <= (last.year, last.month):
        months.append(date(y, m, 1))
        y, m = (y, m + 1) if m < 12 else (y + 1, 1)
    if (last - first).days + 1 <= SHORT:
        halves = [d for x in months for d in (x, x.replace(day=15)) if first < d <= last]
        return [(d, day(d, several)) for d in (first, *halves)]
    named = [
        (d, MONTHS[d.month - 1] + (f" {d.year}" if several else "")) for d in (first, *months[1:])
    ]
    each = _apart(len(months), LONGEST + len(" 2026") * several)
    if each <= 6:
        return named[::each]
    every = _apart(last.year - first.year + 1, len("2026"))
    years = range(first.year + every, last.year + 1, every)
    return named[:1] + [(date(y, 1, 1), str(y)) for y in years]


def _apart(n: int, characters: int) -> int:
    """Every how many-th of n names in a row has room on a phone."""
    return math.ceil(n * (characters * CHARACTER + APART) / 100)
