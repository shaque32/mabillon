"""The app's icons: small stroke drawings, written into the page as inline SVG.

The page's security rule allows no image request (img-src 'none'), so an icon is never an <img>,
a url() or a data: image: `icon(name)` returns an <svg> element whose paths are in this module.
An icon takes its color from the text around it (stroke: currentColor) and its size and stroke
from the `.i` rule in ui/theme.py. Every icon is decoration beside words that already say the
same thing, so each is hidden from screen readers (aria-hidden) and no meaning rests on one.

All are drawn on a 24 by 24 grid with round caps and joins, one weight, no fills.
"""

from __future__ import annotations

# name -> the drawing's elements, on a 24x24 grid
ICONS: dict[str, str] = {
    # arrows and chevrons
    "back": "<path d='M19 12H5M11 18l-6-6 6-6'/>",
    "forward": "<path d='M5 12h14M13 6l6 6-6 6'/>",
    "left": "<path d='M15 18l-6-6 6-6'/>",
    "right": "<path d='M9 18l6-6-6-6'/>",
    "down": "<path d='M6 9l6 6 6-6'/>",
    "arrow-up": "<path d='M12 19V5M6 11l6-6 6 6'/>",
    "arrow-down": "<path d='M12 5v14M6 13l6 6 6-6'/>",
    "sent": "<path d='M7 17L17 7M8 7h9v9'/>",
    "received": "<path d='M17 7L7 17M16 17H7V8'/>",
    # things
    "doc": (
        "<path d='M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5M9 13h6"
        "M9 17h6'/>"
    ),
    "book": (
        "<path d='M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5zM4 20.5A2.5 2.5 0 0 0 "
        "6.5 23H20'/>"
    ),
    "chat": "<path d='M20 15a2 2 0 0 1-2 2H8l-4 4V6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2z'/>",
    "table": (
        "<rect x='3.5' y='4' width='17' height='16' rx='2.5'/>"
        "<path d='M3.5 9.5h17M3.5 14.5h17M9.5 4v16'/>"
    ),
    "list": "<path d='M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01'/>",
    "phone": "<rect x='6.5' y='2.5' width='11' height='19' rx='2.5'/><path d='M11 18h2'/>",
    "calendar": (
        "<rect x='4' y='5' width='16' height='16' rx='2.5'/><path d='M4 10h16M9 3v4M15 3v4'/>"
    ),
    "hash": "<path d='M5 9h15M4 15h15M10 4L8 20M16 4l-2 16'/>",
    "key": "<circle cx='8' cy='15' r='4.5'/><path d='M11.3 11.7L20 3M16 7l3 3M13.5 9.5l2 2'/>",
    "lock": (
        "<rect x='4' y='11' width='16' height='10' rx='2.5'/><path d='M8 11V7.5a4 4 0 0 1 8 0V11'/>"
    ),
    "unlock": (
        "<rect x='4' y='11' width='16' height='10' rx='2.5'/>"
        "<path d='M8 11V7.5a4 4 0 0 1 7.6-1.7'/>"
    ),
    "computer": (
        "<rect x='6' y='6' width='12' height='12' rx='2'/>"
        "<path d='M9.5 2.5V6M14.5 2.5V6M9.5 18v3.5M14.5 18v3.5M2.5 9.5H6M2.5 14.5H6M18 9.5h3.5"
        "M18 14.5h3.5'/>"
    ),
    "user": (
        "<path d='M19 21v-1.5a4.5 4.5 0 0 0-4.5-4.5h-5A4.5 4.5 0 0 0 5 19.5V21'/>"
        "<circle cx='12' cy='7.5' r='4'/>"
    ),
    "flask": (
        "<path d='M9 3h6M10 3v6.2L4.7 18a2 2 0 0 0 1.7 3h11.2a2 2 0 0 0 1.7-3L14 9.2V3"
        "M7.6 14h8.8'/>"
    ),
    "flag": "<path d='M5 21V4M5 4h11l-1.5 4L16 12H5'/>",
    "pin": (
        "<path d='M12 17v5M9 10.8a2 2 0 0 1-1.1 1.8l-1.8.9A2 2 0 0 0 5 15.2V16a1 1 0 0 0 1 1h12"
        "a1 1 0 0 0 1-1v-.8a2 2 0 0 0-1.1-1.8l-1.8-.9a2 2 0 0 1-1.1-1.7V7a1 1 0 0 1 1-1 2 2 0 0 0 "
        "0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z'/>"
    ),
    "eye": (
        "<path d='M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z'/>"
        "<circle cx='12' cy='12' r='2.8'/>"
    ),
    "spark": (
        "<path d='M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 16l.8 2.2L22 19"
        "l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z'/>"
    ),
    "pen": "<path d='M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4'/>",
    "search": "<circle cx='10.5' cy='10.5' r='6'/><path d='M15 15l5 5'/>",
    "plus": "<path d='M12 5v14M5 12h14'/>",
    "check": "<path d='M5 12.5l4.5 4.5L19 7.5'/>",
    "save": "<path d='M12 4v11M7 10.5l5 5 5-5M5 20h14'/>",
    "code": "<path d='M8.5 7.5L4 12l4.5 4.5M15.5 7.5L20 12l-4.5 4.5'/>",
    "warn": "<path d='M12 4L2.8 19.5h18.4zM12 10v4.5M12 17.2h.01'/>",
    # marks in a ring
    "ring": "<circle cx='12' cy='12' r='9'/>",
    "info": "<circle cx='12' cy='12' r='9'/><path d='M12 16v-4.5M12 8h.01'/>",
    "help": (
        "<circle cx='12' cy='12' r='9'/>"
        "<path d='M9.4 9.3a2.7 2.7 0 0 1 5.2 1c0 1.8-2.6 2.2-2.6 3.9M12 17.2h.01'/>"
    ),
    "x-ring": "<circle cx='12' cy='12' r='9'/><path d='M9 9l6 6M15 9l-6 6'/>",
    "check-ring": "<circle cx='12' cy='12' r='9'/><path d='M8 12.3l2.7 2.7L16 9.5'/>",
}


def icon(name: str) -> str:
    """The named icon as an inline <svg class='i'>. An unknown name is a KeyError, so a typo
    fails a test instead of drawing nothing."""
    return f"<svg class='i' viewBox='0 0 24 24' aria-hidden='true'>{ICONS[name]}</svg>"
