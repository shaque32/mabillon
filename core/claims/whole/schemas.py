"""What each answer of the whole-document reader must look like, as the API is told it.

The keys stand in the order the prompts' examples have them: Claude 5.5 writes them in that order
and cannot go back to one it has passed (Anthropic's documentation, read 2026-12-30). The same page
allows 24 optional keys and 16 choices between two forms; no schema here has more than 13 and 5."""

from __future__ import annotations

from typing import Any

from core.claims.whole.answer import GIVES
from core.contracts import ClaimType

_TEXT = {"type": "string"}
_NUMBER = {"type": "integer"}
_NUMBERS = {"type": "array", "items": _NUMBER}


def _object(optional: dict[str, Any] | None = None, **required: Any) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {**required, **(optional or {})},
        "required": list(required),
        "additionalProperties": False,
    }


def _list(item: dict[str, Any]) -> dict[str, Any]:
    return {"type": "array", "items": item}


_KIND = {"type": "string", "enum": [t.value for t in ClaimType]}
_PLACE = {"at": _TEXT, "words": _TEXT, "gives": {"type": "string", "enum": list(GIVES)}}
_PLACES = _list(_object(**_PLACE))
_OPEN = _list(_object(s=_NUMBERS, what=_TEXT))
_APART = _list(_object(s=_NUMBERS, why=_TEXT))
_ADD = _list(_object(s=_NUMBERS, type=_KIND, text=_TEXT, **{"from": _PLACES}))
_FIX = _list(
    _object({"type": _KIND, "text": _TEXT, "s": _NUMBERS, "from": _PLACES}, n=_NUMBER, why=_TEXT)
)
_OUT = _list(_object(n=_NUMBER, why=_TEXT))
_MARKS = _list(_object(mark=_TEXT, **{"is": _TEXT}))


def _entries(first: dict[str, Any] | None = None, **optional: Any) -> dict[str, Any]:
    return _list(_object(optional, p=_TEXT, **(first or {})))


SCHEMAS: dict[str, dict[str, Any]] = {
    "write": _object(
        places=_list(_object(id=_TEXT, **_PLACE)),
        entries=_entries(
            claims=_list(
                _object(
                    s=_NUMBERS,
                    type=_KIND,
                    text=_TEXT,
                    **{"from": _list({"anyOf": [_TEXT, _object(**_PLACE)]})},
                )
            ),
            apart={"anyOf": [_TEXT, _APART]},
            open=_OPEN,
        ),
    ),
    "facts": _object(entries=_entries(marks=_MARKS, ok=_NUMBERS, fix=_FIX, out=_OUT, open=_OPEN)),
    "gaps": _object(
        entries=_entries(
            {"read": {"anyOf": [_TEXT, _list(_object(s=_NUMBER, facts=_TEXT))]}},
            fix=_FIX,
            add=_ADD,
            open=_OPEN,
        )
    ),
    "check": _object(
        entries=_entries(
            marks=_MARKS, ok=_NUMBERS, fix=_FIX, out=_OUT, add=_ADD, open=_OPEN, apart=_APART
        )
    ),
    "alone": _object(unclear=_list(_object(n=_NUMBER, what=_TEXT))),
}
