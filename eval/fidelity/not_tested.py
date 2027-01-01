"""Why a claim was not tested: the sentence the audit logged, held to the case's own rows.

The page and the report print it as logged (read_claim.py, read_report.py). It opens in one of four
ways. "No record was searched" is untrue of a claim whose checks ran and did not settle its words,
and of one whose typed words were searched and do not fit, since a call may hold them. The second
must say so, with the calls and the messages, and each call must be a call of the case and each
message one that holds words the claim quotes.

Part of the citation tracer; imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata

NOT_SET_UP = (
    "Not tested: Mabillon could not set up what to check for this claim, so no record was searched"
    " and the claim stays unproven."
)
MAYBE_SPOKEN = (
    "Not tested: the typed words Mabillon found do not fit this claim, but the words may have been"
    " said on a call, and a call log does not show what was said on it. So the claim stays"
    " unproven."
)
UNSETTLED = (
    "Not tested: Mabillon searched the records for this claim, but its checks do not settle the"
    " claim as it is worded. So the claim stays unproven."
)
ERRORED = (
    "Not tested: Mabillon hit an error of its own while it checked this claim, so it has no answer"
    " for it and the claim stays unproven. The other claims were checked as usual."
)
OPENINGS = (NOT_SET_UP, MAYBE_SPOKEN, UNSETTLED, ERRORED)
WHY = "Refused: "
_SEARCHED = "not tested, because "  # in each reason that a check's answer gave
_CALLED = "the words may have been said on a call"
# ids, which may hold spaces ("call:item2:Call Log!3")
_SOME = r"(?P<{0}>.+?)(?: and (?P<{0}_more>\d+) more)?"
_REASON = re.compile(
    rf"{_CALLED} the log holds that was, or may have been, in that time"
    rf" \({_SOME.format('calls')}\), and the typed words found \({_SOME.format('typed')}\) do not"
    r" fit the claim; the claim stays unproven(?=; |\.$| \(and \d+ more\)\.$)"
)
_NAMED = 3  # records the reason names before it counts the rest
# in double marks, or in single ones, where an apostrophe inside a word closes nothing
_QUOTED = re.compile(
    "[\"“”«»„]([^\"“”«»„]+)[\"“”«»„]|(?<!\\w)['‘‚‹]((?:[^'’›]|['’](?=\\w))+)['’›](?!\\w)"
)


# reasons that name words of the claim, each in straight marks
_WORDS = (
    "no check read these words of the claim: ",
    "a record falls in the minute that opens or closes the claim's time range, and these words may"
    " or may not include it: ",
    "a record falls in the day that opens or closes the claim's time range, and these words may or"
    " may not include it: ",
    "these words can mean more than one time range, and the checks do not give the same answer for"
    " each: ",
)
_NAMES = re.compile(rf"(?:{'|'.join(map(re.escape, _WORDS))})" r'((?:"[^"]+"(?:, (?="))?)+)')
_NO_TALK = re.compile(
    r"the claim says the two spoke on a call, and code finds no answered (?P<apps>.*?)call in that"
    r" time that it can tie to both of them"
)
_LONGER = re.compile(
    r'the claim gives a length of "(?P<said>[^"]+)", and a call up to a quarter longer may be what'
    r" it means: (?P<calls>[^();]+ \(\d+ s\)(?:, [^();]+ \(\d+ s\))*)(?=; |\.$)"
)
_HOW_LONG = re.compile(r"code does not read how long '([^']+)' may be")
_COUNTS = {
    w: n
    for n, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve".split()
    )
}
_YEAR = re.compile(r"\bthe year (\d{4}); not read(?![\w,])")
_HOURS = re.compile(r"(?P<n>[\w-]+?)(?P<half> and a half)?[ -]+(?:hours?|hrs?)", re.I)
_HALF = re.compile(r"(?:a )?half (?:of )?(?:an? )?hour|(?P<n>[\w-]+) hours? and a half", re.I)
_SPOKE = re.compile(
    r"\b(?:spoke|spoken|speak|talk|talks|talked|talking|speaking|convers\w+|discuss\w*)\b", re.I
)


def lead(logged: str) -> str:
    """The sentence a logged reason opens with, as the claim's page shows it."""
    return logged.partition(f" {WHY}")[0]


def _letters(text: str) -> str:
    """The letters and digits alone: how close a quote must be is the quote check's to say."""
    return "".join(x for x in unicodedata.normalize("NFKC", text).casefold() if x.isalnum())


def _hours(said: str) -> int | None:
    """The seconds in a length given in hours or halves of one."""
    if m := _HALF.fullmatch(said):
        n = _count(m["n"]) if m["n"] else 0
        return None if n is None else n * 3600 + 1800
    if m := _HOURS.fullmatch(said):
        n = _count(m["n"])
        return None if n is None else n * 3600 + (1800 if m["half"] else 0)
    return None


def _count(word: str) -> int | None:
    if word.casefold() in ("a", "an"):
        return 1
    return int(word) if word.isdigit() else _COUNTS.get(word.casefold())


def _own_words(claim: str) -> str:
    """The claim without the words it quotes, spaces and the shape of an apostrophe aside."""
    bare = _QUOTED.sub(" \x00 ", unicodedata.normalize("NFC", claim).replace("’", "'"))
    return " ".join(bare.split()).casefold()


def _year(own: str, why: str) -> list[str]:
    """A year too far off for its days to be counted, as the claim writes it."""
    bad = []
    if why.count("the year") != len(_YEAR.findall(why)):
        bad.append("names a year in a form the tracer does not know")
    for y in _YEAR.findall(why):
        if not re.search(rf"(?<!\d){y}(?!\d)", own):
            bad.append(f"{y} is no year of the claim's own")
        if 100 <= int(y) <= 9900:
            bad.append(f"{y} is a year that can be read")
    return bad


def _longer(c: sqlite3.Connection, own: str, why: str) -> list[str]:
    """A length in hours, and the calls named as up to a quarter longer than it."""
    bad: list[str] = []
    found = list(_LONGER.finditer(why))
    if why.count("up to a quarter longer") != len(found):
        bad.append("gives a longer call in a form the tracer does not know")
    for m in found:
        said = " ".join(m["said"].replace("’", "'").split()).casefold()
        if not re.search(rf"(?<!\w){re.escape(said)}(?!\w)", own):
            bad.append(f"{m['said']!r} is no word of the claim's own")
        low = _hours(said)
        if low is None:
            bad.append(f"{m['said']!r} is no length in hours the tracer reads")
            continue
        for i, n in re.findall(r"(?:^|, )([^();]+) \((\d+) s\)", m["calls"]):
            row = c.execute("SELECT duration_s FROM calls WHERE id = ?", (i,)).fetchone()
            if row is None or row[0] != int(n):
                bad.append(f"{i} is no call of {n} s in this case")
            elif not low + 60 <= row[0] <= low * 1.25:
                bad.append(f"{i} is not longer than {m['said']!r} by a quarter at most")
    return bad


def _unread(c: sqlite3.Connection, claim: str, why: str) -> list[str]:
    """What is wrong with the reasons that name words of the claim, or say that two spoke."""
    own, bad = _own_words(claim), []
    for m in _NAMES.finditer(why):
        for x in re.findall(r'"([^"]+)"', m[1]):
            said = " ".join(x.replace("’", "'").split()).casefold()
            if not re.search(rf"(?<!\w){re.escape(said)}(?!\w)", own):
                bad.append(f"{x!r} is no word of the claim's own")
    if len(re.findall(r"\bthese words\b", why)) != len(_NAMES.findall(why)):
        bad.append("names words of the claim in a form the tracer does not know")
    talk = _NO_TALK.search(why)
    if talk is None and "the two spoke" in why:
        bad.append("says that two spoke in a form the tracer does not know")
    if talk and not _SPOKE.search(own):
        bad.append("the claim does not say that two people spoke")
    for app in talk["apps"].strip().split(" or ") if talk and talk["apps"] else ():
        if app.casefold() not in {a.casefold() for (a,) in c.execute("SELECT app FROM calls")}:
            bad.append(f"no call of this case was on {app}")
    for x in _HOW_LONG.findall(why):
        if " ".join(x.split()).casefold() not in own:
            bad.append(f"{x!r} is no word of the claim's own")
    return bad + _year(own, why) + _longer(c, own, why)


def untrue(c: sqlite3.Connection, claim: str, logged: str) -> list[str]:
    """What is wrong with the sentence logged for this claim."""
    head, _, why = logged.partition(f" {WHY}")
    if head not in OPENINGS:
        return [f"opens in words the tracer does not know: {head[:80]}"]
    if head == ERRORED:
        named = re.fullmatch(r"the code stopped with (?:\w+Error|error|\w+Exception)\.", why)
        return [] if named else ["does not name the kind of the error, or says more than that"]
    if (head == MAYBE_SPOKEN) != why.startswith(_CALLED):
        return ["its first sentence and its reason do not say the same"]
    if (head == NOT_SET_UP) == (_SEARCHED in why) and head != MAYBE_SPOKEN:
        return ["its first sentence is wrong on whether the records were searched"]
    if head == UNSETTLED and _SEARCHED not in why.split("; ")[0]:
        return ["the reason that a check's answer gave is not first"]
    if head != MAYBE_SPOKEN:
        late = ["the reason that a call may hold the words is not first"] if _CALLED in why else []
        return late + _unread(c, claim, why)
    m = _REASON.match(why)
    if m is None:
        return ["gives the calls and the words found in a form the tracer does not know"]
    bad: list[str] = []
    for part in ("calls", "typed"):
        ids = m[part].split(", ")
        if len(set(ids)) != len(ids) or (len(ids) != _NAMED if m[f"{part}_more"] else len(ids) > 3):
            bad.append(f"names {len(ids)} records before it counts the rest")
    calls = "SELECT 1 FROM calls WHERE id = ?"
    bad += [
        f"{x} is no call of this case"
        for x in m["calls"].split(", ")
        if c.execute(calls, (x,)).fetchone() is None
    ]
    quotes = [q for a, b in _QUOTED.findall(claim) if (q := _letters(a or b))]
    for x in m["typed"].split(", "):
        row = c.execute("SELECT body FROM messages WHERE id = ?", (x,)).fetchone()
        if row is None:
            bad.append(f"{x} is no message of this case")
        elif not any(q in _letters(row[0] or "") for q in quotes):
            bad.append(f"{x} holds none of the words the claim quotes")
    return bad
