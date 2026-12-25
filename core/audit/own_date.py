"""Whether a date a claim writes is the date of the act its checks test.

A date can belong to something else in the sentence: "after the date of June 2, 2026", "on the
phone seized on June 2, 2026", "sent DIAZ pictures he took on June 2, 2026". Read as the act's
own day, such a date passes a message of June 2 or contradicts one of June 5, and neither is
what the claim says.

So a date is read only when the whole claim, from its first word to its last, is one of the
plain sentences `plain_sentence.py` writes out, which tell one act and hold one date (the
overseer's rule, 2026-12-25). Any other claim leaves the date unread: no check tests it and the
claim stays Unproven. The text is the claim with its quoted words blanked, same length, so a
message's own words never count.
"""

from __future__ import annotations

from core.audit import plain_sentence


def another_acts_date(
    text: str, start: int, end: int, *, open_end: bool = False, ranged: bool = False
) -> str | None:
    """The words that keep the date at [start, end) from being read as the claim's one act's, or
    None when the claim is a plain sentence about that act. `open_end` is a range the claim
    leaves open ("before March 3"); `ranged` one it writes with both ends, which [start, end)
    holds ("March 18 and March 22")."""
    kind = "openday" if open_end else "range" if ranged else "date"
    return plain_sentence.unread(text, plain_sentence.tokens(text, (start, end, kind)))


__all__ = ("another_acts_date",)
