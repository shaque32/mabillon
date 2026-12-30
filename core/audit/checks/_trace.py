"""How one check run used its window and the zones it read: the phone-zone hold
(core/audit/zone_hold.py) judges the same check with the window read in many zones, and an
earlier run gives the outcome of a later one only where the later one would run the same way.

A traced run gets window ends that note every value they are compared with, and zone names
(the window's zone and each phone's zone) that note every use. A check is a deterministic
function of the database, its assumption and these values. If every use of a window end is a
comparison, and every comparison gives the same answer for another window, the other run takes
the same path through the same code and so gives the same outcome and records. So a run is
judged by where each window end falls among the values it was compared with (two positions per
end), and the zones by whether they were used at all.

Uses that are not comparisons (arithmetic, a local date, a hash) mark the run as one whose
outcome may depend on the exact window, and it then stands only for itself. The one exception
is code registered with `text_only`: functions whose return is only words in the result's
detail or "searched" line (the window as written, the phone's local time of a record, a note
that two zones differ), never its outcome or records.

Nothing here changes what a check computes: each traced value answers exactly as the plain one.
"""

from __future__ import annotations

import bisect
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from types import CodeType
from typing import Any

_ACTIVE: ContextVar[Trace | None] = ContextVar("check_trace", default=None)
_TEXT_ONLY: set[CodeType] = set()
_DEPTH = 40  # frames read to find text-only code above a use


def text_only[F: Callable[..., Any]](fn: F) -> F:
    """Mark a function whose return is only words for a result's detail or searched line: a
    window end or a zone it uses never moves the outcome."""
    _TEXT_ONLY.add(fn.__code__)
    return fn


def _in_text() -> bool:
    f = sys._getframe(2)  # noqa: SLF001  (the caller of the hook)
    for _ in range(_DEPTH):
        if f is None:
            return False
        if f.f_code in _TEXT_ONLY:
            return True
        f = f.f_back
    return False


class Trace:
    """What one run did with its window ends and zones."""

    def __init__(self) -> None:
        self.seen: dict[str, set[datetime]] = {"start": set(), "end": set()}
        self.texts: dict[tuple[str, str], set[str]] = {}  # (end, strftime format) -> compared
        self.both: set[tuple[str, str, str]] = set()  # (end, comparison, end)
        self.window_used = False  # an end used other than by comparison, outside text-only code
        self.zone_used = False  # a zone name used outside text-only code

    def live(self) -> bool:
        return _ACTIVE.get() is self

    def used(self, *, zone: bool) -> None:
        if self.live() and not _in_text():
            if zone:
                self.zone_used = True
            else:
                self.window_used = True

    @contextmanager
    def on(self) -> Iterator[None]:
        token = _ACTIVE.set(self)
        try:
            yield
        finally:
            _ACTIVE.reset(token)

    def shape(self) -> Shape | None:
        """What a later window must give alike to run the same way; None when this run stands
        only for itself."""
        if self.window_used:
            return None
        return Shape(
            tuple(sorted(self.seen["start"])),
            tuple(sorted(self.seen["end"])),
            tuple(sorted((k, tuple(sorted(v))) for k, v in self.texts.items())),
            tuple(sorted(self.both)),
        )


@contextmanager
def paused() -> Iterator[None]:
    """No trace notes anything inside: for plumbing that reads the case (a cache), not the
    check's own use of its window."""
    token = _ACTIVE.set(None)
    try:
        yield
    finally:
        _ACTIVE.reset(token)


def tracing() -> Trace | None:
    return _ACTIVE.get()


class Shape:
    """The comparisons one run made: sorted values each end was compared with, the strings
    its formatted ends were compared with, and comparisons of one end with the other."""

    def __init__(
        self,
        start: tuple[datetime, ...],
        end: tuple[datetime, ...],
        texts: tuple[tuple[tuple[str, str], tuple[str, ...]], ...],
        both: tuple[tuple[str, str, str], ...],
    ) -> None:
        self.start, self.end, self.texts, self.both = start, end, texts, both
        self.sig = (start, end, texts, both)

    def key(self, start: datetime, end: datetime) -> tuple:
        """Where each end of a window falls among the values: equal keys answer every
        comparison of the run alike."""
        ends = {"start": start, "end": end}
        out: list[object] = [
            (bisect.bisect_left(self.start, start), bisect.bisect_right(self.start, start)),
            (bisect.bisect_left(self.end, end), bisect.bisect_right(self.end, end)),
        ]
        for (which, fmt), values in self.texts:
            s = ends[which].strftime(fmt)
            out.append((bisect.bisect_left(values, s), bisect.bisect_right(values, s)))
        for a, op, b in self.both:
            out.append(getattr(ends[a], op)(ends[b]))
        return tuple(out)


# ---------------------------------------------------------------- a traced window end


def _plain(x: End) -> tuple[datetime, Trace, str]:
    return object.__getattribute__(x, "_tb")


def _compare(x: End, other: object, op: str) -> Any:
    plain, trace, which = _plain(x)
    if isinstance(other, End):
        o_plain, o_trace, o_which = _plain(other)
        if o_trace is trace and trace.live():
            trace.both.add((which, op, o_which))
        elif trace.live():
            trace.used(zone=False)
        other = o_plain
    elif type(other) is datetime and other.tzinfo is not None:
        if trace.live():
            trace.seen[which].add(other)
    else:
        trace.used(zone=False)
    return getattr(plain, op)(other)


def _other_use(x: End, name: str, *args: Any) -> Any:
    plain, trace, _which = _plain(x)
    trace.used(zone=False)
    return getattr(plain, name)(*args)


class End(datetime):
    """A window end that notes its comparisons and every other use; answers as `plain`."""

    def __new__(cls, plain: datetime, trace: Trace, which: str) -> End:
        x = datetime.__new__(
            cls,
            plain.year,
            plain.month,
            plain.day,
            plain.hour,
            plain.minute,
            plain.second,
            plain.microsecond,
            plain.tzinfo,
            fold=plain.fold,
        )
        object.__setattr__(x, "_tb", (plain, trace, which))
        return x

    def __getattribute__(self, name: str) -> Any:
        if name == "_tb":
            return object.__getattribute__(self, name)
        plain, trace, which = _plain(self)
        if name == "strftime" and trace.live():

            def strftime(fmt: str) -> str:
                return Text(plain.strftime(fmt), trace, (which, fmt))

            return strftime
        trace.used(zone=False)
        return getattr(plain, name)

    def __lt__(self, o: object) -> Any:
        return _compare(self, o, "__lt__")

    def __le__(self, o: object) -> Any:
        return _compare(self, o, "__le__")

    def __gt__(self, o: object) -> Any:
        return _compare(self, o, "__gt__")

    def __ge__(self, o: object) -> Any:
        return _compare(self, o, "__ge__")

    def __eq__(self, o: object) -> Any:
        return _compare(self, o, "__eq__")

    def __ne__(self, o: object) -> Any:
        return _compare(self, o, "__ne__")

    def __hash__(self) -> int:
        return _other_use(self, "__hash__")

    def __add__(self, o: Any) -> Any:
        return _other_use(self, "__add__", o)

    def __radd__(self, o: Any) -> Any:
        return _other_use(self, "__radd__", o)

    def __sub__(self, o: Any) -> Any:
        return _other_use(self, "__sub__", _plain(o)[0] if isinstance(o, End) else o)

    def __rsub__(self, o: Any) -> Any:
        return _other_use(self, "__rsub__", o)

    def __format__(self, spec: str) -> str:
        return _other_use(self, "__format__", spec)

    def __str__(self) -> str:
        return _other_use(self, "__str__")

    def __repr__(self) -> str:
        return _other_use(self, "__repr__")

    def __reduce__(self) -> Any:
        return _other_use(self, "__reduce__")

    def __reduce_ex__(self, protocol: Any) -> Any:
        return _other_use(self, "__reduce_ex__", protocol)

    def __copy__(self) -> datetime:
        _other_use(self, "__reduce__")
        return _plain(self)[0]

    def __deepcopy__(self, memo: Any) -> datetime:
        _other_use(self, "__reduce__")
        return _plain(self)[0]


# ---------------------------------------------------------------- traced text and zone names


def _text_plain(x: str) -> tuple[str, Trace, tuple[str, str] | None]:
    return object.__getattribute__(x, "_tt")


def _text_compare(x: str, other: object, op: str) -> Any:
    plain, trace, where = _text_plain(x)
    if where is not None and type(other) is str:
        if trace.live():
            trace.texts.setdefault(where, set()).add(other)
    else:
        trace.used(zone=where is None)
    if isinstance(other, Text | Zone):
        other = _text_plain(other)[0]
    return getattr(plain, op)(other)


def _text_use(x: str, name: str, *args: Any) -> Any:
    plain, trace, where = _text_plain(x)
    trace.used(zone=where is None)
    return getattr(plain, name)(*args)


class _Str(str):
    """A string that notes every use; `where` None for a zone name, else (end, format) for a
    window end written by strftime, whose comparisons with plain strings are noted."""

    def __new__(cls, plain: str, trace: Trace, where: tuple[str, str] | None) -> _Str:
        x = str.__new__(cls, plain)
        object.__setattr__(x, "_tt", (str.__str__(plain), trace, where))
        return x

    def __getattribute__(self, name: str) -> Any:
        if name == "_tt":
            return object.__getattribute__(self, name)
        return _text_use(self, "__getattribute__", name)

    def __lt__(self, o: object) -> Any:
        return _text_compare(self, o, "__lt__")

    def __le__(self, o: object) -> Any:
        return _text_compare(self, o, "__le__")

    def __gt__(self, o: object) -> Any:
        return _text_compare(self, o, "__gt__")

    def __ge__(self, o: object) -> Any:
        return _text_compare(self, o, "__ge__")

    def __eq__(self, o: object) -> Any:
        return _text_compare(self, o, "__eq__")

    def __ne__(self, o: object) -> Any:
        return _text_compare(self, o, "__ne__")

    def __hash__(self) -> int:
        return _text_use(self, "__hash__")

    def __format__(self, spec: str) -> str:
        return _text_use(self, "__format__", spec)

    def __str__(self) -> str:
        return _text_use(self, "__str__")

    def __repr__(self) -> str:
        return _text_use(self, "__repr__")

    def __add__(self, o: Any) -> Any:
        return _text_use(self, "__add__", o)

    def __radd__(self, o: Any) -> Any:
        _text_use(self, "__len__")
        return o + _text_plain(self)[0]

    def __mod__(self, o: Any) -> Any:
        return _text_use(self, "__mod__", o)

    def __rmod__(self, o: Any) -> Any:
        _text_use(self, "__len__")
        return o % _text_plain(self)[0]

    def __mul__(self, o: Any) -> Any:
        return _text_use(self, "__mul__", o)

    def __rmul__(self, o: Any) -> Any:
        return _text_use(self, "__rmul__", o)

    def __contains__(self, o: object) -> bool:
        return _text_use(self, "__contains__", o)

    def __getitem__(self, i: Any) -> Any:
        return _text_use(self, "__getitem__", i)

    def __iter__(self) -> Iterator[str]:
        return _text_use(self, "__iter__")

    def __len__(self) -> int:
        return _text_use(self, "__len__")

    def __bool__(self) -> bool:
        return bool(_text_use(self, "__len__"))

    def __reduce__(self) -> Any:
        return _text_use(self, "__reduce__")

    def __reduce_ex__(self, protocol: Any) -> Any:
        return _text_use(self, "__reduce_ex__", protocol)

    def __copy__(self) -> str:
        return _text_use(self, "__str__")

    def __deepcopy__(self, memo: Any) -> str:
        return _text_use(self, "__str__")


class Text(_Str):
    """A window end as strftime wrote it."""


class Zone(_Str):
    """A zone name: the window's own, a phone's, or the zone every phone reads as."""

    def __new__(cls, plain: str, trace: Trace, where: None = None) -> Zone:
        return super().__new__(cls, plain, trace, where)  # type: ignore[return-value]


def traced_window_values(
    start: datetime, end: datetime, tz: str, trace: Trace
) -> dict[str, object]:
    """The fields of a traced copy of a window."""
    return {
        "start_utc": End(start, trace, "start"),
        "end_utc": End(end, trace, "end"),
        "tz": Zone(tz, trace),
    }
