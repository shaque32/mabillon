"""The records a claim lists because the AI gave no usable answer, held to the audit log.

Part of the citation tracer (read_words.py uses it); imports nothing from core/ or ui/. The log
names the records of each claim; the page and the report list the first ten, then say how many
are left.
"""

from __future__ import annotations

SHOWN = 10


def told(n: int) -> str:
    """The line above the list."""
    if n == 1:
        return (
            "The AI gave no usable answer to a question about 1 record for this claim, so the audit"
            " may have missed what it says. Read it yourself:"
        )
    return (
        f"The AI gave no usable answer to a question about {n} records for this claim, so the"
        " audit may have missed what they say. Read them yourself:"
    )


def more(n: int) -> list[str]:
    """The list's last line, when it does not hold every record."""
    left = n - SHOWN
    return [f"And {left} more, listed in the audit log's entry for this claim."] if left > 0 else []
