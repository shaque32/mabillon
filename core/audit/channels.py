"""How an assumption's channels are read and named."""

from __future__ import annotations

from collections.abc import Iterable

from core.contracts import MessageService

SERVICES = frozenset(s.value for s in MessageService)


def any_service(channels: Iterable[str]) -> bool:
    """True when the channels name an app beside every phone message service: the claim's
    "text message" on an app called "SMS" or "iMessage" may be stored as any of the four
    (filler 44, `LocalAssumptionFiller._texts_by_any_service`)."""
    given = {c.strip() for c in channels}
    return SERVICES < given


def named_channels(channels: Iterable[str]) -> list[str]:
    """The channels as the claim names them: the app alone where the services beside it only say
    that any of them will do."""
    given = list(channels)
    return [c for c in given if c.strip() not in SERVICES] if any_service(given) else given
