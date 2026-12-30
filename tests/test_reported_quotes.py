"""Every quote and message that a review of #401 reported as wrongly found or wrongly not found,
in the order of the reviews. The product and the citation tracer each read the same pairs, so a
later change that brings one of them back fails here. A pair that #401 left as it was before is
marked OPEN with the kind the changelog lists it under, and fails here the day it changes. All
data is synthetic."""

from __future__ import annotations

import re
from typing import NamedTuple

import pytest

from core.restore.match import Body, Index, find, find_every
from core.selection import picks
from tests.test_fidelity_numbers import _differ


class Pair(NamedTuple):
    line: str
    messages: tuple[str, ...]
    holds: tuple[int, ...] = ()  # the messages that hold the line, by their place
    shown: bool = True  # if none does, whether the first is shown as the same but for a number
    open: str = ""  # where the changelog lists it, if it is read the other way for now


def no(line: str, *messages: str) -> Pair:
    """No message holds the line; the first one does but for a number, so it is shown."""
    return Pair(line, messages)


def yes(line: str, *messages: str) -> Pair:
    """The first message alone holds the line."""
    return Pair(line, messages, (0,))


def later(kind: str, pair: Pair) -> Pair:
    return pair._replace(open=kind)


QUOTES = "Open in 2026-12-30-quotes-exhibits-timeline.md: "
CUT_SHORT = "Open in 2026-12-29-numbers-cut-short.md: "
GROUPS = QUOTES + "a quote that leaves out whole groups of a long amount or id"
TIME_AFTER = QUOTES + "the message is not shown where the exhibit prints a time after the words"
BETWEEN = QUOTES + "a time and a date after 'and' are read as a mixed number"
HOURS = QUOTES + "a time zone written '+1' or 'Z' is not read as part of a label's time"
LONG_FRONT = QUOTES + "a number that long in front of the last words is not compared"
BESIDE = CUT_SHORT + "a short number cut beside a phone number or a date"
RANGE = CUT_SHORT + "one side of a range of amounts of seven digits or more"
POINT = CUT_SHORT + "seven digits up to a decimal point or from behind one"
FULL_STOP = CUT_SHORT + "the last words of a line that opens with a number and a full stop"
TWO = CUT_SHORT + "read as two numbers or none, as before"
SLASH = CUT_SHORT + "decimals joined by a slash are read as two"
FRACTION = CUT_SHORT + "a range like a phone number before a fraction is read as two"
DATE = CUT_SHORT + "after a word of time a fraction may be a date"
SPLIT = CUT_SHORT + "two numbers with only a full stop or a comma between them"
BRACKET = CUT_SHORT + "a phone number with a bracket in front behind a country code"
LINES = CUT_SHORT + "a numbered line where a message opens with another number"

NBSP, NARROW, THIN = "\u00a0", "\u202f", "\u2009"

REVIEWS: dict[str, tuple[Pair, ...]] = {
    "inline comments, 12-29": (
        no("grab 2", "grab 2\uff0e5 kilos"),
        no("500 to the lot", "bring \uff04500 to the lot"),
        no("he took 50", "he took 50\uff05 of it"),
        no("he is 5", "he is 5\u203210 tall"),
        no("he is 20", "he is 20\u200b.5 kilos over"),
        no("500 to the lot", "bring $ 500 to the lot"),
        no("500 to the lot", "bring \u20ac 500 to the lot"),
        no("500 to the lot", "bring $500 to the lot"),
        yes("be here at 8", "be here at 8 3/16"),
        no("Tell him this: bring $500 to the lot", "bring \u20ac500 to the lot"),
        no("nuzhno 2", "\u043d\u0443\u0436\u043d\u043e 2,5 \u043a\u0438\u043b\u043e"),
        no("1 kilo ok", "bring \u00bd-1 kilo ok"),
        no("we want \u00bd", "we want \u00bd-1 kilo"),
        no("6 kilos", "bring 5-6 kilos ok"),
        yes("$ 200 for gas", "he paid 500\n$ 200 for gas"),
        yes("$ 20 back", "he paid 500 $ 20 back"),
        yes("5 more minutes", "ok ,5 more minutes"),
        no("500 for the car: call me tomorrow", "$500 for the car: call me tomorrow"),
        *(yes(f"be here {w} 8", f"be here {w} 8 1/4") for w in ("@", "around", "from", "til")),
        yes("be here at about 8", "be here at about 8 1/4"),
        no("we need 2", "we need 2 3/5 kilos"),
        no("we need 2", "we need 2 1/16 oz"),
        no("we need 2", "we need 2 7/10 grams"),
        no("500 to the lot", "bring $  500 to the lot"),
        no("he took 50", "he took 50  % of it"),
        yes("be there at 8", "be there at 8\u20142 cars are coming"),
        no("paid \u0662", "paid \u0662\u066b\u0665 now"),
        later(TIME_AFTER, no("bring $500 to the lot 8:03 PM", "bring \u20ac500 to the lot")),
        yes("be here at 8", "be here at 8 1/4 in the morning"),
        yes("be here at 8", "be here at 8 1/4 with him"),
        yes("be here at 8", "be here at  8 1/4"),
        no("send me,2", "send me,2 1/2 kilos"),
        no("1/2 kilos please", "need:2 1/2 kilos please"),
        no("he took 2 1/2", "he took 2 1/2% of it"),
        no("he took 2\u00bd", "he took 2\u00bd% of it"),
        no("he took \u00bd", "he took \u00bd % of it"),
        no("he took 2 1/2", "he took 2 1/2\u20ac of it"),
        no("he owes $ 2", "he owes $ 2 1/2 million"),
        no("1/2 million now", "he owes $ 2 1/2 million now"),
        no("\u00bd million now", "$ \u00bd million now"),
        *(
            no("we want about 2", f"we want about 2 1/2 {unit}")
            for unit in ("thousand", "quarts", "pills", "blocks", "hundred", "% of it")
        ),
        no("he will pay 500", "he will pay 500 \u200f\u20aa now"),
        no("500 to the lot", "bring $\u200e500 to the lot"),
        yes("table 5", "table 5\u20281/2 kilo of it"),
        yes("see you monday 8", "see you monday 8 1/4"),
        yes(
            "\u043f\u0440\u0438\u0434\u0438 \u0432 8", "\u043f\u0440\u0438\u0434\u0438 \u0432 8 1/2"
        ),
        later(BETWEEN, yes("see you between 7 and 8", "see you between 7 and 8 1/4")),
        no("he is 5", "he is 5`10"),
        no("he paid 5", "he paid 5`000 now"),
        no("he took \u0665\u0660", "he took \u0665\u0660\u066a of it"),
        no("we need 1,500", "we need 1,500 \u00bd pills"),
        no("we need 1,500", "we need 1,500 1/2 pills"),
        no("500 for the car: call me now", "$500 for the car: call me now", "ok call me now"),
        yes("be here at 5pm", "be here at 5pm.2 of us are coming"),
        yes("2 of us are coming", "be here at 5pm.2 of us are coming"),
        yes("bring 2kg", "bring 2kg,3kg of flour"),
        yes("meet on the 5th", "meet on the 5th,2 cars"),
        no("Petrov: 500 to the lot", "$500 to the lot"),
        no("Boris: nuzhno 2", "\u043d\u0443\u0436\u043d\u043e 2,5 \u043a\u0438\u043b\u043e"),
        yes("5pm at the lot", "meet tmrw -5pm at the lot"),
        yes("5 kilos of flour", "list:\n-5 kilos of flour\n-6 bags"),
        no(
            "\u043d\u0443\u0436\u043d\u043e \u043e\u043a\u043e\u043b\u043e 2",
            "\u043d\u0443\u0436\u043d\u043e \u043e\u043a\u043e\u043b\u043e 2 1/2 "
            "\u043a\u0438\u043b\u043e",
        ),
        no(
            "\u043f\u0440\u0438\u0435\u0434\u0443 \u043d\u0430 2",
            "\u043f\u0440\u0438\u0435\u0434\u0443 \u043d\u0430 2 1/2 \u0447\u0430\u0441\u0430",
        ),
        no(
            "nuzhno okolo 2",
            "\u043d\u0443\u0436\u043d\u043e \u043e\u043a\u043e\u043b\u043e 2 1/2 \u043a\u0433",
        ),
        no("\u043d\u0443\u0436\u043d\u043e 2", "\u043d\u0443\u0436\u043d\u043e 2 3/5 \u043a\u0433"),
        yes("6 bags of flour", "get:\n -5 kilos of rice\n -6 bags of flour"),
        yes("5 kilos of rice", "-5 kilos of rice\n\n-6 bags of flour"),
        no("he is 5", "he is 5\u00b410 tall"),
        no("he paid 5", "he paid 5\u00b4000 now"),
        yes("Petrov: 500 to the lot", "500 to the lot", "$500 to the lot"),
        yes("see you 12/25", "see you 12/25,2 of us are coming"),
        yes("be here at 5:30", "be here at 5:30.2 of us are coming"),
        yes("bring 2", "bring 2,3,4 or 5"),
        yes("call 555-1234", "call 555-1234,2 of us are here"),
        yes("call 212-555-0199", "call 212-555-0199,212-555-0133"),
        yes("call 5551234", "call 5551234,5559876"),
        yes("the code is 4821", "the code is 4821,3390 is old"),
        yes("moved 2026-12-25", "moved 2026-12-25,2 of us are here"),
        no("\"'nuzhno 2'.\"", "\u043d\u0443\u0436\u043d\u043e 2,5"),
        no("I owe 900-1200", "I owe 900-1200.50"),
        no("bring $500-1000", "bring $500-1000.50"),
        no("bring 500-1000", "bring 500-1000,50 euros"),
        later(FRACTION, no("take 100-1200", "take 100-1200 1/2 kilos")),
        no("send 0", "send 0,0345 btc"),
        no("send 1", "send 1,2345 btc"),
        no("pay 1234", "pay 1234,567 kg"),
        no("need 2", "need 2,5/3,5 kilos"),
        yes("call 555-1234", "call 555-1234 1/2 hour before you come"),
        yes("1/2 hour before you come", "call 555-1234 1/2 hour before you come"),
        yes("call 555-1234", "call 555-1234 1/4 at noon"),
        no("4 kilos", "3/4 kilos"),
        no("fetch 2", "fetch 2,5/3,5 kilos"),
        later(SLASH, no("3,5 kilos", "fetch 2,5/3,5 kilos")),
        later(SLASH, no("fetch 2,5", "fetch 2,5/3,5 kilos")),
        later(SLASH, no("3.5 kilos", "fetch 2.5/3.5 kilos")),
    ),
    "9ef1587": (
        no("need 2", "need 2.5 kilos"),
        no("at 5", "at 5:30"),
        no("call 555", "call 555-1234"),
        no("moved 2026-12", "moved 2026-12-25"),
        no("need 1", "need 1/2 kilo"),
        no("down 5", "down 5 % today"),
        no("\u0434\u043e\u043b\u0433 1", f"\u0434\u043e\u043b\u0433 1{NBSP}500 \u0440\u0443\u0431"),
        yes("at 5pm", "at 5pm. 2 of us"),
        yes("on 12/25/2026", "on 12/25/2026,2 of us"),
        yes("had COVID", "had COVID-19 test"),
        yes("temp -5", "temp -5 today"),
        yes("rooms 1,2", "rooms 1,2,3"),
        later(SPLIT, yes("I have 3", "I have 3,4 of them")),
        later(SPLIT, yes("at 10", "at 10.2 of us")),
        no("20", "20 000"),
        no("500 000", "1 500 000"),
        later(TWO, no("6", "5 - 6")),
        later(TWO, no("need 2", "need 2\u00b75 kilos")),
        later(TWO, no("500 to him", "Rs.500 to him")),
        later(TWO, no("owe 900-1200", "owe 900-1200.5")),
        later(TWO, no("owe 900-1200", "owe 900-1200,5")),
        *(later(TWO, no("6 kilos", f"bring 5{x}6 kilos")) for x in "~\u223c\uff5e\u2053\u301c"),
        *(later(TWO, no("meet at 5", f"meet at 5{x}30")) for x in "\u2236\ua789\u02f8\u205a"),
        *(
            no(f"owe him 500{mark}call now", f"owe him {other}{mark}call now")
            for mark in (": ", " - ", " \u2013 ", " \u2014 ", ") ", "] ", "| ", "> ")
            for other in ("500.50", "500,50", "-500", "1,500", "$500", "500%", "500k", "500 $")
        ),
        no("owe him 2: call now", "owe him 2 1/2: call now"),
        no("owe him 50: call tomorrow", "owe him 50%: call tomorrow"),
        no("nuzhno 500: pozvoni seychas", "\u043d\u0443\u0436\u043d\u043e 500.50: pozvoni seychas"),
        no("Petrov: owe him 500", "Petrov: owe him $500", "owe him 500"),
        yes("Petrov: owe him 500", "owe him 500"),
    ),
    "8904442": (
        *(
            no(f"owe him {number}{mark}call now", f"owe him {other}{mark}call now")
            for mark in (": ", " - ", ") ")
            for number, other in (
                ("-500", "500"),
                ("50%", "50"),
                ("5.50", "550"),
                ("-$500", "$500"),
            )
        ),
        no("\u043d\u0443\u0436\u043d\u043e -500: pozvoni seychas", "nuzhno 500: pozvoni seychas"),
        no("he owes - 900: call me now", "he owes - 500: call me now"),
        no("3) call me now", "13) call me now"),
    ),
    "ccfd90d": (
        *(
            no(f"{number}{mark}call me now", f"{other}{mark}call me now")
            for mark in (": ", " - ", " \u2013 ", " \u2014 ", ") ", "] ", "| ", "> ")
            for number, other in (
                *(("-500", "500"), ("500.50", "500"), ("5.50", "550"), ("1,500", "500")),
                *(("2 1/2", "2"), ("500k", "500"), ("+500", "500"), ("5,50", "550")),
            )
        ),
        no("Petrov: 1,500 - final offer tonight", "500 - final offer tonight"),
        no("Petrov 8:03 PM: 2 1/2 - bring it tonight", "2 - bring it tonight"),
        no("3) call me now", "4) call me now"),
    ),
    "f067bc1": (
        *(
            no(f"{front}500{mark}call me now", f"1 500{mark}call me now")
            for mark in (": ", " - ", " \u2013 ", " \u2014 ", ") ", "] ", "| ", "> ")
            for front in ("", "Petrov: ")
        ),
        no("owe him 500: call me now", "owe him 1 500: call me now"),
        yes("1) call now", "1) call now", "2) call now"),
        yes("Reyes: 437193 is your code", "437193 is your code", "111111 is your code"),
        *(
            no("500: call me now", f"1{space}500: call me now")
            for space in (NBSP, NARROW, THIN, "  ", "'")
        ),
        yes("Marcus: call now", "call now", "owe him 500"),
        yes("Petrov 8:03 PM: call me now", "call me now"),
        no("Petrov: bring 5 now", "Petrov: bring 15 now", "bring 5 now"),
        no("need 500", "need 1 500")._replace(shown=False),  # "1" stands between
        yes("need 1 500", "need 1 500"),
    ),
    "95b975a": (
        no("500 now", "bring 1 500 now"),
        no("000", "20 000"),
        no("1", "1 500"),
        yes("1 500", "bring 1 500 now"),
        yes("rooms 1 500 2", "rooms 1 500 2"),
        yes("12 345 678 total", "got 12 345 678 total"),
        yes("555 010 2233", "call 555 010 2233 now"),
        yes("2) call me", "call me", "after 5 call me"),
        yes("2) call me", "call me", "it's 2:30 call me"),
        yes("2) on my way", "on my way", "leaving at 5 on my way"),
        yes("Petrov: 2) call me", "call me", "after 5 call me"),
        yes("916 123 45 67", "call +7 916 123 45 67 now"),
        yes("800 555 35 35", "call 8 800 555 35 35 now"),
        yes("612 345 678", "call +34 612 345 678 now"),
        yes("555 010 2233", "call +1 555 010 2233 now"),
    ),
    "c017dd0": (
        yes("9876543210", "call +91-9876543210"),
        yes("98765 43210", "call +91-98765 43210"),
        yes("5550102233", "text +1-5550102233"),
        yes("7700-900123", "ring +44-7700-900123"),
        yes("151-23456789", "ring +49-151-23456789"),
        yes("11 91234-5678", "ring +55-11 91234-5678"),
        yes("6-12-34-56-78", "+33-6-12-34-56-78"),
        yes("916-123-45-67", "ring 7-916-123-45-67"),
        yes("800-123-456", "ring 0-800-123-456"),
        yes("555-010-2233", "call me:1-555-010-2233"),
        # a sender's number is compared with none, so both hold the words
        yes("+1 555 010 2233: minutes away", "minutes away", "10 minutes away")._replace(
            holds=(0, 1)
        ),
        yes("+1-555-010-2233: people are here", "people are here", "4 people are here")._replace(
            holds=(0, 1)
        ),
        yes("2) kids are asleep", "kids are asleep", "3 kids are asleep"),
        later(LINES, yes("2) kids are asleep", "3 kids are asleep")),
        yes("612 345 678 24 hours", "call +34 612 345 678 24 hours"),
        yes("612 345 678", "call +34 612 345 678 5 mins"),
        yes("612 345 678", "call +34 612 345 678 50 bucks"),
        yes("916 123 45 67 1 \u0447\u0430\u0441", "+7 916 123 45 67 1 \u0447\u0430\u0441"),
        yes("800 555 000", "ring 8 800 555 000"),
        yes("612 345 000", "34 612 345 000"),
        yes("800 555 5000", f"ring 1{NBSP}800{NBSP}555{NBSP}5000"),
        yes("612 345 678", "sent $50 612 345 678"),
        yes("612 345 678 is my number", "paid you $20 612 345 678 is my number"),
        yes("916 123 45 67", "\u0441\u043a\u0438\u043d\u044c $50 916 123 45 67"),
        no("500: call now", "he owes 500.50, call now"),
        no("500 - call me now", "he owes 500.50: call me now", "call me now")._replace(holds=(1,)),
        no("500 - call me now", "he owes 500.50: call me now"),
        no("500: call me now", "he owes 500.50 - call me now"),
        no("Petrov: 500: call me now", "he owes 1,500 - call me now"),
        no("2) call me", "after 2.5: call me"),
        no("1. need 2: call me now", "need 2.5: call me now"),
        *(
            no(f"{front} owe him 500: call me now", "owe him 500.50: call me now")
            for front in ("1.", "3.", "10.", "#3", "a.", "ok", "Petrov", "Exhibit 3")
        ),
        yes("Petrov owe him 500: call now", "owe him 500: call now"),
        later(BRACKET, yes("call (916) 123-45-67 now", "call +7 (916) 123-45-67 now")),
        yes("916 123 45 67", "call 8 916 123 45 67"),
    ),
    "bba29f8": (
        *(
            later(GROUPS, no(quoted, held))
            for quoted, held in (
                ("$1 234 567", "paid $1 234 567 890"),
                ("paid $1 234 567", "paid $1 234 567 890"),
                ("sent \u20ac1 234 567", "sent \u20ac1 234 567 890"),
                ("owes 1.234.567", "owes 1.234.567.890 eur"),
                ("234.567.890", "1.234.567.890"),
                ("234 567 890,50", "1 234 567 890,50"),
                ("12 345 678", "12 345 678 912 kg"),
                ("1 250 500", "1 250 500 000"),
                ("paid 1 250 750", "paid 1 250 750 000"),
                ("1234-5678-9012", "1234-5678-9012-3456"),
                ("SSN 123-45-6789", "SSN 123-45-6789-0"),
                ("acct 1234567-890", "acct 1234567-890-12"),
                ("call 06.12.34.56", "call 06.12.34.56.78"),
            )
        ),
        yes("call 612 345 678", "call 612 345 678 500 euros"),
        *(
            later(LONG_FRONT, no(line, held))
            for line, held in (
                ("1 250 000: wire it today", "2 250 000: wire it today"),
                ("$1 250 000: wire it today", "$2 250 000: wire it today"),
                ("\u20ac1.250.000 - wire it today", "\u20ac2.250.000 - wire it today"),
                ("1 250 000) wire it today", "2 250 000) wire it today"),
                ("2 250 000 - wire it", "1 250 000 - wire it"),
                ("1 250 000: wire it", "21 250 000: wire it"),
                ("1 250 000: wire it", "1 250 000 000: wire it"),
                ("12345678: wire it today", "12345679: wire it today"),
                ("PETROV: 1 250 000: wire it today", "2 250 000: wire it today"),
                ("+1 555 010 2233: on my way", "+1 555 010 2299: on my way"),
                ("$1500000: call me now", "$2500000: call me now"),
                ("$1 500 000: call me now", "$2 500 000: call me now"),
                ("Petrov: \u20ac1500000 - call me now", "\u20ac2500000 - call me now"),
                *(
                    (f"{front} owe him {a}: call me now", f"owe him {b}: call me now")
                    for front in ("ok", "1.", "3.", "10.", "#3", "a.", "Petrov", "Exhibit 3")
                    for a, b in (("1 250 000", "2 250 000"), ("$1 250 000", "$2 250 000"))
                ),
            )
        ),
        yes("+1 555 010 2233: on my way", "on my way"),
        *(
            later(BESIDE, no(quoted, held))
            for quoted, held in (
                ("call 555-010-2233 5", "call 555-010-2233 5-6 pm"),
                ("meet 12/25/2026 2", "meet 12/25/2026 2 1/2 kilos"),
                ("on 12-25-2026 8", "on 12-25-2026 8-10 kilos"),
                ("6 555-010-2233 now", "5-6 555-010-2233 now"),
            )
        ),
        later(BESIDE, no("call 555-010-2233, 5", "call 555-010-2233, 5-6 pm")),
        later(BESIDE, no("meet 12/25/2026, 2", "meet 12/25/2026, 2 1/2 kilos")),
        later(FULL_STOP, no("500. Call me now: bring it", "he owes 900. Call me now: bring it")),
        later(
            FULL_STOP,
            no("Petrov: 500. Call me now: bring it", "he owes 900. Call me now: bring it"),
        ),
        yes("2026-03-14 20:14:05 +0000: call me now", "at 7 call me now"),
        later(HOURS, yes("20:14 +1: call me now", "at 7 call me now")),
        yes("8:14:05 PM(UTC+0): call me now", "at 7 call me now"),
        *(
            later(RANGE, no(quoted, held))
            for quoted, held in (
                ("send 1000000", "send 1000000-2000000 now"),
                ("2000000 now", "send 1000000-2000000 now"),
                ("send $1 500 000", "send $1 500 000-2 000 000 now"),
            )
        ),
        *(
            later(POINT, no(quoted, held))
            for quoted, held in (
                ("1234567 now", "0.1234567 now"),
                ("12345678 now", "12.12345678 now"),
                ("send 1234567", "send 1234567.500 now"),
            )
        ),
        no("3) need 2", "at 7, need 2"),
        no("2) call me back", "at 7, call me back"),
        yes("500 - call me now", "he owes 500.50:\ncall me now"),
    ),
    "b60a6f5": (
        no("4) call me now", "3) call me now"),
        no("Petrov 20:03 -1500: call me now", "-2500: call me now"),
        later(HOURS, yes("2026-03-14T20:14:05Z: call me now", "at 7 call me now")),
        yes("Petrov 20:03 -0500: call me now", "at 7 call me now"),
        yes("Petrov 20:03 +14:00: call me now", "at 7 call me now"),
        no("Petrov 20:03 +1430: call me now", "+1530: call me now"),
        no("Petrov 20:03 -1230: call me now", "-1330: call me now"),
    ),
}

PAIRS = [
    pytest.param(
        pair,
        id=f"{review}: {pair.line} | {' | '.join(pair.messages)}".encode("unicode_escape").decode(),
        marks=[pytest.mark.xfail(reason=pair.open, strict=True, raises=AssertionError)]
        if pair.open
        else [],
    )
    for review, pairs in REVIEWS.items()
    for pair in pairs
]


@pytest.mark.parametrize("pair", PAIRS)
def test_a_reported_quote_is_found_only_where_it_stands(monkeypatch, pair: Pair) -> None:
    index = Index([Body(f"m{i}", "p", str(i), text) for i, text in enumerate(pair.messages)])
    holds = [f"m{i}" for i in pair.holds]
    assert [f.record_id for f in find_every(pair.line, index).found] == holds
    assert [f.record_id for f in find(pair.line, index).found] == holds
    monkeypatch.setattr(picks, "place", lambda conn, found: ())
    if not holds:
        near = picks.look_up(None, pair.line, 1, index).near  # type: ignore[arg-type]
        assert bool(near) is pair.shown


def _one_alphabet(pair: Pair) -> bool:  # the tracer reads no match between two
    return len({bool(re.search("[\u0400-\u04ff]", x)) for x in (pair.line, *pair.messages)}) == 1


@pytest.mark.parametrize("pair", [p.values[0] for p in PAIRS if _one_alphabet(p.values[0])])
def test_the_tracer_reads_every_reported_quote_the_same(monkeypatch, pair: Pair) -> None:
    assert _differ(monkeypatch, pair.line, list(pair.messages)) == []
